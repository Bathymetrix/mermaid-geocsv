# Association details

`geocsv.associate` attaches source metadata and receiver coordinates to
MiniSEED-derived ObsPy traces. The [association tutorial](../tutorials/03_associate.md)
provides executable examples. The [API reference](../docs/associate.md) summarizes
the interface. This reference defines the report fields and details the validation
rules and their timing rationale.

## Scope and authority

Association describes MERMAID receiver (station) locations. Optional SAC
projections supply only `stla`, `stlo`, and `stdp`; the pressure-derived
`stdp` is approximate station depth. Earthquake-source metadata and `ev*`
projections are outside this package's scope.

Waveform identity, timing, measured sampling rate, loaded sample count,
calibration, and samples remain authoritative. Association validates them
against GeoCSV; it never repairs a mismatch by rewriting either source.
Paired SAC files are independent comparison references, never association
inputs or sources of missing metadata.

Eligible rc4 rows have `record_type == "waveform"`. These describe original
contiguous detected and requested acquisitions. Matching uses `derived_time`,
`sample_count`, `sample_rate`, and the four lowercase SNCL columns. The raw
attachment preserves all original rc4 column names and raw values, including
`source_filename`. GPS-only `measured_hdop`, `measured_vdop` and `clock_offset`
remain missing on waveform attachments. A repeated request may originate in a
different MER file from the one named in the deduplicated row. The
source filename is provenance and is independent of matching identity.

In the MERMAID construction, each original contiguous segment has one
GeoCSV `waveform` row. Multiple traces may independently match the same row,
including identical waveforms requested in different MER files. One trace
must resolve to exactly one row.

Position is the producer-estimated receiver position at the **source segment's first sample time**,
independent of duration or repeat-request date. It is not averaged over the
waveform.

## Matching original traces

The signature is `associate(waveforms, tables, *, time_tolerance_seconds=0.001,
allow_clipped_or_combined=False, create_sac_header=False, mbar_per_meter=100.0)`.
It modifies a Trace or Stream in place and
returns `None`. Supply tables from `geocsv.read` with their original
source indices and immutable GeoCSV metadata.

A standard match requires:

1. Exact, complete Network, Station, Channel, and Location. Only Location may
   be the known blank code of exactly two ASCII spaces, matching only waveform
   location `""`. Both source spaces remain in the table and raw attachment.
   Empty decoded source Location and other whitespace-only codes are invalid; codes are not trimmed,
   relabeled, or treated as wildcards. This validates presence, not the
   complete SEED character set or code lengths.
2. Timezone-aware source starts within the inclusive absolute
   `time_tolerance_seconds` of the waveform start. Comparisons use full UTC integer
   nanoseconds, including dates stored in microseconds outside pandas'
   nanosecond range. The default is 1 millisecond. An override must be finite
   nonnegative seconds, and zero requires exact equality. `None` is invalid.
   Fractional-nanosecond tolerances are floored for comparison with integer
   time differences. Source lexical resolution does not enlarge the tolerance.
3. GeoCSV `sample_count == stats.npts == len(data) > 0` exactly, with loaded,
   unmasked samples. There is no sample-count tolerance.
4. Finite positive rates satisfying the inclusive floating-point endpoint
   check `waveform_rate - 0.00001 <= source_rate <= waveform_rate + 0.00001`, in Hz.
   The 0.00001 Hz threshold is an agreement criterion, not an instrument
   accuracy bound or proof that whole-trace sampling grids agree.

data_quality is retained independently from MiniSEED quality and does not
filter or disambiguate matches. See the [data-quality reference](mermaid-data-quality.md)
for DET Q, REQ D, raw-buffer R, and legacy archive M distinctions.

Before matching, each supplied table with waveform rows must have a unique
integer index named `source_index`. Every index label in the table must
exist in that table's original source line map. Filtering and sorting can
preserve these labels. Keep the original row values and labels for citations
back to the source file.

Source preflight checks every GeoCSV `waveform` row for complete SNCL, a
timezone-aware `derived_time`, a positive integer `sample_count`, and a
finite positive `sample_rate` declared in hertz. A missing or invalid key
field raises with the source, CSV data record index, and physical line. Source
preflight also rejects duplicate complete matching keys across supplied
datasets. Different counts can disambiguate the same SNCL/start. Full schema
validation is performed by `geocsv.read`.

