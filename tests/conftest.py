"""Loopback collection fixture for fetch and integration tests."""

import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
from threading import Thread
from types import SimpleNamespace

import pytest


FIXTURES = Path(__file__).parent / "fixtures"
REAL_FIXTURES = Path(__file__).parents[1] / "data/fixtures/schema-1.0.0-rc3"


@pytest.fixture
def collection(tmp_path):
    root = tmp_path / "server"
    directory = root / "releases" / "test-001"
    directory.mkdir(parents=True)
    entries = []
    # Two producer instrument subsets plus an invented single-table file.
    # Keep the small synthetic entry second for the partial-batch failure test.
    for instrument, source in [("P0006", REAL_FIXTURES / "P0006.csv"),
                               ("SYN01", FIXTURES / "schema-1.0.0-rc3/synthetic.csv"),
                               ("P0045", REAL_FIXTURES / "P0045.csv")]:
        destination = directory / f"{instrument}.csv"
        shutil.copyfile(source, destination)
        content = destination.read_bytes()
        entries.append({
            "instrument_id": instrument, "filename": destination.name,
            "size_bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(),
            "provenance": {"source_path": str(source),
                           "notes": "Package-local test fixture"},
        })
    manifest = {"release_id": "test-001", "testing_only": True,
                "created_utc": "2026-10-20T00:00:00Z",
                "description": "Local download tests", "files": entries}
    manifest_path = directory / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    latest = {"release_id": "test-001", "testing_only": True,
              "manifest": "releases/test-001/manifest.json"}
    (root / "latest.json").write_text(json.dumps(latest), encoding="utf-8")
    requests = []

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(root), **kwargs)

        def do_GET(self):
            requests.append(self.path)
            super().do_GET()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    client = tmp_path / "client"
    client.mkdir()
    try:
        yield SimpleNamespace(
            root=root, directory=directory, manifest=manifest,
            manifest_path=manifest_path, requests=requests, client=client,
            url=f"http://127.0.0.1:{server.server_port}/",
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
