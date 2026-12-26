# P0006 EarthScope tutorial fixtures

Three original DET MiniSEED/SAC pairs were refreshed verbatim from
`$MERMAID/processed/452.020-P-06/` at commit
`d5069f4206c0b7e51695bb8131008773146f4701`. The unmodified EarthScope
responses were collected on 2026-10-27.

| CSV data record index in the complete export | Original basename | Samples |
| ---: | --- | ---: |
| 98 | `20180629T170731.06_5B3F1904.MER.DET.WLT5` | 4,832 |
| 169 | `20180712T065158.06_5B4748AE.MER.DET.WLT5` | 4,448 |
| 239 | `20180715T224815.06_5B4C1D4F.MER.DET.WLT5` | 5,440 |

The detections are isolated examples in the complete history. GeoCSV row 100
describes a REQ segment whose saved response has a different start and ambiguous
containing anchors; see the [unresolved discrepancy](../../../../notes/open-questions.md#p0006-july-6-req-response-det-start-with-req-count).

`earthscope/record_*.mseed` stores the unmodified public service responses
saved by ObsPy `Client.get_waveforms(filename=...)`. Each request uses complete
SNCL `MH.P0006.00.BDH`, one-second margins, and no quality filter. The manifest
records request URLs/parameters, retrieval times based on file modification
times immediately after saving, response hashes, and parsed waveform headers.
The recorded requests used millisecond-resolution GeoCSV starts and the
declared sample rates. The current tutorial computes its bounds from the
six-digit rc3 starts and rates. For these examples, both tutorial bounds are
about 0.095–0.624 ms later than the recorded bounds. The offline tests check the
tutorial's request arguments and replay the saved bytes from the original
requests without trimming or rewriting them. The manifest preserves the exact
historical request bounds.

Responses are not byte-identical to original MiniSEED files: saved responses
carry quality M and originals carry Q. Their identity, rate, count, and samples
agree exactly. Download-minus-original start differences are −6 µs, 0 µs, and
−1 µs for the segments at GeoCSV indices 98, 169, and 239 respectively. The manifest records them in
integer nanoseconds, and the tutorial checks them explicitly without changing
any timing. Their cause is not established. Current tests associate all three as `single_segment` using the [rc3 P0006 prefix](../../schema-1.0.0-rc3/P0006.csv), which retains their source indices.

SAC files are independent output comparison references, never association
inputs. Their samples agree with the downloaded counts at SAC float32
precision. The [EarthScope tutorial](../../../../tutorials/05_earthscope.md)
compares identity, absolute start, count, interval, samples, and stla/stlo/stdp
after export. It documents units, precision, and the limited header coverage.
Live downloads can differ from the saved responses. Keep the fixture bytes
for offline replay.

[`manifest.json`](manifest.json) records source/resolved paths, byte counts,
SHA-256 hashes, complete-history indices and physical lines, and ObsPy versions.
The inspected source checkout and installed runtime are recorded separately.
