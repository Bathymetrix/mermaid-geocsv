# SAC writing and verification

The [association API](../docs/associate.md#sac-headers) defines the station-field
mapping and missing-depth convention. The [SAC tutorial](../tutorials/04_write-sac.md)
demonstrates writing with ObsPy.

## Writing and precision

Keep ObsPy's default `keep_sac_header=True`; False discards these projections.
ObsPy supplies native identity, timing, sampling, and default SAC headers.
Conversion preserves native Stats, calibration, samples, and processing history.
It does not remove response or convert raw counts to pressure. ObsPy's mapping
of `stats.calib` to `scale` is not a GeoCSV calibration promise.

Binary SAC stores samples and floating headers as float32. Large integer
samples can lose precision, and UTC nanoseconds need not survive. The inspected
ObsPy writer emits SAC version 6; version 7's double-precision footer does not
make that write path lossless. Ordinary strings occupy eight-byte slots
(event name uses two); arbitrary dictionary keys do not become file headers.
Full GeoCSV rows and their provenance are not serialized into SAC.

A SAC file contains one trace. ObsPy writes separate numbered files for a
multi-trace Stream and overwrites existing filenames. An exclusively opened
binary file (`open(..., "xb")`) can enforce overwrite refusal. An I/O failure
can leave partial files; batch writing is not transactional. The package
performs no export-time validation. The publisher owns
[final waveform and SAC verification](https://github.com/Bathymetrix/mermaid-publisher/blob/main/docs/geocsv/sac-verification.md).

## Independent comparison references

Paired automaid SAC fixtures are read separately after association. They never
supply matching hints, defaults, or pressure. The portable tests compare:

- `stla` and `stlo`: half a six-decimal GeoCSV unit plus one float32 spacing
  at the reference coordinate.
- `stel` and `stdp`: the mapped values at float32 storage precision, preserving
  undefined REQ depth.
- Samples: equality with the native samples converted to float32; independent
  original-pair comparisons also check reference samples.
- Native identity, count, interval, and absolute first-sample time. The
  original-pair tests use a 1 microsecond start-time comparison allowance;
  this is fixture evidence, not a universal SAC accuracy guarantee.

These checks do not promise whole-header or byte-for-byte equivalence. SAC
references can contain instrument, orientation, trigger, or calibration fields
without a GeoCSV mapping. Compare absolute sample times rather than requiring
the same split between reference-time fields and `b`.

See [fixture provenance](../data/fixtures/schema-1.0.0-rc6/README.md) for sampled
product coverage and [open questions](../notes/open-questions.md#deferred-workflows-and-mappings)
for deferred mappings. The read-only source reference is ObsPy commit
`50033e1daf95233cd4f30e95a49c37fd50be2ccd`, especially
[conversion](https://github.com/obspy/obspy/blob/50033e1daf95233cd4f30e95a49c37fd50be2ccd/obspy/io/sac/util.py)
and [header definitions](https://github.com/obspy/obspy/blob/50033e1daf95233cd4f30e95a49c37fd50be2ccd/obspy/io/sac/header.py).
This is distinct from the installed ObsPy version used for each test run.
