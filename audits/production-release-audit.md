# Production release audit

The default `geocsv.associate()` call requires a unique metadata row by complete SNCL, corrected first-sample time within tolerance, exact sample count, and compatible rate. The count and rate checks validate the waveform window against the row. The resulting association identifies the metadata used for the receiver estimate. It makes no claim about the acquisition that supplied each sample.

## Findings

- [x] **Closed — The P0006 merge-and-trim case is consistent with metadata association.** The paired P0006 DET and REQ MiniSEED fixtures were merged with ObsPy and trimmed to the original DET bounds. The trimmed trace differed from the DET original at **4,192 of 4,768 samples**. Default association returned `single_segment` and used row 237. The result identifies the unique row that matched the trace header and supplied the receiver estimate at the source segment’s first sample.

  The physical receiver has one position at a given instant. GeoCSV supplies estimates at source segment starts, and overlapping rows can have different start epochs, estimated positions, or pressure availability. In the frozen testing snapshot, **817 of 43,346 waveform rows** had overlapping same-SNCL time intervals before rate or grid compatibility checks. Rejection on overlap alone would also exclude genuine originals. Strict matching still rejects a combined trace whose header has no qualifying row. Source Q/D and MiniSEED quality remain independent observations. An EarthScope M flag cannot resolve the sample lineage. [Association rules](../reference/association-details.md#matching-original-traces) · [Data quality](../reference/mermaid-data-quality.md#association-and-archive-quality) · [P0006 fixture](../tests/fixtures/association/P0006_20180713_earthscope/README.md)

- [x] **Fixed in 0.31.1 — Download provenance could describe different bytes from those parsed.** Previously, `read()` verified a saved file, closed it, then opened it again for parsing. Replacing it between those operations with a valid payload containing a different latitude produced a table carrying the original SHA-256. A publicly constructed in-memory `GeoCSVFetchResult` also attached the original digest to the changed payload.

  **Verification.** Both result types now verify and parse the same byte snapshot. The disk regression replaces the path after the binary read and confirms that the parsed latitude and download provenance still describe the verified bytes. The memory regression checks that a same-size payload with a different SHA-256 raises `GeoCSVFetchError`. Both regressions failed before the fix and passed afterward. [`_read.py`, `read`](../src/mermaid/geocsv/_read.py#L226) · [Read integrity regressions](../tests/test_read.py#L320)

- [x] **Closed — Strict matching reports last-sample disagreement without an endpoint limit.** The absolute rate tolerance is independent of duration. A synthetic 24-hour, 2.5 Hz trace passed with an exact start and count, a source rate of 2.500009 Hz, and **311 ms** of last-sample disagreement. Half a waveform interval was **200 ms**. The report measured the discrepancy and the call succeeded.

  **Disposition.** Receiver metadata describe the first sample of the matched source segment. Last-sample disagreement remains a diagnostic for strict matches under the documented acceptance rule. [Association report and grid diagnostics](../reference/association-details.md#association-report)

- [x] **Fixed in 0.31.2 — A routine pandas operation could silently falsify row citations.** Filtering to P0006 row 237 and calling `reset_index(drop=True)` preserved `table.attrs["geocsv"]`. Association then reported source index **0**, physical line **15**, for metadata actually read from line **252**.

  **Verification.** Association now requires a unique integer index named `source_index` for each table with waveform rows and checks every label against that table's source line map. The P0006 regressions reject reset, duplicated, non-integer, and unknown labels. Filtering and sorting with preserved labels still cite row **237**, line **252**. [Association preflight](../src/mermaid/geocsv/_associate.py#L268) · [P0006 regressions](../tests/test_associate_real_waveforms.py#L116)

- [x] **Fixed in 0.31.3 — An interrupted manifest write could make a valid fetch fail on every retry.** The manifest was written directly at its final path. A simulated write persisted 10 bytes and raised `OSError`. The next fetch of the same release raised `FileExistsError`. Concurrent clients could also encounter an incomplete manifest or lose the write race even when their bytes agreed.

  **Verification.** The manifest and payloads are now written to same-directory temporary files and linked into place after writing completes. An interrupted write leaves the final manifest path available for retry. Matching manifests and payloads saved by a concurrent client are verified and reused. Conflicting bytes raise `FileExistsError` and the existing files are preserved. Regressions exercise each case. [`_fetch.py`, `fetch`](../src/mermaid/geocsv/_fetch.py#L224) · [Fetch regressions](../tests/test_fetch.py#L230)

- [x] **Closed in the consumer — ObsPy SAC read-back can shift the last sample.** On the P0006 DET fixture, default ObsPy SAC read-back moved the last sample **1.791 ms earlier**. With `round_sampling_interval=False`, the difference was **8.554 µs later**. The prior scientific audit recorded **91.717 ms** of default-reader drift for a longer P0057 window.

  **Disposition.** The SAC tutorial already uses `round_sampling_interval=False` to avoid extra interval rounding on read-back. Binary SAC still stores the interval at float32 precision. ObsPy owns serialization. First- and last-sample timing checks using the actual downstream reader settings belong to publisher and paper-workflow validation, tracked in the release checklist. [SAC tutorial](../tutorials/04_write-sac.md#2-write-and-reopen-a-sac-file) · [SAC verification reference](../reference/sac-verification.md#writing-and-precision) · [Prior timing evidence](../notes/pphc-scientific-fitness-audit-2026-12-01.md#sac-export-and-downstream-timing)

- [x] **Fixed in 0.31.4 — Association depended on ambient Decimal precision and pandas' nanosecond range.** A valid year-2300 waveform row parsed at microsecond precision, then raised a bare `OverflowError` during association preflight. Separately, setting the caller’s Decimal precision to 12 turned an unchanged, valid P0006 match into `no match`.

  **Verification.** Association now converts source timestamps in their native pandas units to Python integer nanoseconds and uses integer bounds for both matching modes. Sample timing calculations use a fixed local Decimal context. Synthetic traces in 1600 and 2300 match exactly, including when the source table is displayed in a non-UTC timezone. The P0006 strict and anchor associations produce the same reports under reduced caller precision. A fractional-nanosecond tolerance still excludes offsets past the inclusive limit. [Timestamp conversion](../src/mermaid/geocsv/_associate.py#L80) · [P0006 Decimal regression](../tests/test_associate_real_waveforms.py#L24)

- [x] **Fixed in 0.31.5 — Edited waveform rows with invalid matching keys could be skipped silently.** The reader rejects missing and timezone-naive waveform starts. After parsing, removing P0006 row 238’s start still allowed the same-SNCL DET trace to attach row 237 without a warning.

  **Verification.** Association validates complete SNCL, timezone-aware start, positive integer count, and finite positive rate for every waveform row before matching. Errors identify the source, record index, and physical line and leave the batch unchanged. Regressions cover the edited P0006 row in both modes and malformed keys in rows from an unrelated station. Full schema validation stays in `read`. [Association rules](../reference/association-details.md#matching-original-traces) · [Malformed-key regressions](../tests/test_associate.py#L245)

- [x] **Fixed in 0.31.6 — A finite pressure value could produce an infinite SAC depth.** The parser accepted a malformed but finite `1e41` mbar waveform pressure. Association projected `1e39` m and ObsPy wrote `stdp=inf` with a warning.

  **Verification.** The SAC depth projection requires pressure from 0 to 1,125,000 mbar (1,125 bar), inclusive, yielding defined `stdp` values from 0 to 11,250 m positive downward. Both endpoints survive an ObsPy SAC round trip. A value just above the ceiling and the original overflow case raise before attachment. Association without SAC projection preserves the original pressure. The undefined-depth convention for REQ rows continues to apply. [SAC projection](../src/mermaid/geocsv/_associate.py#L70) · [SAC pressure regressions](../tests/test_associate_sac.py#L122)

- [x] **Fixed in 0.31.7 — Unbounded JSON reads, HTTPS downgrades, and movable CI action tags.** Fetch read the entire pointer or manifest response into memory and could follow redirects from HTTPS to HTTP. The CI workflow could also run different checkout or setup code as its major-version action tags moved.

  **Verification.** Fetch bounds the JSON bodies to 64 KiB for the latest pointer and 1 MiB for the manifest, even without a `Content-Length` header. All three HTTPS request paths reject non-HTTPS redirects before following them. Tests cover both size boundaries and allowed and rejected redirects. The CI workflow pins checkout v7.0.1 and setup-python v7.1.0 to their upstream release commits. The existing socket timeout remains the limit for a blocking operation. Overall deadlines belong to the calling workflow. [Fetch reference](../docs/fetch.md) · [CI workflow](../.github/workflows/tests.yml#L19) · [Checkout release commit](https://github.com/actions/checkout/commit/3d3c42e5aac5ba805825da76410c181273ba90b1) · [Setup Python release commit](https://github.com/actions/setup-python/commit/6d4fd22b20465ccc0f7354476588e8df7c9ca0e0)

## Verification

**344 tests passed** against the checkout and **344 passed** against a wheel built from the reviewed revision `01b65678c8cf463d0509870fb37eef1f01924981`, using Python 3.14.3 and ObsPy 1.5.1. The read-only ObsPy source reference was `50033e1daf95233cd4f30e95a49c37fd50be2ccd`. Existing tests cover unsorted rows, duplicate and ambiguous matches, inclusive start tolerance, missing coordinates, batch validation before mutation, and the saved EarthScope response.

Following the byte verification fix in 0.31.1, **346 tests passed** against the updated checkout and **346 passed** against a locally built wheel. Following the source index guard in 0.31.2, **352 tests passed** against the checkout.

Following the atomic manifest fix in 0.31.3, **357 tests passed** against the checkout. Following the timestamp arithmetic fix in 0.31.4, **362 tests passed**.

Following the matching-key preflight in 0.31.5, **371 tests passed** against the checkout. Following the SAC depth bound in 0.31.6, **375 tests passed**. A read-only scan of the December 23 testing snapshot found a maximum measured waveform pressure of **227,100 mbar** across 43,346 waveform rows.

Following the fetch hardening in 0.31.7, **383 tests passed** against the checkout. A local YAML comparison verified that the CI changes were limited to the two action pins.

Association uses the producer’s corrected first-sample epoch and does no interpolation, extrapolation, or waveform retiming. The coordinate mapping uses receiver latitude and longitude in degrees, with approximate station depth in metres positive downward from waveform pressure. The frozen December 23 testing report records **43,363 passing original MiniSEED/SAC pairs** across 103 instruments. The report is bound to an earlier consumer commit and the testing snapshot. The audit checked its manifest binding. A full-corpus rerun on the reviewed wheel remains pending. [Publisher evidence](https://github.com/Bathymetrix/mermaid-publisher/blob/main/docs/geocsv/evidence.md#december-23-csv-testing-publication)

## Release verdict

**Not ready for joint production and paper release.** Full-corpus and paper-workflow validation on the exact release wheel remains pending. Production data scope and licensing remain open owner decisions. [Hosting status](https://github.com/Bathymetrix/bathymetrix-site/blob/master/docs/geocsv-hosting.md#current-service)

### Release checklist

- [x] **Verify strict matching on the P0006 examples.** Default association rejected the combined window and selected row 237 when the trimmed trace matched that row’s SNCL, start, count, and rate.
- [x] **Make interrupted and concurrent fetches safe to retry.** Publish complete manifests atomically and verify files created by concurrent clients.
- [ ] **Run the exact release wheel against the frozen corpus and the paper’s analysis workflow.** Record first- and last-sample SAC read-back error under the actual reader settings, and preserve anchor and coverage evidence for any combined waveform used in a result. Describe `single_segment` in the paper as a unique metadata match.
