"""Manifest-based downloads through a local HTTP server; no public endpoint."""

from copy import deepcopy
from dataclasses import FrozenInstanceError
from email.message import Message
import hashlib
from http.server import SimpleHTTPRequestHandler
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
from urllib.parse import urlsplit
from urllib.request import HTTPHandler, HTTPSHandler
from urllib.response import addinfourl

import pandas as pd
import pytest

from mermaid import geocsv
from mermaid.geocsv import _fetch


REAL_FIXTURES = Path(__file__).parents[1] / "data/fixtures/schema-1.0.0-rc6"


def update_manifest(collection):
    collection.manifest_path.write_text(json.dumps(collection.manifest), encoding="utf-8")


@pytest.mark.parametrize("release,memory,pinned", [
    ("2026-10-21T22:48:33Z", False, False),
    ("2026-10-21T22:48:33.277Z", True, True),
    ("2026-10-21T22:48:33.277000000001Z", False, True),
])
def test_timestamp_release_identity_urls_and_storage(collection, release, memory, pinned):
    component = release.replace(":", "-")
    # Storage, URLs and local output use the same hyphenated component.
    directory = collection.root / "releases" / component
    collection.directory.rename(directory)
    collection.manifest["release_id"] = release
    manifest_path = directory / "manifest.json"
    manifest_path.write_text(json.dumps(collection.manifest), encoding="utf-8")
    pointer = collection.root / "latest.json"
    if pinned:
        pointer.unlink()
    else:
        pointer.write_text(json.dumps({
            "release_id": release, "testing_only": True,
            "manifest": f"releases/{component}/manifest.json",
        }), encoding="utf-8")

    result, = geocsv.fetch("P0006", base_url=collection.url,
                           output_dir=None if memory else collection.client,
                           release_id=release if pinned else None)
    assert result.provenance.release_id == release
    assert result.provenance.manifest == manifest_path.read_bytes()
    assert result.provenance.manifest_url == collection.url + f"releases/{component}/manifest.json"
    assert result.provenance.url == collection.url + f"releases/{component}/P0006.csv"
    expected_requests = [f"/releases/{component}/manifest.json",
                         f"/releases/{component}/P0006.csv"]
    assert collection.requests == ([] if pinned else ["/latest.json"]) + expected_requests
    if memory:
        assert result.content == (directory / "P0006.csv").read_bytes()
        assert list(collection.client.iterdir()) == []
    else:
        assert result.path.parent.name == component
        assert "%" not in result.path.parent.name
        assert ":" not in result.path.parent.name
        assert result.path.read_bytes() == (directory / "P0006.csv").read_bytes()
        assert (result.path.parent / "manifest.json").read_bytes() == result.provenance.manifest
    table, = geocsv.read(result)
    assert table.attrs["geocsv"].download.release_id == release


@pytest.mark.parametrize("release", [
    "2026-02-30T22:48:33Z", "2026-10-21T24:48:33Z",
    "2026-10-21T22:48:60Z", "2026-10-21T22:48:33+00:00",
    "2026-10-21T22%3A48%3A33Z", "2026-10-21T22:48:33Z/../escape",
    "2026-10-21T22:48:33Z?query", "2026-10-21T22:48:33Z#fragment",
])
def test_invalid_timestamp_release_rejected_from_arguments_and_pointer(collection, release):
    with pytest.raises(ValueError, match="release"):
        geocsv.fetch(base_url=collection.url, release_id=release, output_dir=collection.client)
    assert collection.requests == []
    (collection.root / "latest.json").write_text(json.dumps({
        "release_id": release, "testing_only": True,
        "manifest": "releases/invalid/manifest.json",
    }), encoding="utf-8")
    with pytest.raises(geocsv.GeoCSVFetchError, match="latest release_id"):
        geocsv.fetch(base_url=collection.url, output_dir=collection.client)
    assert collection.requests == ["/latest.json"]
    assert list(collection.client.iterdir()) == []


@pytest.mark.parametrize("component", ["2026-10-21T22:48:33.277Z",
                                       "2026-10-21T22%3A48%3A33.277Z",
                                       "2026-10-21T22%253A48%253A33.277Z"])