Event lookup groups complete SNCL and sorts UTC starts once per call. Every
trace must then resolve to one eligible row under the actual tolerance,
count, and rate rules. Zero or multiple matches raise `ValueError` with
source/candidate context. All matches and fallback coverage checks finish
before projections are built; all projections validate before any trace is
modified. Unsupported waveform argument types raise `TypeError`.

## Fresh attachments and coordinates

Both `stats.geocsv` and `stats.coordinates` must be absent, even if empty or
apparently equivalent. Every trace gets new containers populated only from
its matched row, dataset provenance, and documented projection rules.
Nothing is merged, overwritten, deleted, or filled from existing trace
metadata. A failed batch leaves all supplied traces unchanged.

`stats.geocsv` contains a mutable snapshot of the complete matched GeoCSV row, with
original field names, values, and missingness, plus:

| Key | Meaning |
| --- | --- |
| `source_line` | One-based physical starting line of the matched CSV data record. |
| `source_index` | Zero-based index of the CSV data record in the original file. |
| `dataset_index` | Position of the matched table in the supplied table list. |
| `metadata` | That table's immutable `GeoCSVMetadata`, including units and source/download provenance. |
| `association` | Nested association report described below. |

These keys and ObsPy `AttribDict` attribute/method names are reserved against
source-column collisions. A collision raises before mutation; fields are
never silently renamed or discarded.

Coordinates require a complete finite latitude/longitude pair, within
[-90, 90] and [-180, 180], declared in `degrees_north` and `degrees_east`.
Missing either component raises; there are no per-field missing-data switches.
The ten core Stats defaults, optional namespaces, and processing history are
distinguished in the [source-based Stats reference](obspy-stats-reference.md).

### Association report

`stats.geocsv.association` is a fresh nested ObsPy `AttribDict` for each trace.
All nested mappings, including entries in the `coverage_segments` tuple, support
both key and attribute access. It contains outputs only, not input tolerances.

| Field | Meaning |
| --- | --- |
| `type` | `single_segment` for strict original-segment matching; `anchor_segment` for the explicit containing-anchor fallback. A clipped window within one source segment can have type `anchor_segment`. |
| `waveform` | Association-time snapshot: `network`, `station`, `location`, `channel`, `starttime`, `endtime`, `sampling_rate_hz`, and `sample_count`. Times are fresh ObsPy `UTCDateTime` values preserving nanoseconds. |
| `coverage_segments` | Chronological tuple of contributing source-segment descriptions. For a strict match, contains only the matched source segment. |
| `waveform_start_offset_seconds` | Signed waveform start minus anchor start, computed using integer nanoseconds. An interior window can have a large positive offset; this is not its sample-grid error, a clock correction, or an uncertainty. |
| `max_sample_grid_offset` | `seconds`, `dataset_index`, `source_index`, `source_line`, and `waveform_sample_index` identifying the largest absolute timing difference among retained first/last sample pairs of contributing source ranges. |
| `max_sample_rate_difference` | `hz`, `dataset_index`, `source_index`, and `source_line` identifying the largest absolute source/waveform rate difference. |

Each `coverage_segments` entry contains:

| Fields | Meaning |
| --- | --- |
| `network`, `station`, `location`, `channel` | Complete source identity, including the literal two-space known blank Location. |
| `starttime`, `endtime` | Full original source segment bounds as UTCDateTime values. End is the last sample, computed as `derived_time + (sample_count - 1) / sample_rate`, rounded to integer nanoseconds. |
| `sampling_rate_hz`, `sample_count` | Original source rate/count, not a clipped count. |
| `dataset_index` | Zero-based position of the dataset in the supplied DataFrame list. |
| `source_index` | Zero-based index of the CSV data record across the file, excluding headers and comments. |
| `source_line` | One-based physical starting line in that source file, counting headers, comments and blank lines; `None` if the physical line is unavailable. |
| `waveform_sample_start`, `waveform_sample_stop` | Clipped contributing waveform range, zero-based, start inclusive and stop exclusive. Overlaps may appear in different entries and are counted once for coverage. |

