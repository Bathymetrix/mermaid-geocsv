# MERMAID GeoCSV reader

`geocsv.read(source, *, datetime_timezone=None)` parses only the controlled
[MERMAID GeoCSV 1.0.0-rc3 schema](format-spec.md). That document defines the exact
header, field types and units, row matrix, finite numeric domains, CSV grammar,
six-digit UTC timestamps and acceptance/rejection cases.

## Input and output

Inputs are local paths, UTF-8 bytes, a `GeoCSVFetchResult`, or a list/tuple of
fetch results. Saved results are verified against their size and SHA-256 before
parsing. A bare path or bytes never inherits adjacent download provenance.

The return is always a list, with one DataFrame per file in input order. Every
file contains one instrument and one table. Column labels retain exact source
spellings. The two time columns are `measured_time` and `derived_time`.
`datetime_timezone` converts timestamp display without changing instants.
Timezone-free or alternate input spellings are rejected before conversion.

Every frame has a zero-based `RangeIndex` named `source_index`, excluding
comments and the column header. Original order and equal timestamps are retained;
reading never sorts, deduplicates or infers segment identity. Nullable pandas
`string`, `Float64` and `Int64` types represent the declared string, float and
integer fields. Each time column uses timezone-aware nanosecond storage when
representable, otherwise microsecond storage to preserve valid four-digit
Gregorian years without losing any of the six source fractional digits.

MERMAID GeoCSV data files use the `.csv` extension.

```python
from mermaid import geocsv

records, = geocsv.read("data/fixtures/schema-1.0.0-rc3/P0006.csv")
waveforms = records.loc[records["type"].eq("waveform")]
print(waveforms[["derived_time", "sample_count", "measured_pressure"]].head())
```

## Source preservation and missingness

Only a decoded empty CSV cell is missing, including a quoted empty cell.
Nonempty `nan`, `NA`, `NULL` and `NaT` remain literal string values; they are
invalid numeric/datetime input. Leading-zero identity codes remain strings.
Exactly two ASCII spaces in waveform `location` are a present known blank code;
an empty waveform `location` fails validation. Other
whitespace-only cells are invalid. No values are trimmed, repaired, defaulted
or borrowed from other rows. Required missing and populated inapplicable fields
raise. `field_missing` is unsupported.

Pressure rows preserve finite signed gauge readings. Waveform pressure and
crossing proxies are nonnegative.

## Immutable metadata and provenance

Each newly parsed frame has one immutable `GeoCSVMetadata` value at
`frame.attrs["geocsv"]`:

| Attribute | Source meaning |
| --- | --- |
| `schema_version` | Exact supported schema revision, including its prerelease/build suffix. |
| `created` | Six-digit UTC creation identity after header padding removal; raw comment retained. |
| `source_path` | Resolved absolute opened path, or `None` for memory input. |
| `download` | Immutable fetch provenance when supplied; otherwise `None`. |
| `comments` | Ordered immutable `GeoCSVComment` values with raw text, physical line, case-sensitive key and declaration text. |
| `field_types`, `field_units` | Required exact schema declarations mapped by column name. |
| `field_long_names`, `field_standard_names` | Optional descriptive lists when supplied; empty mappings otherwise. |
| `delimiter` | Required comma delimiter. |
| `datetime_resolution_ns` | Each time column maps its nonempty source indices to 1000 ns, the resolution of the six-digit source notation. |
| `line_numbers` | Source indices mapped to one-based physical starting lines, including multiline CSV records. |

Mappings, nested timestamp maps and comment tuples are immutable. pandas uses
experimental `attrs`: this guarantee applies to freshly parsed frames, not
arbitrary transformations or file exports. Keep provenance separately when
needed. Schema and literal creation identity are also
retained through association's attached metadata.

## Errors and references

`GeoCSVError` identifies malformed/unsupported content with the source path or
retrieval URL and, where applicable, the physical line and field. Invalid UTF-8,
missing/duplicate declarations, wrong columns, malformed CSV and invalid row
values raise. `GeoCSVFetchError` identifies changed saved downloads. OS errors
retain their normal meaning. Parsing preserves bytes on disk.

See [read tutorial](../tutorials/02_read.md), [fetch](fetch.md), [association](obspy-association.md),
and the complete [format specification](format-spec.md).