def test_latest_requires_hyphenated_timestamp_path(collection, component):
    (collection.root / "latest.json").write_text(json.dumps({
        "release_id": "2026-10-21T22:48:33.277Z", "testing_only": True,
        "manifest": f"releases/{component}/manifest.json",
    }), encoding="utf-8")
    with pytest.raises(geocsv.GeoCSVFetchError, match=r"latest\.json: latest manifest path") as exc:
        geocsv.fetch(base_url=collection.url, output_dir=collection.client)
    assert f"releases/{component}/manifest.json" in str(exc.value)
    assert "releases/2026-10-21T22-48-33.277Z/manifest.json" in str(exc.value)
    assert collection.requests == ["/latest.json"]
    assert list(collection.client.iterdir()) == []


def test_memory_all_real_fixture_and_metadata(collection, monkeypatch):
    monkeypatch.chdir(collection.client)
    results = geocsv.fetch(base_url=collection.url, output_dir=None)
    assert [result.provenance.instrument_id for result in results] == ["P0006", "SYN01", "P0045"]
    assert list(collection.client.iterdir()) == []
    assert all(result.path is None and isinstance(result.content, bytes) for result in results)
    first = results[0]
    assert first.content == (REAL_FIXTURES / "P0006.csv").read_bytes()
    assert first.provenance.sha256 == hashlib.sha256(first.content).hexdigest()
    assert first.provenance.manifest == collection.manifest_path.read_bytes()
    assert first.provenance.testing_only is True
    assert first.provenance.release_id == "test-001"
    assert "manual_edits" not in json.loads(first.provenance.manifest)["files"][0]["provenance"]
    tables = geocsv.read(results)
    assert len(tables) == 3
    assert results[2].content == (REAL_FIXTURES / "P0045.csv").read_bytes()
    assert tables[2]["station"].eq("P0045").all()
    assert tables[2].index.equals(pd.RangeIndex(len(tables[2]), name="source_index"))
    assert tables[2]["sample_count"].dtype == pd.Int64Dtype()
    assert tables[2].attrs["geocsv"].download is results[2].provenance
    table = tables[0]
    assert len(table) == 300
    assert table.index.equals(pd.RangeIndex(300, name="source_index"))
    assert table["sample_count"].dtype == pd.Int64Dtype()
    assert table["estimated_latitude"].dtype == pd.Float64Dtype()
    assert table["station"].dtype == pd.StringDtype()
    assert table["measured_time"].iloc[0].tzinfo is not None
    metadata = table.attrs["geocsv"]
    assert metadata.source_path is None
    assert metadata.download is first.provenance
    assert metadata.download.url == collection.url + "releases/test-001/P0006.csv"
    assert metadata.field_units["estimated_latitude"] == "degrees_north"
    assert metadata.datetime_resolution_ns["measured_time"][0] == 1000
    assert deepcopy(metadata) is metadata
    with pytest.raises(FrozenInstanceError):
        metadata.download.release_id = "changed"
    expected, = geocsv.read(REAL_FIXTURES / "P0006.csv")
    pd.testing.assert_frame_equal(table, expected)
    assert tables[1].index.equals(pd.RangeIndex(9, name="source_index"))
    assert tables[1]["station"].eq("SYN01").all()
    assert tables[1].attrs["geocsv"].download is results[1].provenance
    assert collection.requests.count("/latest.json") == 1
    assert collection.requests.count("/releases/test-001/manifest.json") == 1


def test_default_local_output_and_reuse(collection, monkeypatch):
    monkeypatch.chdir(collection.client)
    first, = geocsv.fetch("P0006", base_url=collection.url.rstrip("/"))
    assert first.path == collection.client / "test-001/P0006.csv"
    assert first.content is None
    assert first.path.read_bytes() == (REAL_FIXTURES / "P0006.csv").read_bytes()
    assert (first.path.parent / "manifest.json").read_bytes() == first.provenance.manifest
    table, = geocsv.read(first)
    assert table.attrs["geocsv"].source_path == first.path
    assert table.attrs["geocsv"].download is first.provenance
    local, = geocsv.read(first.path)
    assert local.attrs["geocsv"].download is None
    collection.requests.clear()
    second, = geocsv.fetch("P0006", base_url=collection.url)
    assert second == first
    assert collection.requests == ["/latest.json", "/releases/test-001/manifest.json"]


