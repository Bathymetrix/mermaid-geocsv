# Fetch GeoCSV files

After an rc3 testing snapshot is activated, use this example to fetch verified
metadata from the testing collection.

Companions: [Markdown](01_fetch.md) · [Notebook](01_fetch.ipynb).

## Setup

Install the package from the cloned repository and activate its environment:

```bash
source .venv/bin/activate
python -m pip install .
```

The examples require mermaid-geocsv 0.31.0 or newer for rc3 payloads.
Internet access is required. Tests replay small, exact snapshot prefixes
through a local HTTP server; live downloads contain complete instrument histories.
See [installation and notebook setup](../docs/installation.md).

## 1. Download one instrument from latest

`base_url` selects the public testing collection. `output_dir=None` downloads
into memory without saving a file:

```python
from mermaid import geocsv

base_url = "https://bathymetrix.com/geocsv/testing/"
downloads = geocsv.fetch("P0006", base_url=base_url, output_dir=None)
records = geocsv.read(downloads)[0]
records.head()
```

Inspect the selected snapshot and its schema:

```python
release = downloads[0].provenance.release_id
print(release)
print(downloads[0].provenance.testing_only)  # True
print(records.attrs["geocsv"].schema_version)
```

Without `release`, fetch resolves the collection's latest pointer. Latest can change;
retain the returned literal release ID to reproduce this download.

## 2. Save every instrument and reuse identical local files

Omit instrument selection to download every instrument in the manifest.
Pin `release` to keep using the snapshot selected above. `output_dir` chooses
the parent directory:

```python
saved = geocsv.fetch(base_url=base_url, release=release,
                     output_dir="geocsv-downloads")
reused = geocsv.fetch(base_url=base_url, release=release,
                      output_dir="geocsv-downloads")
assert [item.path for item in saved] == [item.path for item in reused]
for item in saved:
    print(item.provenance.instrument_id, item.path)
```

Identical local files are verified and reused. Conflicting bytes raise rather
than being overwritten. Instrument files use `<instrument_id>.csv` and their
downloaded filenames follow the manifest. The snapshot directory replaces
only the timestamp's two time-separator colons with hyphens: a release can use a component such as
`2026-11-16T18-00-00.000000Z`. Provenance retains the original colons and every
fractional digit. Pass saved results directly to `read` to retain download
provenance. `fetch(["P0006", "P0045"], ...)` selects instruments explicitly.

## 3. Download one instrument from the pinned snapshot

An explicit literal `release` bypasses latest and never falls back:

```python
pinned = geocsv.fetch("P0006", base_url=base_url, release=release, output_dir=None)
assert pinned[0].content == downloads[0].content
print(pinned[0].provenance.release_id)
```

For result fields and transport rules, see the [fetch reference](../docs/fetch.md).
Testing snapshots may be retired through separately authorized cleanup; pinning
identifies exact bytes but does not promise indefinite testing availability.
