# Associate GeoCSV metadata with a waveform

`geocsv.associate` attaches metadata from the matching GeoCSV `waveform` row
and MERMAID receiver (station) coordinates to an ObsPy Trace or Stream.
Each row describes an original contiguous segment. The included
MiniSEED and GeoCSV fixtures let these examples run offline.

Companions: [Markdown](03_associate.md) · [Notebook](03_associate.ipynb).

## Setup

From the cloned repository, activate your environment and install the package:

```bash
source .venv/bin/activate
python -m pip install .
```

See [installation and notebook setup](../docs/installation.md) if needed. Run the
Python examples in order from the repository root, `docs/`, or `tutorials/`.

## 1. Read and associate one MiniSEED trace

```python
from pathlib import Path
from obspy import read as read_waveforms
from mermaid import geocsv

root = Path.cwd()
if root.name in {"docs", "tutorials"}:
    root = root.parent

example_dir = root / "data/fixtures/P0006/waveforms"
waveform_path = example_dir / "20180629T170731.06_5B3F1904.MER.DET.WLT5.mseed"
tables = geocsv.read(root / "data/fixtures/schema-1.0.0-rc4/P0006.csv")
trace = read_waveforms(str(waveform_path))[0]
geocsv.associate(trace, tables)
```

Association modifies the supplied waveform in place and returns `None`.
It preserves the waveform samples and native headers. Inspect the attached
the matched metadata and station coordinates:

```python
print(trace.stats.geocsv.record_type)
print(trace.stats.coordinates)
print(trace.stats.geocsv.association.type)  # single_segment
```

The default match requires the same network, station, location, channel,
sample count, and agreeing sample rate, with starts within 1 ms. A missing
or ambiguous match raises an error. For another attempt, reread the MiniSEED:
association requires fresh `stats.geocsv` and `stats.coordinates` destinations.

Keep the original `source_index` when filtering or sorting the GeoCSV table
for association. An index reset such as `reset_index(drop=True)` removes the
source row labels and causes association to raise.
An invalid matching key in any waveform row raises before association attaches
metadata to any trace.

These small GeoCSV subsets are demonstration fixtures. Use complete histories
for research; omitted rows could affect uniqueness. See the
[rc4 subset provenance](../data/fixtures/schema-1.0.0-rc4/README.md)
and [original waveform provenance](../data/fixtures/P0006/waveforms/README.md).

## 2. Associate a Stream

ObsPy can read the three included MiniSEED files for this float using a wildcard.
The same call associates every trace in the Stream:

```python
stream = read_waveforms(str(example_dir / "*.mseed"))
geocsv.associate(stream, tables)
for item in stream:
    print(item.id, item.stats.geocsv.source_index)
```

Association validates the whole Stream before writing any attachments. The
[association tests](../tests/test_associate.py) exercise batch failures.

## 3. Associate a clipped window

By default, a clipped trace fails the original start/count match. Opt in to
`allow_clipped_or_combined=True` to use the source segment containing its first sample:

```python
window = read_waveforms(str(waveform_path))[0]
window.trim(starttime=window.stats.starttime + 1,
            endtime=window.stats.endtime - 1)
geocsv.associate(window, tables, allow_clipped_or_combined=True)
print(window.stats.geocsv.association.type)  # anchor_segment
```

The source must cover every retained waveform sample. The attached position
remains the source segment's first-sample position, adopted for the window
using the unchanged producer estimate. Clip or combine waveforms before
association so the report describes the final window.

## 4. Associate a combined window

This real P0045 example explicitly merges two overlapping original segments
with ObsPy, taking the later trace's values in the overlap. This is a processing
choice, not a reconstruction of archive lineage. The
[fixture notes](../tests/fixtures/association/P0045_20220115/README.md) record
the sample placement and source provenance.

```python
combined_dir = root / "tests/fixtures/association/P0045_20220115"
combined = read_waveforms(str(combined_dir / "*.mseed"))
combined.merge(method=1, interpolation_samples=0, misalignment_threshold=0)
combined_tables = geocsv.read(root / "data/fixtures/schema-1.0.0-rc4/P0045.csv")
geocsv.associate(combined, combined_tables, allow_clipped_or_combined=True)
report = combined[0].stats.geocsv.association
print(report.type)  # anchor_segment
for segment in report.coverage_segments:
    print(segment.source_index, segment.waveform_sample_start, segment.waveform_sample_stop)
```

Each output line gives the `source_index` of a contributing GeoCSV row and
its start-inclusive, stop-exclusive range on the combined waveform grid.
The ranges overlap and their union covers the entire window.

With SAC projection enabled, the anchor supplies latitude and longitude. Each
covering row with pressure contributes one depth to the arithmetic mean. Both
rows in this example are REQ segments with missing pressure, so SAC `stdp`
would be undefined.

For optional `create_sac_header=True` and writing with ObsPy, see the
[SAC tutorial](04_write-sac.md). See the [association API](../docs/associate.md)
and the [matching and report reference](../reference/association-details.md).
