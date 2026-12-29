# fetch

`geocsv.fetch(instrument_ids=None, *, base_url, output_dir=".", release_id=None, timeout=30)`
returns a list of immutable `GeoCSVFetchResult` values, one per selected file.

## Select a snapshot

- `base_url` is the HTTP(S) collection root, without a query or fragment. HTTPS
  requests only follow HTTPS redirects. The public MERMAID collection currently
  serves testing data.
  [Testing collection](https://bathymetrix.com/geocsv/testing/) ·
  [Hosting runbook](https://github.com/Bathymetrix/bathymetrix-site/blob/master/docs/geocsv-hosting.md)
- `release_id=None` resolves `latest.json` once and pins the call to that manifest.
  Pass an explicit release ID to bypass latest. Use the literal ID, including
  timestamp colons and fractional digits. Only the URL and local directory
  components replace timestamp colons with hyphens. An unavailable pinned
  release raises. The JSON response limits are 64 KiB for `latest.json` and
  1 MiB for the release manifest. Larger documents raise `GeoCSVFetchError`.
- `instrument_ids=None` selects all files in manifest order. A string selects
  one instrument and a sequence preserves caller order. IDs are case-sensitive.
  Empty selections, duplicates, and unknown IDs raise before payload downloads.
  Every manifest entry must use the exact filename `{instrument_id}.csv`.
  A different filename raises `GeoCSVFetchError` before payload downloads or
  creation of the release directory.

## Storage and verification

With `output_dir="."` or another directory, results have an absolute `path`
and `content=None`. The exact manifest and selected files are saved in a
release subdirectory. Each file appears at its final path after writing
completes. Matching files and manifests are verified and reused, including
those saved by a concurrent fetch. Conflicting bytes raise `FileExistsError`.

Disk output requires a destination filesystem that supports hard links.
Fetch uses them to publish completed manifests and payloads at their final
paths. If the destination filesystem lacks hard-link support, use
`output_dir=None` to receive verified `content` bytes with `path=None`.

Fetch checks each selected file's byte count and SHA-256 against the manifest.
These checks establish integrity relative to the supplied manifest. Pass the
results directly to [read](read.md) to validate GeoCSV syntax and preserve
download provenance. The reader checks that the parsed station matches the
manifest instrument ID exactly.

## Provenance

Each result's `provenance` contains the instrument and literal release IDs,
requested file and manifest URLs, byte count, SHA-256, `testing_only` flag, and
exact manifest bytes. The manifest describes the entire release, including
files outside the selection.

Network, manifest, unknown-instrument, and integrity failures raise
`GeoCSVFetchError`. `timeout` is a positive finite socket timeout in seconds.
A batch failure returns no result list. Earlier verified disk downloads and
their manifest remain available for reuse.

[Fetch tutorial](../tutorials/01_fetch.md) ·
[Publication and download contract](https://github.com/Bathymetrix/mermaid-publisher/blob/main/docs/geocsv/contract.md)
