"""Retrieve immutable GeoCSV releases using their published manifests."""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from http.client import HTTPException
from os import PathLike
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, OpenerDirector, Request, build_opener


_LATEST_MAX_BYTES = 64 * 1024
_MANIFEST_MAX_BYTES = 1024 * 1024


class GeoCSVFetchError(RuntimeError):
    """Error raised for download, manifest, or file-integrity failures."""


class _HTTPSRedirectHandler(HTTPRedirectHandler):
    """Keep HTTPS requests on HTTPS across redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        scheme = urlsplit(newurl).scheme
        if req.type == "https" and scheme != "https":
            fp.close()
            raise GeoCSVFetchError(f"{req.full_url}: refusing redirect from HTTPS to {scheme}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@dataclass(frozen=True)
class GeoCSVDownload:
    """Immutable provenance for one verified GeoCSV download.

    Attributes
    ----------
    instrument_id : str
        Exact instrument identifier from the release manifest.
    release_id : str
        Selected release identifier, retaining its original spelling.
    url : str
        Requested GeoCSV file URL; redirects do not replace it.
    manifest_url : str
        Requested release manifest URL; redirects do not replace it.
    size_bytes : int
        Verified GeoCSV payload size in bytes.
    sha256 : str
        Verified SHA-256 checksum as 64 lowercase hexadecimal digits.
    testing_only : bool
        Whether the manifest labels the release as testing only.
    manifest : bytes
        Exact UTF-8 JSON manifest response, including the complete release
        inventory and source provenance.

    Notes
    -----
    The GeoCSV payload is not retained in this object. Checksums establish
    integrity against the supplied manifest, not authenticity. Verification
    is performed by ``fetch``, not by constructing this provenance value.
    """

    instrument_id: str
    release_id: str
    url: str
    manifest_url: str
    size_bytes: int
    sha256: str
    testing_only: bool
    manifest: bytes

    def __deepcopy__(self, memo: dict) -> GeoCSVDownload:
        """Return this immutable provenance value when deep-copied."""
        return self


@dataclass(frozen=True)
class GeoCSVFetchResult:
    """Immutable download result with one disk or memory location.

    Attributes
    ----------
    provenance : GeoCSVDownload
        Selected release, requested URLs, integrity checks, and manifest bytes.
    path : pathlib.Path or None
        Saved GeoCSV file, or None for memory results. Paths returned by
        ``fetch`` are absolute.
    content : bytes or None
        GeoCSV bytes retained in memory, or None for disk results.

    Raises
    ------
    ValueError
        Both ``path`` and ``content`` are set, or both are None.

    See Also
    --------
    read : Parse a result or result list while retaining retrieval provenance.
    fetch : Retrieve verified files and construct these results.

    Notes
    -----
    Construction checks the storage choice, not payload integrity. Use ``fetch``
    to retrieve and verify data.
    """

    provenance: GeoCSVDownload
    path: Path | None = None
    content: bytes | None = None

    def __post_init__(self) -> None:
        """Require exactly one of a saved path and in-memory content."""
        if (self.path is None) == (self.content is None):
            raise ValueError("a fetch result requires exactly one of path and content")


def fetch(
    instrument_ids: str | Sequence[str] | None = None,
    *,
    base_url: str,
    output_dir: str | PathLike[str] | None = ".",
    release_id: str | None = None,
    timeout: float = 30,
) -> list[GeoCSVFetchResult]:
    """Fetch one, selected, or all GeoCSV files from a manifest-based release.

    Parameters
    ----------
    instrument_ids : str or sequence of str, optional
        Exact, case-sensitive manifest identifiers. Default None selects every
        file in manifest order; a selection retains its requested order.
        Empty selections and repeated identifiers are invalid. Missing
        identifiers raise before file download or output directory creation.
        Every manifest entry must use the exact filename ``{instrument_id}.csv``.
    base_url : str
        HTTP(S) collection root containing ``latest.json`` and ``releases/``,
        without a query or fragment. Use HTTPS for public hosting. HTTPS
        requests only follow HTTPS redirects.
    output_dir : path-like or None, optional
        Default "." saves files and ``manifest.json`` beneath
        ``<output_dir>/<release ID with timestamp colons replaced by hyphens>/``. Missing directories are
        created. None retains verified bytes in memory without writing files.
        Saved files and manifests appear at their final paths after writing
        completes. Matching outputs are verified and reused, including those
        saved by a concurrent fetch. Conflicting bytes raise ``FileExistsError``.
    release_id : str, optional
        Literal release ID: a UTC timestamp or plain ASCII token. Default None
        resolves latest once per call. An explicit ID bypasses latest and never
        falls back to another release. Do not URL-encode the argument.
    timeout : float, optional
        Positive finite socket timeout in seconds, default 30; not a total
        batch deadline. Downloads are sequential.

    Returns
    -------
    results : list of GeoCSVFetchResult
        One result per selected file, in selection or manifest order. Every
        payload is checked against the manifest's byte count and SHA-256.
        Each result contains provenance and either a disk path or memory bytes.

    Raises
    ------
    GeoCSVFetchError
        Network failure, malformed/inconsistent manifest, missing instrument,
        or file integrity failure. Errors identify the affected URL or float.
        On batch failure no partial list is returned; earlier verified files
        saved to disk remain available, together with the manifest.
    ValueError, TypeError
        Invalid arguments.
    FileExistsError
        An existing output file or manifest differs from the selected release.
    OSError
        Another local filesystem operation fails.

    See Also
    --------
    read : Parse results into typed tables while retaining download provenance.

    Notes
    -----
    The JSON response limits are 64 KiB for ``latest.json`` and 1 MiB for
    the release manifest.
    A failed batch returns no partial list. Previously verified disk files and
    their manifest remain available. Memory results retain all selected bytes.
    Storage, provenance, and protocol details are documented in the reference:
    https://github.com/Bathymetrix/mermaid-geocsv/blob/main/docs/fetch.md
    """
    base_url, requested = _validate_fetch_arguments(base_url, timeout, instrument_ids)
    opener = build_opener(_HTTPSRedirectHandler())
    release, pointer = _resolve_release(opener, base_url, release_id, timeout)
    release_component = release.replace(":", "-")
    manifest_url = urljoin(base_url, f"releases/{release_component}/manifest.json")
    manifest, manifest_bytes = _get_json(opener, manifest_url, timeout, max_bytes=_MANIFEST_MAX_BYTES)
    entries = _check_manifest(manifest, release, manifest_url)
    if pointer is not None:
        pointer_url = urljoin(base_url, "latest.json")
        pointer_flag = pointer.get("testing_only")
        if type(pointer_flag) is not bool or pointer_flag != manifest["testing_only"]:
            raise GeoCSVFetchError(
                f"{pointer_url}: latest and manifest testing_only flags must agree as booleans. "
                f"Latest has {pointer_flag!r}, {manifest_url} has {manifest['testing_only']!r}")
    entries = _select_instruments(entries, requested, release)
    directory = _prepare_output_directory(output_dir, release_component, manifest_bytes)

    results = []
    for entry in entries:
        url = urljoin(manifest_url, entry["filename"])
        provenance = GeoCSVDownload(
            instrument_id=entry["instrument_id"], release_id=release,
            url=url, manifest_url=manifest_url,
            size_bytes=entry["size_bytes"], sha256=entry["sha256"],
            testing_only=manifest["testing_only"], manifest=manifest_bytes,
        )
        results.append(_fetch_file(opener, entry["filename"], provenance, directory, timeout))
    return results


def _validate_fetch_arguments(base_url, timeout, instrument_ids):
    base = urlsplit(base_url)
    if base.scheme not in {"http", "https"} or not base.netloc or base.query or base.fragment:
        raise ValueError("base_url must be an HTTP(S) collection URL without query or fragment")
    base_url = base_url.rstrip("/") + "/"
    if isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be positive and finite")
    if instrument_ids is None:
        requested = None
    else:
        if isinstance(instrument_ids, str):
            requested = [instrument_ids]
        elif isinstance(instrument_ids, Sequence):
            requested = list(instrument_ids)
        else:
            raise TypeError("instrument_ids must be a string, sequence of strings, or None")
        if not requested or any(not isinstance(item, str) or not item for item in requested):
            raise ValueError("instrument_ids must contain nonempty strings")
        if len(set(requested)) != len(requested):
            raise ValueError("instrument_ids must not contain duplicates")
    return base_url, requested


def _resolve_release(opener, base_url, release, timeout):
    """Select one release and retain its latest pointer when applicable."""
    pointer = None
    if release is None:
        pointer_url = urljoin(base_url, "latest.json")
        pointer, _ = _get_json(opener, pointer_url, timeout, max_bytes=_LATEST_MAX_BYTES)
        release = pointer.get("release_id")
        if not _is_release_id(release):
            raise GeoCSVFetchError(f"{pointer_url}: latest release_id must be a plain token "
                                   f"or UTC timestamp, got {release!r}")
        expected_path = f"releases/{release.replace(':', '-')}/manifest.json"
        manifest_path = pointer.get("manifest")
        if manifest_path != expected_path:
            raise GeoCSVFetchError(f"{pointer_url}: latest manifest path {manifest_path!r} "
                                   f"must be {expected_path!r} for release_id {release!r}")
    else:
        if not _is_release_id(release):
            raise ValueError("release_id must be a plain token or UTC timestamp")
    return release, pointer


def _select_instruments(entries, requested, release):
    if requested is None:
        return entries
    by_instrument = {entry["instrument_id"]: entry for entry in entries}
    missing = [item for item in requested if item not in by_instrument]
    if missing:
        raise GeoCSVFetchError(f"release {release}: instruments not found: {missing}")
    return [by_instrument[item] for item in requested]


def _prepare_output_directory(output_dir, release_component, manifest_bytes):
    """Publish the exact manifest before storing any payloads."""
    directory = None
    if output_dir is not None:
        directory = Path(output_dir).resolve() / release_component
        directory.mkdir(parents=True, exist_ok=True)
        manifest_path = directory / "manifest.json"
        created = _write_new_file(manifest_path, lambda stream: stream.write(manifest_bytes))
        if not created and manifest_path.read_bytes() != manifest_bytes:
            raise FileExistsError(f"different manifest already exists: {manifest_path}")
    return directory


def _fetch_file(opener, filename, provenance, directory, timeout):
    """Verify one payload and return its saved path or in-memory bytes."""
    try:
        if directory is None:
            with io.BytesIO() as stream:
                _download(opener, provenance.url, stream, provenance, timeout)
                content = stream.getvalue()
            return GeoCSVFetchResult(provenance, content=content)
        path = directory / filename
        created = _write_new_file(
            path, lambda stream: _download(opener, provenance.url, stream, provenance, timeout))
        if not created:
            try:
                _verify_file(path, provenance)
            except GeoCSVFetchError as exc:
                raise FileExistsError(f"different file already exists: {path}") from exc
        return GeoCSVFetchResult(provenance, path=path)
    except GeoCSVFetchError as exc:
        raise GeoCSVFetchError(f"{provenance.instrument_id}: {exc}") from exc


def _write_new_file(path: Path, write) -> bool:
    """Write a complete file and return True if this call published it."""
    if path.exists():
        return False
    temporary = NamedTemporaryFile(dir=path.parent, prefix=".geocsv-", delete=False)
    try:
        with temporary as stream:
            write(stream)
        # The temporary file is on the same filesystem and linking is exclusive.
        try:
            os.link(temporary.name, path)
        except FileExistsError:
            return False
    finally:
        Path(temporary.name).unlink()
    return True


def _is_component(value) -> bool:
    return (isinstance(value, str) and value not in {".", ".."}
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value) is not None)


def _is_release_id(value) -> bool:
    if _is_component(value):
        return True
    if (not isinstance(value, str)
            or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                            r"(?:\.[0-9]+)?Z", value) is None):
        return False
    try:
        # Validate the calendar/time without reformatting or rounding the ID.
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def _check_component(value, label: str) -> None:
    if not _is_component(value):
        raise GeoCSVFetchError(f"{label} must be a nonempty, plain URL path component")


def _get_json(opener: OpenerDirector, url: str, timeout: float, *, max_bytes: int) -> tuple[dict, bytes]:
    try:
        with opener.open(Request(url, headers={"Accept-Encoding": "identity"}), timeout=timeout) as response:
            content = response.read(max_bytes + 1)
    except (OSError, HTTPException) as exc:
        raise GeoCSVFetchError(f"{url}: {exc}") from exc
    if len(content) > max_bytes:
        raise GeoCSVFetchError(f"{url}: JSON response exceeds {max_bytes:,} bytes")
    try:
        value = json.loads(content.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise GeoCSVFetchError(f"{url}: invalid UTF-8 JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise GeoCSVFetchError(f"{url}: expected a JSON object")
    return value, content


def _check_manifest(manifest: dict, release: str, url: str) -> list[dict]:
    if manifest.get("release_id") != release:
        raise GeoCSVFetchError(f"{url}: manifest release_id does not match {release}")
    if type(manifest.get("testing_only")) is not bool:
        raise GeoCSVFetchError(f"{url}: manifest requires a boolean testing_only")
    entries = manifest.get("files")
    if not isinstance(entries, list):
        raise GeoCSVFetchError(f"{url}: manifest requires a files array")
    instruments = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise GeoCSVFetchError(f"{url}: every file entry must be an object")
        instrument = entry.get("instrument_id")
        if not isinstance(instrument, str) or not instrument:
            raise GeoCSVFetchError(f"{url}: file requires a nonempty instrument_id")
        filename = entry.get("filename")
        _check_component(filename, f"{url}: filename")
        expected_filename = f"{instrument}.csv"
        if filename != expected_filename:
            raise GeoCSVFetchError(
                f"{url}: filename {filename!r} must be {expected_filename!r} "
                f"for instrument_id {instrument!r}")
        if instrument in instruments:
            raise GeoCSVFetchError(f"{url}: duplicate instrument_id {instrument!r}")
        instruments.add(instrument)
        if type(entry.get("size_bytes")) is not int or entry["size_bytes"] < 0:
            raise GeoCSVFetchError(f"{url}: {instrument}: size_bytes must be a nonnegative integer")
        checksum = entry.get("sha256")
        if not isinstance(checksum, str) or re.fullmatch(r"[0-9a-f]{64}", checksum) is None:
            raise GeoCSVFetchError(f"{url}: {instrument}: sha256 must be 64 lowercase hex digits")
        if not isinstance(entry.get("provenance"), dict):
            raise GeoCSVFetchError(f"{url}: {instrument}: file requires a provenance object")
    return entries


def _check_integrity(size: int, checksum: str, provenance: GeoCSVDownload) -> None:
    if size != provenance.size_bytes:
        raise GeoCSVFetchError(
            f"{provenance.url}: byte count {size} does not match {provenance.size_bytes}")
    if checksum != provenance.sha256:
        raise GeoCSVFetchError(f"{provenance.url}: SHA-256 does not match manifest")


def _verify_file(path: Path, provenance: GeoCSVDownload) -> None:
    with path.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        size = os.fstat(stream.fileno()).st_size
    _check_integrity(size, checksum, provenance)


def _download(opener: OpenerDirector, url: str, stream, provenance: GeoCSVDownload,
              timeout: float) -> None:
    checksum = hashlib.sha256()
    size = 0
    try:
        response = opener.open(Request(url, headers={"Accept-Encoding": "identity"}), timeout=timeout)
    except (OSError, HTTPException) as exc:
        raise GeoCSVFetchError(f"{url}: {exc}") from exc
    with response:
        while True:
            try:
                chunk = response.read(1024 * 1024)
            except (OSError, HTTPException) as exc:
                raise GeoCSVFetchError(f"{url}: {exc}") from exc
            if not chunk:
                break
            size += len(chunk)
            if size > provenance.size_bytes:
                raise GeoCSVFetchError(f"{url}: byte count exceeds {provenance.size_bytes}")
            checksum.update(chunk)
            stream.write(chunk)
    _check_integrity(size, checksum.hexdigest(), provenance)
