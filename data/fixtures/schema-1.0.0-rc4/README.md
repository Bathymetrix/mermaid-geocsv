# RC4 fixture subsets

These fixtures use CSV data records from the [archived rc3 producer
subsets](../schema-1.0.0-rc3/README.md). The two header edits select the rc4
schema and rename the first column to `record_type`. All data records are
byte-identical to the rc3 subsets. The retained `created` and `producer`
comments identify the source export.

The [manifest](manifest.json) records the SHA-256 of each rc4 fixture, its rc3
subset, and the full source export. The source record ranges are zero-based
and half-open. Add the range start to a fixture's `source_index` to obtain
the corresponding index in the full export. The source manifest records the
processed and producer revisions.

`P0006.csv` retains the first 300 records, including the EarthScope tutorial
acquisitions. `P0045.csv` retains nearby candidates and pressure observations
around the overlapping segments in the combined-window example.
`P0006-clock-reset.csv` retains pressure observations and MER/LOG GPS fixes
around the 2019-05-07 acquisition-board reset.