`len(association.coverage_segments)` gives the source segment count. Source
indices and line numbers refer to the file actually parsed, including a fixture
subset; they are not indices into an unparsed full history. Dataset indices
refer to the supplied list, which can combine files.

The geographic anchor is identified by `stats.geocsv.dataset_index` and
`stats.geocsv.source_index`. It need not be the first chronological
coverage entry: an earlier segment ending just before the waveform start can
contribute a retained boundary sample under the half-sample placement rule.

Grid diagnostics use the retained boundary pairs evaluated by the coverage
check, with the same integer-nanosecond arithmetic. The per-segment grids have
constant rates; these endpoints characterize their accumulated linear drift,
subject to nanosecond rounding. Sample timing arithmetic uses a fixed local
Decimal context with 28 significant digits and round-to-nearest, ties-to-even.
This is not a comparison of waveform sample values. Strict matching still
validates start/count/rate only: its reported
last-sample disagreement does not introduce a new endpoint acceptance check.
For equal maxima, select the first segment in chronological order (ties by
dataset then source index), and its first boundary sample before its last.

The report is a mutable association-time snapshot. Later changes to waveform
Stats, source tables, or other traces do not refresh it. Association never
moves or interpolates samples. Coverage entries show that the supplied rows
support the waveform grid. They leave sample lineage unresolved,
including which source supplied particular values in an overlap. SAC and
MiniSEED headers omit the full association report.

Association provenance is guaranteed only in this in-memory attachment at
initial association. Users may persist it in sidecars in any format they
choose. Sidecar creation, format, fidelity and later restoration are the user's
responsibility; the package provides no sidecar writer or round-trip guarantee.

### Adopted sea-level reference

`estimated_latitude` and `estimated_longitude` supply receiver coordinates
at the first sample. `stats.coordinates` contains latitude and longitude.
Optional SAC projection leaves `stel` undefined.

## Clipped and combined windows

For `allow_clipped_or_combined=True`:

1. Use complete exact SNCL, including known empty Location, as in strict mode.
   Require zoned source timestamps and positive integer source sample_count,
   with finite positive source sample_rate declared in hertz to establish a
   source interval. Its inclusive last sample is
   `derived_time + (sample_count - 1) / sample_rate`, rounded to UTC nanoseconds.
2. Require exactly one source interval containing the waveform's first sample,
   allowing the explicit `time_tolerance_seconds` at interval boundaries. A preceding
   interval that ended earlier is not an anchor. Zero or multiple anchors raise.
3. For a nonstandard match, collect same-SNCL source intervals intersecting the
   waveform window expanded by half a waveform interval at each edge, including
   intervals beginning before the waveform. Rates must meet the inclusive
   0.00001 Hz agreement check around the waveform rate.
4. Place each source's integer sample range on the waveform grid. Clip it to
   `[0, npts)`; source samples outside the downloaded window are permitted.
   Round the source-start displacement to its nearest waveform sample index;
   the original source count fixes the range length. Retained first and last
   source samples must each remain within half a waveform interval of their
   assigned indices. Exact half-sample ties raise rather than using a rounding
   convention to choose a side. Accumulated drift beyond half an interval raises;
   do not independently round the last boundary to create additional coverage.
   Comparison is in sample units before rounding waveform times to nanoseconds;
   the report retains the existing nanosecond-rounded boundary measurements.
5. Require the union of those clipped integer ranges to cover every waveform
   sample without gaps, counting overlaps once. Source sample_count is not
   rewritten and need not equal waveform `npts`. Full source metadata coverage
   is still required; trimming the window does not waive it.
6. Reject empty or masked waveform data, incomplete coordinates, existing
   destination containers, and other invalid inputs as before. Waveform
   `npts == len(data)` remains required. All matches and projections validate
   before any trace is modified.

If the unique containing anchor also passes the standard match, the label
remains `single_segment`; coverage validation applies to the fallback.
Multiple containing anchors raise even when one passes standard matching.
Errors include affected trace indices, source paths or download URLs, dataset
and source indices, and one-based physical starting lines. No anchor is chosen
automatically and no partial attachment is made.

### Separate absolute matching from grid placement

