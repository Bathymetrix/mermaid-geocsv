# Producer rc3 examples

These contiguous subsets preserve header and selected data-row bytes from
`geo_DET_REQ.csv` in processed commit `d5069f4206c0b7e51695bb8131008773146f4701`,
produced by automaid v4.12.0 at `becab2f2efa4bafd868e267d095ed4d9bbadee31`.

The [manifest](manifest.json) records the SHA-256 of each subset and its
complete source file. Ranges are zero-based and half-open. Adding the range
start to a subset source index identifies the complete source record. P0006
retains its first 300 records, including the EarthScope tutorial acquisitions.
P0045 retains nearby candidates and pressure observations around the overlapping
segments used in the combined-window example. Subset association establishes
uniqueness within the subset.

`P0006-clock-reset.geocsv` retains nearby pressure and MER/LOG GPS fixes
around the 2019-05-07 acquisition-board reset. Its source range and hashes
are recorded in `measurement_example` in the manifest.
