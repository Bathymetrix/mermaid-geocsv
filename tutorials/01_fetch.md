# Fetch GeoCSV files

These examples fetch verified MERMAID GeoCSV files from the public testing
collection.

Companions: [Markdown](01_fetch.md) · [Notebook](01_fetch.ipynb).

## Setup

Install the package from the cloned repository and activate its environment:

```bash
source .venv/bin/activate
python -m pip install .
```

The examples require mermaid-geocsv 0.35.0 or newer. Run the live examples
after the public testing collection selects an rc5 snapshot. Tests serve
local rc5 fixtures over HTTP. Live downloads contain complete instrument histories.
See [installation and notebook setup](../docs/installation.md).

## 1. Download one instrument from latest

`base_url` selects the public testing collection. HTTPS requests only follow
HTTPS redirects. `output_dir=None` downloads into memory without saving a file:

```python
from mermaid import geocsv

base_url = "https://bathymetrix.com/geocsv/testing/"
downloads = geocsv.fetch("P0006", base_url=base_url, output_dir=None)
table = geocsv.read(downloads)[0]
table.head()
```

Inspect the selected snapshot and its schema:

```python
release_id = downloads[0].provenance.release_id
print(release_id)
print(downloads[0].provenance.testing_only)  # True
print(table.attrs["geocsv"].schema_version)
```

Without `release_id`, fetch resolves the collection's latest pointer. Latest can change;
retain the returned literal release ID to reproduce this download.
Fetch requires the manifest to name the P0006 file `P0006.csv`. When
`read` parses the download, it checks that the file's `station` is `P0006`.

## 2. Save selected instruments and reuse local files

Pass a list of instrument IDs to select files in that order. Pin `release_id`
to keep using the snapshot selected above. `output_dir` chooses the parent
directory. Disk output requires a filesystem that supports hard links.
If the destination lacks that support, use `output_dir=None` as in the first
example and pass the in-memory results directly to `geocsv.read`.

```python
instrument_ids = ["P0045", "P0006"]
saved = geocsv.fetch(instrument_ids, base_url=base_url, release_id=release_id,
                     output_dir="geocsv-downloads")
reused = geocsv.fetch(instrument_ids, base_url=base_url, release_id=release_id,
                      output_dir="geocsv-downloads")
assert [item.path for item in saved] == [item.path for item in reused]
for item in saved:
    print(item.provenance.instrument_id, item.path)
```

On the second call, `fetch` verifies and reuses the local manifest and payloads.
The same checks apply to files saved by a concurrent fetch. Conflicting bytes
raise `FileExistsError`. The directory name uses hyphens in place of timestamp
colons. Keep the literal `release_id` value for calls to `fetch`. Pass
saved results to `read` to retain download provenance. Omit the instrument
argument to select the entire manifest.

## 3. Download one instrument from the pinned snapshot

An explicit literal `release_id` bypasses latest and never falls back:

```python
pinned = geocsv.fetch("P0006", base_url=base_url, release_id=release_id, output_dir=None)
assert pinned[0].content == downloads[0].content
print(pinned[0].provenance.release_id)
```

For result fields and transport rules, see the [fetch reference](../docs/fetch.md).
Testing snapshots may be retired through separately authorized cleanup; pinning
identifies exact bytes but does not promise indefinite testing availability.
