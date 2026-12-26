"""Verify file integrity and recorded selection evidence for waveform fixtures."""

import hashlib
import json
from pathlib import Path


P0045_FIXTURE = Path(__file__).parent / "fixtures/association/P0045_20220115"
P0006_FIXTURE = Path(__file__).parent / "fixtures/association/P0006_20180713_earthscope"


def test_p0045_fixture_bytes_match_provenance():
    manifest = json.loads((P0045_FIXTURE / "manifest.json").read_text())
    files = [item[extension] for item in manifest["selected"]
              for extension in ("mseed", "sac")]
    for item in files:
        path = P0045_FIXTURE / item["path"]
        assert path.stat().st_size == item["size_bytes"]
        with path.open("rb") as source:
            assert hashlib.file_digest(source, "sha256").hexdigest() == item["sha256"]


def test_p0045_selected_span_is_longest_in_recorded_day_inventory():
    manifest = json.loads((P0045_FIXTURE / "manifest.json").read_text())
    inventory = manifest["day_inventory"]
    assert len(inventory) == 9
    groups = {(item["id"], item["sample_rate"]) for item in inventory}
    spans = []
    for identity, rate in groups:
        ordered = sorted(
            (item for item in inventory
             if item["id"] == identity and item["sample_rate"] == rate),
            key=lambda item: item["starttime_ns"],
        )
        current = []
        end_ns = 0
        for item in ordered:
            if current and item["starttime_ns"] > end_ns + round(1e9 / rate):
                spans.append(current)
                current = []
            current.append(item)
            end_ns = max(member["endtime_ns"] for member in current)
        spans.append(current)
    longest = max(spans, key=lambda span: max(item["endtime_ns"] for item in span)
                  - span[0]["starttime_ns"])
    assert {item["source_path"] for item in longest} == {
        item["mseed"]["source_path"] for item in manifest["selected"]
    }


def test_earthscope_response_fixture_provenance():
    manifest = json.loads((P0006_FIXTURE / "manifest.json").read_text())
    request = manifest["request"]
    files = [request]
    files.extend(original[extension] for original in manifest["originals"]
                 for extension in ("mseed", "sac"))
    for item in files:
        content = (P0006_FIXTURE / item["path"]).read_bytes()
        assert len(content) == item["size_bytes"]
        assert hashlib.sha256(content).hexdigest() == item["sha256"]
    assert request["status"] == 200
    assert request["url"].startswith("https://service.earthscope.org/fdsnws/dataselect/1/query?")


def test_earthscope_tutorial_fixture_provenance():
    fixtures = Path(__file__).parents[1] / "data/fixtures/P0006/waveforms"
    manifest = json.loads((fixtures / "manifest.json").read_text())
    entries = []
    for example in manifest["examples"]:
        entries.extend(example[key] for key in ("mseed", "sac", "request"))
    for entry in entries:
        content = (fixtures / entry["path"]).read_bytes()
        assert len(content) == entry["size_bytes"]
        assert hashlib.sha256(content).hexdigest() == entry["sha256"]
