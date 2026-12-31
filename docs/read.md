# read

`geocsv.read(source, *, output_timezone=None)` parses
[MERMAID GeoCSV 1.0.0-rc5](../reference/format-spec.md) and returns a list of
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

table, = geocsv.read("data/fixtures/schema-1.0.0-rc5/P0006.csv")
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
in string fields and are invalid in numeric or datetime fields. Missing
strings and numbers use `pd.NA`. Missing timestamps use `pd.NaT`.

## Provenance

Each freshly parsed table has an immutable `GeoCSVMetadata` value at
`table.attrs["geocsv"]`.

| Attribute | Value |
| --- | --- |
| `schema_version` | Exact payload revision, `1.0.0-rc5` |
| `created` | Literal six-digit UTC creation timestamp after header padding removal |
| `source_path` | Resolved absolute path opened by the reader, or `None` for in-memory input |
| `download` | Immutable retrieval provenance for a fetch result, or `None` for bare paths and bytes |
| `comments` | Ordered tuple of `GeoCSVComment` values with raw text, physical line number, key and value |
| `field_types`, `field_units` | Declared schema types and units keyed by exact column name |
| `field_long_names`, `field_standard_names` | Optional descriptive entries keyed by column name, or empty mappings when the declaration is absent |
| `delimiter` | Comma |
| `datetime_resolution_ns` | Mapping for each time column from populated `source_index` values to 1,000 ns, the resolution of the timestamp notation |
| `line_numbers` | Mapping from `source_index` to the one-based physical line where each CSV data record starts |

The comment text retains its original spacing and excludes the line ending.
Keys and values have surrounding header padding removed. Comments without a
colon have `None` for both. All metadata mappings, including the nested
timestamp mappings, are read-only. Pandas transformations and file exports may
discard `attrs`.

## Errors

| Exception | Condition |
| --- | --- |
| `GeoCSVError` | Invalid UTF-8, malformed CSV, unsupported declarations or invalid field values. The error identifies the source and, where applicable, the physical line and field. |
| `GeoCSVFetchError` | Fetched bytes fail the recorded size or checksum check, or a populated table's station differs from the manifest instrument ID. |
| `TypeError` | Unsupported source object or an item in a batch that is not a fetch result. |
| `OSError` | A local input file cannot be opened or read. |

[Read tutorial](../tutorials/02_read.md) ·
[Complete payload schema](../reference/format-spec.md)
