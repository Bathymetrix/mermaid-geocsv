# Download P0006 waveforms and verify SAC export

Read the included P0006 GeoCSV subset, download three detections from EarthScope
with ObsPy, and compare each associated SAC export with independent
MiniSEED and SAC references.

Companions: [Markdown](05_earthscope.md) · [Notebook](05_earthscope.ipynb).

## Setup

From the cloned repository, activate your environment and install ObsPy support:

```bash
source .venv/bin/activate
python -m pip install '.[obspy]'
```

See [installation and notebook setup](../docs/installation.md). Run the Python
examples from the repository root, `docs/`, or `tutorials/`. The live waveform
requests require internet access. The GeoCSV subset and original references
are local. Tutorial tests replay [saved EarthScope responses](../data/fixtures/P0006/waveforms/manifest.json).

## 1. Open the matching rc3 GeoCSV fixture

The [P0006 subset](../data/fixtures/schema-1.0.0-rc3/README.md) retains the
original export indices of the three detections and nearby candidate records.

```python
from pathlib import Path
from mermaid import geocsv

root = Path.cwd()
if root.name in {"docs", "tutorials"}:
    root = root.parent

tables = geocsv.read(root / "data/fixtures/schema-1.0.0-rc3/P0006.csv")
table = tables[0]
print(table.loc[[98, 169, 239], ["derived_time", "sample_count"]])
```

## 2. Download and associate the first detection

Request one second on either side of the source interval to capture its first
and last samples despite the precision of the stored times and rate. This
retrieval margin is independent of the association tolerance. Use the
already-corrected `derived_time` and let EarthScope return any quality code.

The `filename` argument saves the raw response before client trimming. Read
that file as MiniSEED and require one trace. The saved response for record 98
has the original sample count and starts within the default 1 ms association
tolerance. The assertion checks the selected record and match type.

```python
from tempfile import mkdtemp

from obspy import UTCDateTime, read as read_waveforms
from obspy.clients.fdsn import Client
from obspy.io.sac import SACTrace

output_dir = Path(mkdtemp(prefix="mermaid-earthscope-"))
print(f"Downloads and SAC exports: {output_dir}")
client = Client("https://service.earthscope.org", timeout=30)


def download_detection(record_index):
    record = table.loc[record_index]
    start = UTCDateTime(record["derived_time"].isoformat())
    last_sample = start + (int(record["sample_count"]) - 1) / float(record["sample_rate"])
    raw_path = output_dir / f"P0006_record_{record_index}.mseed"
    client.get_waveforms(
        network=record["network"], station=record["station"],
        location=record["location"], channel=record["channel"],
        starttime=start - 1, endtime=last_sample + 1,
        filename=str(raw_path),
    )
    waveform, = read_waveforms(str(raw_path), format="MSEED")
    return waveform


trace = download_detection(98)
geocsv.associate(trace, tables, create_sac_header=True)
assert trace.stats.geocsv.source_index == 98
assert trace.stats.geocsv.association.type == "single_segment"
associated_traces = {98: trace}
print(trace)
```