def test_selected_order_and_explicit_release_bypass_latest(collection):
    (collection.root / "latest.json").unlink()
    results = geocsv.fetch(["P0045", "P0006"], base_url=collection.url,
                           output_dir=collection.client / "downloads", release_id="test-001")
    assert [result.provenance.instrument_id for result in results] == ["P0045", "P0006"]
    assert results[0].path.parent == collection.client / "downloads/test-001"
    assert "/latest.json" not in collection.requests
    tables = geocsv.read(results)
    assert tables[0]["station"].eq("P0045").all()
    assert tables[1]["station"].eq("P0006").all()
    assert tables[0].attrs["geocsv"].download is results[0].provenance
    assert tables[1].attrs["geocsv"].download is results[1].provenance
    assert "/releases/test-001/SYN01.csv" not in collection.requests


def test_missing_instrument_has_no_partial_output(collection):
    with pytest.raises(geocsv.GeoCSVFetchError, match="instruments not found.*p0006"):
        geocsv.fetch(["P0006", "p0006"], base_url=collection.url, output_dir=collection.client)
    assert list(collection.client.iterdir()) == []
    assert not any(path.endswith(".csv") for path in collection.requests)


def test_explicit_missing_release_never_falls_back(collection):
    with pytest.raises(geocsv.GeoCSVFetchError, match="404"):
        geocsv.fetch(base_url=collection.url, release_id="absent", output_dir=None)
    assert collection.requests == ["/releases/absent/manifest.json"]


@pytest.mark.parametrize("output_memory", [False, True])
@pytest.mark.parametrize("damage,match", [("short", "byte count"), ("long", "byte count"),
                                         ("corrupt", "SHA-256")])
def test_integrity_failure_does_not_accept_file(collection, output_memory, damage, match):
    path = collection.directory / "P0006.csv"
    content = path.read_bytes()
    path.write_bytes({"short": content[:-1], "long": content + b"x",
                      "corrupt": b"!" + content[1:]}[damage])
    with pytest.raises(geocsv.GeoCSVFetchError, match=f"P0006:.*{match}"):
        geocsv.fetch("P0006", base_url=collection.url,
                     output_dir=None if output_memory else collection.client)
    assert not list(collection.client.rglob("*.csv"))
    assert not list(collection.client.rglob(".geocsv-*"))


def test_later_failure_retains_earlier_verified_file(collection):
    (collection.directory / "SYN01.csv").unlink()
    with pytest.raises(geocsv.GeoCSVFetchError, match="SYN01:.*404"):
        geocsv.fetch(base_url=collection.url, output_dir=collection.client)
    saved = collection.client / "test-001/P0006.csv"
    assert saved.read_bytes() == (collection.directory / "P0006.csv").read_bytes()
    assert (saved.parent / "manifest.json").is_file()
    assert not list(saved.parent.glob(".geocsv-*"))


@pytest.mark.parametrize("target", ["manifest.json", "P0006.csv"])
def test_conflicting_output_is_not_overwritten(collection, target):
    directory = collection.client / "test-001"
    directory.mkdir()
    path = directory / target
    path.write_bytes(b"existing user content")
    with pytest.raises(FileExistsError, match="different"):
        geocsv.fetch("P0006", base_url=collection.url, output_dir=collection.client)
    assert path.read_bytes() == b"existing user content"


def test_interrupted_manifest_write_can_be_retried(collection, monkeypatch):
    directory = collection.client / "test-001"
    temporary_file = _fetch.NamedTemporaryFile

    def interrupt_write(*args, **kwargs):
        stream = temporary_file(*args, **kwargs)
        write = stream.write

        def write_prefix_then_fail(content):
            write(content[:10])
            raise OSError("interrupted manifest write")

        stream.write = write_prefix_then_fail
        return stream

    with monkeypatch.context() as patch:
        patch.setattr(_fetch, "NamedTemporaryFile", interrupt_write)
        with pytest.raises(OSError, match="interrupted manifest write"):
            geocsv.fetch("P0006", base_url=collection.url, output_dir=collection.client)

    assert list(directory.iterdir()) == []
    assert not any(path.endswith(".csv") for path in collection.requests)
    result, = geocsv.fetch("P0006", base_url=collection.url, output_dir=collection.client)
    assert (directory / "manifest.json").read_bytes() == result.provenance.manifest
    assert result.path.read_bytes() == (collection.directory / "P0006.csv").read_bytes()


