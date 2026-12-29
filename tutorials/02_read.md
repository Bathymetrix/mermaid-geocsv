# Read GeoCSV into pandas tables

`geocsv.read` returns one typed pandas DataFrame per MERMAID GeoCSV file.
This example uses the [P0006 rc4 subset](../data/fixtures/schema-1.0.0-rc4/README.md).

Companions: [Markdown](02_read.md) · [Notebook](02_read.ipynb).

## Setup

From the cloned repository, activate your environment and install the package:

```bash
source .venv/bin/activate
python -m pip install .
```

See [installation and notebook setup](../docs/installation.md) if needed. Run the
Python examples in order from the repository root, `docs/`, or `tutorials/`.

## 1. Read a file

The small path setup below locates the included data from either a Python
prompt or this notebook.

```python
from pathlib import Path
from mermaid import geocsv

root = Path.cwd()
if root.name in {"docs", "tutorials"}:
    root = root.parent

path = root / "data/fixtures/schema-1.0.0-rc4/P0006.csv"
tables = geocsv.read(path)
table = tables[0]  # A list is returned even for a single dataset.
table.head()
```

Inspect the columns and their pandas dtypes:

```python
print(table.shape)
print(table.dtypes)
```

## 2. Filter GeoCSV rows with pandas

Select the rows for GPS fixes. MER fixes retain available clock offsets,
and LOG fixes retain available HDOP and VDOP. The source filename identifies
the MER or LOG file from which each fix was read.

```python
gps = table.loc[table["record_type"].eq("gps")]
gps[["measured_time", "measured_latitude", "measured_longitude",
     "measured_hdop", "measured_vdop", "clock_offset", "source_filename"]].head()
```

Filtering the table keeps the `source_index` labels, which give the zero-based
positions of the corresponding CSV data records in the source file. `measured_time` describes an
observation epoch. `derived_time` holds a producer-derived epoch, such as a
waveform's corrected start.

## 3. Inspect source metadata

```python
metadata = table.attrs["geocsv"]
print(metadata.field_units["measured_pressure"])
print(metadata.source_path)
print(metadata.line_numbers[gps.index[0]])
```

Keep `metadata` separately if needed later; arbitrary pandas transformations
and exports may lose `attrs`.

## 4. Display timestamps in a different timezone

`output_timezone` sets the returned timestamp timezone while preserving the
instant. Input timestamps still use UTC.

```python
local_table, = geocsv.read(path, output_timezone="America/Los_Angeles")
source_index = gps.index[0]
utc_time = table.loc[source_index, "measured_time"]
local_time = local_table.loc[source_index, "measured_time"]
print(utc_time, local_time)
assert utc_time == local_time
```

## 5. Read GeoCSV bytes

UTF-8 bytes use the same parser as a local path. A table parsed from bare bytes
has no source path. Pass [fetch results](01_fetch.md) directly to `read` to
retain download provenance. For each fetch result, `read` checks the byte
count and SHA-256 of the bytes it parses. It also checks that the parsed
`station`, when present, exactly matches the instrument ID in the manifest.

```python
memory_table, = geocsv.read(path.read_bytes())
assert memory_table.equals(table)
assert memory_table.attrs["geocsv"].source_path is None
```

See the [read reference](../docs/read.md) for format and timestamp
rules, or [plotting](06_plotting.md) for a quick visualization.
