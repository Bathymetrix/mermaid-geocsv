# read

`geocsv.read(source, *, output_timezone=None)` parses
[MERMAID GeoCSV 1.0.0-rc4](../reference/format-spec.md) and returns a list of
pandas DataFrames, one table per file in input order. A single file still
returns a list.

`source` accepts a local path, UTF-8 bytes, a `GeoCSVFetchResult`, or a list or
tuple of fetch results. For each saved or in-memory fetch result, `read`
checks the byte count and SHA-256 of the bytes it parses. If the table has
data records, its `station` must exactly match the manifest's instrument ID,
including case. A mismatch raises `GeoCSVFetchError`. Saved fetch results
are read once into memory for verification and parsing. The local file
basename can differ from the manifest filename. Bare paths and bytes carry
no download provenance. Pass bare paths or bytes individually.

```python
from mermaid import geocsv

table, = geocsv.read("data/fixtures/schema-1.0.0-rc4/P0006.csv")
waveform_table = table.loc[table["record_type"].eq("waveform")]
```

## Tables and GeoCSV rows

Column labels and row order follow the source. Each CSV data record becomes
one row, and the first column, `record_type`, identifies what it represents.
The zero-based `RangeIndex` is named `source_index` and indexes CSV data records. A quoted
field can span multiple physical lines. The `measured_time` and
`derived_time` columns retain repeated timestamps. Input timestamps require
six fractional digits and a UTC `Z` suffix. `output_timezone` converts the
returned time columns to the requested timezone while preserving instants.
The default is UTC. Storage is nanosecond where representable and microsecond
when needed to preserve the source digits.

String, float, and integer columns use nullable pandas `string`, `Float64`,
and `Int64` dtypes. Only an empty decoded cell denotes missing data. A
waveform location of exactly two ASCII spaces represents a known blank code
and is preserved. Nonempty values such as `nan` retain their literal spelling
in string fields and are invalid in numeric or datetime fields. Invalid
content or missing required values raise `GeoCSVError`.

## Provenance

Each freshly parsed table has an immutable `GeoCSVMetadata` value at
`table.attrs["geocsv"]`. It holds the schema revision and creation timestamp,
original comments, field declarations, resolved source path when applicable,
and download provenance for fetch results. `line_numbers[source_index]` gives
the one-based physical starting line of a CSV data record. `datetime_resolution_ns`
records the 1,000 ns resolution of the source timestamp notation. Pandas
transformations and file exports may discard this metadata.

[Read tutorial](../tutorials/02_read.md) ·
[Complete payload schema](../reference/format-spec.md)
