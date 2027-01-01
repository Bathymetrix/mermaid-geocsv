# Write an associated waveform as SAC

Create station location headers with `geocsv.associate`, then write the
waveform with ObsPy.

Companions: [Markdown](04_write-sac.md) · [Notebook](04_write-sac.ipynb).

## Setup

From the cloned repository, activate your environment and install the package:

```bash
source .venv/bin/activate
python -m pip install .
```

See [installation and notebook setup](../docs/installation.md) if needed. Run the
Python examples in order from the repository root, `docs/`, or `tutorials/`.
These examples use included fixtures and run offline.

## 1. Read MiniSEED and create SAC headers

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from obspy import read as read_waveforms
from mermaid import geocsv

root = Path.cwd()
if root.name in {"docs", "tutorials"}:
    root = root.parent

example_dir = root / "data/fixtures/P0006/waveforms"
waveform_path = example_dir / "20180629T170731.06_5B3F1904.MER.DET.WLT5.mseed"
trace = read_waveforms(str(waveform_path))[0]
tables = geocsv.read(root / "data/fixtures/schema-1.0.0-rc6/P0006.csv")
geocsv.associate(trace, tables, create_sac_header=True)
print(trace.stats.sac)
```

`create_sac_header=True` requires an absent `stats.sac`. It creates ObsPy's
standard headers and adds station latitude, longitude, and approximate MERMAID
station depth. Each pressure-derived depth is `measured_pressure / mbar_per_meter`.
For a combined window, the anchor supplies latitude and longitude, and `stdp`
is the arithmetic mean of the available depths from the coverage rows.
The rc6 export leaves `stel` undefined.
Depth is in metres positive downward. `mbar_per_meter` defaults to 100.0 and
accepts a finite positive scale for the depth projection.
The projection accepts pressure from 0 to 1,125,000 mbar (1,125 bar) and
depth from 0 to 11,250 m, inclusive.
These are station-location `st*` projections; earthquake-source `ev*` headers
are not populated. The [SAC mapping](../docs/associate.md#sac-headers) defines
units and the missing-REQ-pressure exception. Samples remain raw counts.

## 2. Write and reopen a SAC file

This example uses a temporary directory that is removed when the block ends.
Use your own output path to keep the file.

```python
with TemporaryDirectory() as directory:
    output = Path(directory) / "example.sac"
    trace.write(str(output), format="SAC")
    reopened, = read_waveforms(str(output), round_sampling_interval=False)
    print(reopened)
    for field in ("stla", "stlo", "stdp"):
        print(field, reopened.stats.sac[field])
```

ObsPy's default `keep_sac_header=True` preserves the projected headers.
`round_sampling_interval=False` reads the stored SAC interval without extra
microsecond rounding. SAC stores floating headers and samples at float32
precision. Keep the associated trace if you need its full GeoCSV attachment.
ObsPy overwrites existing output filenames.

## 3. Write a Stream

Read the three original MiniSEED examples for this float into a fresh Stream,
then create headers for the whole batch. ObsPy writes one numbered SAC file
per trace when given a single output filename:

```python
stream = read_waveforms(str(example_dir / "*.mseed"))
geocsv.associate(stream, tables, create_sac_header=True)
with TemporaryDirectory() as directory:
    stream.write(str(Path(directory) / "segment.sac"), format="SAC")
    written_names = sorted(path.name for path in Path(directory).glob("*.sac"))
    print(written_names)  # segment01.sac, segment02.sac, segment03.sac
```

Associate the final waveform after clipping or merging. Later edits do not
refresh the headers. See the [association tutorial](03_associate.md) and the
[SAC verification reference](../reference/sac-verification.md) for
precision, independent SAC comparisons, and export checks.