`time_tolerance_seconds` uses its 1 millisecond default for strict original-start
matching and containing-anchor boundaries. It never controls coverage-grid
placement; even zero does not require coincident grids in the anchor fallback.
The rule is strictly `abs(grid offset) < 0.5 / waveform_sampling_rate`.
It is fixed, rate-dependent, and has no separate public knob:
approximately 12.5 ms at 40 Hz, 25 ms at 20 Hz, and 200 ms at 2.5 Hz.

This explicitly accepts different grid phases and sub-sample timing
discontinuities. It establishes compatible sample coverage, not exact timing
agreement, absence of physical gaps, an unmodified acquisition, or reconstruction
of original overlap values. No waveform sample or timestamp is moved or
interpolated. Exact SNCL (including Location), unique anchor, source rate
agreement, source counts and complete union coverage remain required. Strict
`single_segment` acceptance does not gain a new endpoint check.

The half-interval scale is chosen to mirror ObsPy's MiniSEED reader in
`obspy/io/mseed/src/obspy-readbuffer.c`: it sets
`hptimetol = (hptime_t) (0.5 * segmentCurrent->hpdelta)` and accepts record
joins within that limit. Association uses a strict inequality because an exact
midpoint has two equally near sample indices. Thus we mirror the reader's
half-sample scale, not its inclusive endpoint or complete joining algorithm:
association compares whole source ranges to an already assembled Trace.
Several record-join errors may accumulate, so a Trace accepted by the reader
can still fail coverage. The inspected checkout is
`50033e1daf95233cd4f30e95a49c37fd50be2ccd`; installed ObsPy is separately 1.5.1.

ObsPy Stream merging is a separate operation; its default cleanup threshold
is 0.01 sample intervals, not the MiniSEED reader's half-sample join scale.
Choose merge behavior explicitly before association.

## Geographic meaning and later processing

Association copies latitude and longitude from the matched GeoCSV row. For
combined or clipped windows, these are the containing anchor's coordinates.
Optional SAC depth is the arithmetic mean of available pressure-derived depths
from the rows in the coverage report. The raw anchor attachment preserves its
pressure value, including missing pressure. Consult the automaid version in
the GeoCSV `producer` comment for scientific estimation methods and assumptions.

Associate the final waveform after any clipping or merging. Later changes to
Stats, samples, or source tables do not refresh attachments or projections.
ObsPy merging can retain an earlier trace's metadata while changing its count
and extent; a retained association label is not revalidated. No original
sample-contribution history is reconstructed.

Optional `create_sac_header=True` adds fresh SAC station headers for either
association label. The flag must be a Python bool; the default False leaves
existing SAC headers untouched. See the [SAC mapping](../docs/associate.md#sac-headers) for missing pressure and
the [SAC verification reference](sac-verification.md) for storage and comparison limits.

## Timing evidence

The automaid writer serializes already corrected waveform starts
as UTC with six fractional digits, rounding exact microsecond ties to even.
Historical pre-migration output retained milliseconds. Association must not apply
`time_correction_applied` again. The unchanged default start tolerance retains its
historical fixture basis; the new spelling does not justify tightening it. The
[fixture evidence](../data/fixtures/schema-1.0.0-rc4/README.md)
records the bounded sample behind that choice; it is not a clock-accuracy
specification. The MERMAID timing convention gives stored digits finer than
0.01 s no physical accuracy claim. Preserve those digits anyway.

Precise sampling intervals remain meaningful with coarser absolute clock
accuracy. Rate from an independently measured first-to-last duration is
`(npts - 1) / duration`; a duration spanning `npts` whole intervals uses
`npts / duration`. Deriving rate from ObsPy's rate-derived endtime is circular.
Raw-MER and encoding precision remain an
[open investigation](https://github.com/earthscopeoceans/automaid/blob/master/docs/geocsv.md#mermaid-sampling-rate-follow-up).

The [P0045 fixture](../tests/fixtures/association/P0045_20220115/README.md)
and [preserved P0006 service response](../tests/fixtures/association/P0006_20180713_earthscope/README.md)
exercise differing source-grid phases and overlapping ranges. Their provenance,
counts, and measured offsets are maintained with the fixtures. Coverage cannot
identify which source supplied overlap values or detect gaps filled upstream;
see [open scientific questions](../notes/open-questions.md#association-scientific-questions).