The saved response has quality M, while the original MiniSEED and GeoCSV
record have Q. Quality is independent of matching. The separate
[July 6 REQ discrepancy](../notes/open-questions.md#p0006-july-6-req-response-det-start-with-req-count)
shows why the requested time window alone cannot establish a segment match.

## 3. Save and reopen SAC

ObsPy writes the station fields created by `associate`. `SACTrace` exposes the
stored sample interval for the comparison. See the
[SAC tutorial](04_write-sac.md) for the field mapping and writing options.

```python
sac_path = output_dir / "P0006_record_98.sac"
trace.write(str(sac_path), format="SAC")
written = SACTrace.read(str(sac_path))
print(sac_path)
```

## 4. Compare against the original MiniSEED and SAC pair

Read the independent references after exporting. The comparison checks
identity, sample count, absolute start time, interval, waveform samples, and
station fields. The saved MiniSEED responses start −6, 0, and −1 µs from their
originals, respectively. The integer-nanosecond assertions preserve these
observed differences. SAC timing comparisons allow 1 µs for these fixtures.

Exported samples must equal the waveform samples converted to float32.
The station fields `stla`, `stlo`, and `stdp` must match the GeoCSV projections
at float32 precision. The independent SAC coordinates may differ by one
float32 representable step. Depth must agree exactly. The original SAC has
zero elevation while the GeoCSV export leaves `stel` undefined. See the
[verification reference](../reference/sac-verification.md) for the storage limits.

```python
import numpy as np

fixtures = root / "data/fixtures/P0006/waveforms"


def compare_with_fixtures(waveform, exported, basename, start_offset_ns):
    original, = read_waveforms(str(fixtures / f"{basename}.mseed"))
    reference = SACTrace.read(str(fixtures / f"{basename}.sac"))
    reopened = exported.to_obspy_trace(round_sampling_interval=False)
    reference_trace = reference.to_obspy_trace(round_sampling_interval=False)

    assert waveform.id == original.id == reopened.id == reference_trace.id
    assert waveform.stats.npts == original.stats.npts == exported.npts == reference.npts
    assert waveform.stats.starttime.ns - original.stats.starttime.ns == start_offset_ns
    assert waveform.stats.sampling_rate == original.stats.sampling_rate
    assert abs(reopened.stats.starttime.ns - waveform.stats.starttime.ns) <= 1000
    reference_offset = reopened.stats.starttime.ns - reference_trace.stats.starttime.ns
    assert abs(reference_offset - start_offset_ns) <= 1000
    assert exported.delta == np.float32(waveform.stats.delta) == reference.delta
    np.testing.assert_array_equal(waveform.data, original.data)
    np.testing.assert_array_equal(exported.data, waveform.data.astype(np.float32))
    np.testing.assert_array_equal(exported.data, reference.data)

    for key, field in (("stla", "estimated_latitude"), ("stlo", "estimated_longitude")):
        assert getattr(exported, key) == np.float32(waveform.stats.geocsv[field])
        np.testing.assert_array_max_ulp(
            np.float32(getattr(exported, key)),
            np.float32(getattr(reference, key)), maxulp=1,
        )
    assert exported.stel is None
    assert reference.stel == 0.0
    assert exported.stdp == np.float32(waveform.stats.geocsv.measured_pressure / 100)
    assert exported.stdp == reference.stdp


compare_with_fixtures(
    trace, written, "20180629T170731.06_5B3F1904.MER.DET.WLT5", start_offset_ns=-6000,
)
print("Record 98: fixture comparisons passed")
```

## 5. Repeat for two more detections

Associate each new waveform with the same local table list. Keep the traces
to retain their in-memory association reports.

```python
additional_examples = [
    (169, "20180712T065158.06_5B4748AE.MER.DET.WLT5", 0),
    (239, "20180715T224815.06_5B4C1D4F.MER.DET.WLT5", -1000),
]
for record_index, basename, start_offset_ns in additional_examples:
    waveform = download_detection(record_index)
    geocsv.associate(waveform, tables, create_sac_header=True)
    assert waveform.stats.geocsv.source_index == record_index
    assert waveform.stats.geocsv.association.type == "single_segment"
    associated_traces[record_index] = waveform
    sac_path = output_dir / f"P0006_record_{record_index}.sac"
    waveform.write(str(sac_path), format="SAC")
    exported = SACTrace.read(str(sac_path))
    compare_with_fixtures(waveform, exported, basename, start_offset_ns)
    print(f"Record {record_index}: fixture comparisons passed; {sac_path}")
```

The output directory holds the three raw responses and SAC exports. Rerunning
the tutorial creates a new directory. Live EarthScope selections or timing
can differ from the recorded responses, in which case the fixture assertions
flag the difference.

[EarthScope dataselect help](https://service.earthscope.org/fdsnws/dataselect/docs/1/help/) ·
[ObsPy get_waveforms reference](https://docs.obspy.org/packages/autogen/obspy.clients.fdsn.client.Client.get_waveforms.html)
