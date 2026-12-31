# RC5 fixture subsets

These fixtures project the [archived rc4 subsets](../schema-1.0.0-rc4/README.md)
onto the rc5 layout. The acquisition-board clock error moves to column 9
under `measured_clock_error`, and the final source basename field is omitted.
All retained field values, row order, source indices and physical line numbers
are preserved. The original `created` and `producer` comments identify the
source export.

The [manifest](manifest.json) records each rc5 fixture hash, the corresponding
rc4 subset hash and the full source export hash. The zero-based, half-open
record ranges give the original CSV data record indices. Add the range start
to a fixture's `source_index` to recover the index in the full export.

`P0006.csv` covers the first 300 records, including the EarthScope tutorial
acquisitions. `P0045.csv` includes the overlapping segments and nearby
pressure observations used in the combined-window example.
`P0006-clock-reset.csv` covers GPS fixes and pressure observations around
the 2019-05-07 acquisition-board reset.
