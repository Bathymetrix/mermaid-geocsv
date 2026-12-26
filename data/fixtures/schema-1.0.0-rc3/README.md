# Producer rc3 examples

These contiguous subsets preserve the header and selected CSV data records
byte-for-byte from
`geo_DET_REQ.csv` in processed commit `d5069f4206c0b7e51695bb8131008773146f4701`,
produced by automaid v4.12.0 at `becab2f2efa4bafd868e267d095ed4d9bbadee31`.

The [manifest](manifest.json) records the SHA-256 of each subset and its
complete source file. The ranges of CSV data record indices are zero-based
and half-open. Add the range start to a subset's `source_index` to obtain
the corresponding index in the complete export. The P0006 subset retains
the first 300 CSV data records, including the EarthScope tutorial acquisitions.
P0045 retains nearby candidates and pressure observations around the overlapping
segments used in the combined-window example. Subset association establishes
uniqueness within the subset.

`P0006-clock-reset.csv` retains nearby pressure and MER/LOG GPS fixes
around the 2019-05-07 acquisition-board reset. Its source range and hashes
are recorded in `measurement_example` in the manifest.
