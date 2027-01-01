# mermaid-geocsv

[![Tests](https://github.com/Bathymetrix/mermaid-geocsv/actions/workflows/tests.yml/badge.svg?branch=main&event=push)](https://github.com/Bathymetrix/mermaid-geocsv/actions/workflows/tests.yml)
[![Python 3.11–3.14](https://img.shields.io/badge/Python-3.11%E2%80%933.14-blue)](docs/installation.md#supported-python-versions)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)

Fetch and read MERMAID GeoCSV metadata, associate it with [ObsPy](https://docs.obspy.org/) waveforms,
and optionally create SAC station location headers for writing with ObsPy.

Geographic metadata describe the MERMAID receiver (station), including its
approximate depth from water pressure. Optional SAC projections populate only
`stla`, `stlo`, and `stdp`. The depth scale defaults to `mbar_per_meter=100.0`.
For a merged window associated with `allow_trimmed_or_merged=True`, latitude
and longitude come from the anchor and depth is the mean of available
pressure-derived depths from its coverage rows.
Defined SAC station depth ranges from 0 to 11,250 m positive downward.
Earthquake-source metadata and `ev*` header
projections are outside this package's scope.

The reader uses the [MERMAID GeoCSV 1.0.0-rc6 schema](reference/format-spec.md).
It returns typed pandas tables with 20 columns, starting with `record_type`,
and preserves separate measured and derived values, source order, and provenance.
Two literal location spaces represent a known blank code.
GPS fixes retain available `measured_clock_error` (MER) or HDOP and
VDOP (LOG). Automaid writes HDOP and VDOP to three decimal places.
Pressure columns use nullable integers in mbar, preserving signed gauge readings.

Each GeoCSV `waveform` row supplies the estimated receiver position at the
start of the corresponding waveform segment, along with measured pressure
when available. Association compares starts in integer UTC nanoseconds,
including dates stored at microsecond precision by the reader.
Coordinate elevation is absent and SAC `stel` is undefined.

## Install

Supports Python 3.11–3.14. From the cloned repository (macOS/Linux):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
```

If `.venv` already exists, activate it and skip the creation step. The standard
installation includes pandas 2.3.3 or newer and ObsPy 1.5.1 or newer. It supports
`fetch`, `read`, `associate`, and optional SAC header creation.

See the [installation guide](docs/installation.md) for dependency support,
CI coverage, and notebook setup.

## Quick start

GeoCSV instrument files and included fixtures use `.csv` filenames.

```python
from mermaid import geocsv

from pathlib import Path

path = Path("data/fixtures/schema-1.0.0-rc6/P0006.csv")
tables = geocsv.read(path)
print(tables[0].head())
```

For waveform association, use the included
original MiniSEED example with the P0006 table:

```python
from obspy import read as read_waveforms

mseed = Path("data/fixtures/P0006/waveforms/20180629T170731.06_5B3F1904.MER.DET.WLT5.mseed")
trace, = read_waveforms(str(mseed))
geocsv.associate(trace, tables, create_sac_header=True)
project_metadata = {
    "metadata_path": str(path),
    "source_index": trace.stats.geocsv.source_index,
    "source_line": trace.stats.geocsv.source_line,
    "mseed_filename": mseed.name,
}
# Use your own unused output filename; ObsPy writes the projected SAC headers.
# trace.write("my-output.sac", format="SAC")
```

Retain `project_metadata`, the source GeoCSV and original MiniSEED with the
research project. SAC does not preserve the complete GeoCSV attachment. This is
an example of project metadata, not a package-managed sidecar contract.

## API and tutorials

The numeric prefixes give the recommended execution order. Each tutorial is a
short, standalone walkthrough with matching Markdown and notebook versions;
no tutorial depends on another tutorial's state. Local examples use included
fixtures. The live fetch example requires an rc6 snapshot in the public testing
collection. EarthScope downloads three P0006 detections,
associates their metadata, and compares SAC exports with independent fixtures.

| Operation | Purpose | Guide | Notebook |
| --- | --- | --- | --- |
| [`geocsv.fetch`](docs/fetch.md) | Retrieve verified GeoCSV files to disk or memory. | [01_fetch.md](tutorials/01_fetch.md) | [01_fetch.ipynb](tutorials/01_fetch.ipynb) |
| [`geocsv.read`](docs/read.md) | Parse local paths, bytes, or fetch results into dataset tables. | [02_read.md](tutorials/02_read.md) | [02_read.ipynb](tutorials/02_read.ipynb) |
| [`geocsv.associate`](docs/associate.md) | Attach uniquely matched metadata and coordinates to ObsPy waveforms in place. | [03_associate.md](tutorials/03_associate.md) | [03_associate.ipynb](tutorials/03_associate.ipynb) |
| SAC headers and ObsPy writing | Use `associate(..., create_sac_header=True)`, then ObsPy `Trace.write` or `Stream.write`. | [04_write-sac.md](tutorials/04_write-sac.md) | [04_write-sac.ipynb](tutorials/04_write-sac.ipynb) |
| EarthScope workflow | Download P0006 waveforms, associate metadata, and verify SAC exports. | [05_earthscope.md](tutorials/05_earthscope.md) | [05_earthscope.ipynb](tutorials/05_earthscope.ipynb) |
| Plot GeoCSV measurements | Use pandas and Matplotlib downstream. | [06_plotting.md](tutorials/06_plotting.md) | [06_plotting.ipynb](tutorials/06_plotting.ipynb) |

The public testing collection uses immutable, manifest-pinned snapshots.
`geocsv.fetch` limits pointer and manifest size, keeps HTTPS redirects on
HTTPS, requires the exact manifest filename `{instrument_id}.csv`, and reuses
verified local copies.
`geocsv.read` verifies the exact bytes it parses from disk or memory fetch
results and requires the parsed station to match the manifest instrument ID.
Unit tests serve rc6 fixtures over local HTTP and replay saved EarthScope
responses.
See the [hosting runbook](https://github.com/Bathymetrix/bathymetrix-site/blob/master/docs/geocsv-hosting.md).

Further details are available in the [association report reference](reference/association-details.md),
[SAC verification reference](reference/sac-verification.md), and
[fixture inventory](data/fixtures/README.md).

Developed and maintained by [Bathymetrix®](https://bathymetrix.com).

Measurement rows supply observations. Derived times and estimated positions
come from automaid. The `producer` comment identifies the software version.

`source_index` is the zero-based index of a CSV data record. `source_line` is
the one-based physical line where that record begins. In a parsed table,
`table.attrs["geocsv"].line_numbers[source_index]` gives that line number.
Preserve the original `source_index` labels and name when filtering or sorting
tables for association. Every waveform row must retain its complete SNCL,
timezone-aware start, positive integer sample count, and finite positive sample rate.
Association accepts the list of parsed tables as `tables`.
