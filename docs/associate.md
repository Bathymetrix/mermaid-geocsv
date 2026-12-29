# associate

`geocsv.associate(waveforms, tables, *, time_tolerance_seconds=0.001, allow_clipped_or_combined=False, create_sac_header=False, mbar_per_meter=100.0)`
attaches MERMAID receiver metadata in place to a MiniSEED-derived ObsPy
`Trace` or `Stream` and returns `None`. The
[standard installation](installation.md#package-installation) includes ObsPy.
Supply the list of tables returned by [read](read.md), with source indices and
metadata intact. Filtering and sorting are supported when they preserve the
original `source_index` labels and name. Resetting the index with
`reset_index(drop=True)` raises
`ValueError` for a table with waveform rows. If you unpacked the list as
`table, = geocsv.read(...)`, pass `[table]` to `associate`.

## Matching

Before matching, association checks the key of every GeoCSV `waveform` row
in the supplied tables. Missing or invalid SNCL, start time, sample count,
or sample rate raises `ValueError` with the source row and line.

- **Original segments.** Each trace must match exactly one GeoCSV `waveform` row
  by complete station, network, channel, and location (SNCL), corrected
  first-sample time, sample count, and sample rate. Two literal spaces in
  the source location match the empty ObsPy location. The inclusive start
  tolerance is `time_tolerance_seconds` in seconds (1 ms by default), the sample
  count must agree exactly, and the inclusive rate tolerance is 0.00001 Hz.
  The report type is `single_segment`.
- **Clipped or combined windows.** With `allow_clipped_or_combined=True`, exactly
  one source segment must contain the first waveform sample, allowing
  `time_tolerance_seconds` at the interval boundaries. If that segment also passes
  the original-segment rules, the match is `single_segment`. Otherwise, the
  match is `anchor_segment` and the union of clipped source ranges must cover
  the waveform grid without gaps. Retained boundary samples must be strictly
  within half a waveform sample interval of their assigned grid points. This
  limit is independent of `time_tolerance_seconds`. Overlaps count once.

Repeated traces may match the same row. Source quality and MiniSEED quality
are retained independently and do not affect matching. Invalid waveform data,
absent or ambiguous matches, incomplete coverage, and invalid projections
raise `ValueError`. Coverage gap errors identify the missing waveform sample
range and cite the adjacent source ranges when available. These ranges use
zero-based samples and exclude the stop index. Projection errors cite the
matched CSV data record and physical line. Unsupported waveform or table
arguments and non-boolean flags raise `TypeError`. Association validates the
entire batch before attaching metadata.

## Attachments

- `stats.geocsv` holds the complete matched GeoCSV row, its provenance
  (`dataset_index`, `source_index`, `source_line`, and `metadata`), and an
  `association` report with the waveform snapshot, coverage ranges, and timing
  diagnostics. Coverage ranges describe support for the waveform grid. Sample
  provenance within an overlap remains unknown.
- `stats.coordinates` holds the latitude and longitude in degrees given by
  that row. These estimate the receiver position at the source
  segment's first sample. An anchor match uses that position for the whole window.

Both destinations must be absent. Attachments describe the trace at
association time. Later waveform processing can leave them out of date,
and SAC and MiniSEED serialization omit the full association report.

## SAC headers

`create_sac_header=True` requires `stats.sac` to be absent. It adds `stla`,
`stlo`, and `stdp` to a fresh ObsPy SAC baseline. Latitude and longitude
come from the matched row or window anchor. Each source depth is approximately
`measured_pressure / mbar_per_meter` metres positive downward, with pressure in
mbar. `mbar_per_meter` must be finite and positive and defaults to 100.0.
For a clipped or combined window, `stdp` is the arithmetic mean of the
available depths from the source rows with sample coverage. Each distinct row
with pressure contributes once, with equal weight regardless of overlap or
covered duration. The raw GeoCSV attachment retains the anchor row as supplied.

The projection accepts measured pressure from 0 to 1,125,000 mbar (1,125 bar)
and individual depths from 0 to 11,250 m, inclusive. Values outside these
ranges raise before attachment. Source quality D (REQ) may omit pressure.
`stdp` is undefined when every covering row lacks pressure.
Elevation (`stel`) is undefined. Write with ObsPy's `Trace.write` or
`Stream.write`.

[Association tutorial](../tutorials/03_associate.md) ·
[Matching rules and report fields](../reference/association-details.md) ·
[SAC storage and verification](../reference/sac-verification.md)