@pytest.mark.parametrize("target", ["manifest.json", "P0006.csv"])
@pytest.mark.parametrize("identical", [True, False], ids=["identical", "conflicting"])
def test_concurrently_written_file_is_checked_before_reuse(collection, monkeypatch,
                                                          target, identical):
    destination = collection.client / "test-001" / target
    winner = collection.client / "winner"
    expected = (collection.directory / target).read_bytes()
    winning_bytes = expected if identical else expected[:-1] + b"x"
    assert (winning_bytes == expected) is identical
    winner.write_bytes(winning_bytes)
    link = os.link

    def publish_winner_first(source, path):
        if path == destination:
            link(winner, destination)
        link(source, path)

    monkeypatch.setattr(os, "link", publish_winner_first)
    if identical:
        result, = geocsv.fetch("P0006", base_url=collection.url, output_dir=collection.client)
        assert result.path == destination.parent / "P0006.csv"
    else:
        with pytest.raises(FileExistsError, match="different"):
            geocsv.fetch("P0006", base_url=collection.url, output_dir=collection.client)

    assert destination.samefile(winner)
    assert destination.read_bytes() == winning_bytes
    assert not list(destination.parent.glob(".geocsv-*"))


def test_release_directories_remain_distinct(collection):
    first, = geocsv.fetch("P0006", base_url=collection.url, output_dir=collection.client)
    second_directory = collection.root / "releases/test-002"
    shutil.copytree(collection.directory, second_directory)
    manifest = deepcopy(collection.manifest)
    manifest["release_id"] = "test-002"
    (second_directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    second, = geocsv.fetch("P0006", base_url=collection.url, output_dir=collection.client,
                           release_id="test-002")
    assert first.path.parent.name == "test-001"
    assert second.path.parent.name == "test-002"
    assert first.path.read_bytes() == second.path.read_bytes()
    assert first.provenance.release_id != second.provenance.release_id


@pytest.mark.parametrize("change,match", [
    (lambda m: m.update(release_id="other"), "release_id"),
    (lambda m: m.update(testing_only=False), "flags must agree"),
    (lambda m: m["files"].append(m["files"][0]), "duplicate"),
    (lambda m: m["files"][0].update(filename="../escape.csv"), "filename"),
    (lambda m: m["files"][0].update(size_bytes=True), "size_bytes"),
    (lambda m: m["files"][0].update(sha256="wrong"), "sha256"),
])
def test_invalid_manifest_fails_before_output(collection, change, match):
    change(collection.manifest)
    update_manifest(collection)
    with pytest.raises(geocsv.GeoCSVFetchError, match=match):
        geocsv.fetch(base_url=collection.url, output_dir=collection.client)
    assert list(collection.client.iterdir()) == []
    assert not any(path.endswith(".csv") for path in collection.requests)


@pytest.mark.parametrize("memory", [False, True], ids=["disk", "memory"])
def test_noncanonical_manifest_filename_fails_before_payload_download(collection, memory):
    shutil.copyfile(collection.directory / "P0006.csv", collection.directory / "alias.csv")
    collection.manifest["files"][0]["filename"] = "alias.csv"
    update_manifest(collection)

    with pytest.raises(geocsv.GeoCSVFetchError, match=r"alias\.csv.*P0006\.csv"):
        geocsv.fetch("P0006", base_url=collection.url,
                     output_dir=None if memory else collection.client)

    assert collection.requests == ["/latest.json", "/releases/test-001/manifest.json"]
    assert list(collection.client.iterdir()) == []


def test_invalid_json_and_pointer_path(collection):
    pointer = collection.root / "latest.json"
    pointer.write_bytes(b"not json")
    with pytest.raises(geocsv.GeoCSVFetchError, match="invalid UTF-8 JSON"):
        geocsv.fetch(base_url=collection.url, output_dir=None)
    pointer.write_text(json.dumps({"release_id": "test-001", "testing_only": True,
                                   "manifest": "https://elsewhere/manifest.json"}))
    with pytest.raises(geocsv.GeoCSVFetchError, match="manifest path"):
        geocsv.fetch(base_url=collection.url, output_dir=None)


@pytest.mark.parametrize("resource,limit", [
    ("latest.json", 64 * 1024),
    ("releases/test-001/manifest.json", 1024 * 1024),
])
def test_json_size_limits_are_inclusive_without_content_length(collection, monkeypatch, resource, limit):
    send_header = SimpleHTTPRequestHandler.send_header

    def omit_content_length(handler, name, value):
        if handler.path == f"/{resource}" and name.lower() == "content-length":
            return
        send_header(handler, name, value)

    monkeypatch.setattr(SimpleHTTPRequestHandler, "send_header", omit_content_length)
    path = collection.root / resource
    at_limit = path.read_bytes().ljust(limit, b" ")
    path.write_bytes(at_limit)
    result, = geocsv.fetch("P0006", base_url=collection.url, output_dir=None)
    assert result.content == (collection.directory / "P0006.csv").read_bytes()
    if path.name == "manifest.json":
        assert result.provenance.manifest == at_limit

    path.write_bytes(at_limit + b" ")
    collection.requests.clear()
    with pytest.raises(geocsv.GeoCSVFetchError, match=f"JSON response exceeds {limit:,} bytes") as exc:
        geocsv.fetch("P0006", base_url=collection.url, output_dir=collection.client)

    assert f"/{resource}" in str(exc.value)
    assert collection.requests[-1] == f"/{resource}"
    assert list(collection.client.iterdir()) == []


@pytest.mark.parametrize("resource", [
    "latest.json", "releases/test-001/manifest.json", "releases/test-001/P0006.csv",
])
@pytest.mark.parametrize("scheme", ["http", "https"])
def test_https_redirect_policy_applies_to_every_fetch_request(collection, monkeypatch,
                                                           resource, scheme):
    base_url = "https://collection.example.test/"
    redirect_url = f"{scheme}://mirror.example.test/{resource}"
    requests = []

    def respond(handler, request):
        assert request.timeout == 12
        requests.append(request.full_url)
        headers = Message()
        if request.full_url == base_url + resource:
            headers["Location"] = redirect_url
            response = addinfourl(BytesIO(), headers, request.full_url, 302)
            response.msg = "Found"
        else:
            path = collection.root / urlsplit(request.full_url).path.lstrip("/")
            response = addinfourl(BytesIO(path.read_bytes()), headers, request.full_url, 200)
            response.msg = "OK"
        return response

    monkeypatch.setattr(HTTPHandler, "http_open", respond)
    monkeypatch.setattr(HTTPSHandler, "https_open", respond)
    if scheme == "http":
        with pytest.raises(geocsv.GeoCSVFetchError, match="refusing redirect from HTTPS"):
            geocsv.fetch("P0006", base_url=base_url, output_dir=None, timeout=12)
        assert requests[-1] == base_url + resource
        assert redirect_url not in requests
    else:
        result, = geocsv.fetch("P0006", base_url=base_url, output_dir=None, timeout=12)
        assert redirect_url in requests
        assert result.content == (collection.directory / "P0006.csv").read_bytes()
        assert result.provenance.url == base_url + "releases/test-001/P0006.csv"


@pytest.mark.parametrize("kwargs", [
    {"instrument_ids": []}, {"instrument_ids": ["P0006", "P0006"]},
    {"release_id": "../escape"}, {"timeout": 0}, {"timeout": float("nan")},
    {"base_url": "file:///tmp/collection/"},
])
def test_invalid_arguments_do_not_request(collection, kwargs):
    arguments = {"base_url": collection.url, "output_dir": None, **kwargs}
    with pytest.raises(ValueError):
        geocsv.fetch(**arguments)
    assert collection.requests == []
