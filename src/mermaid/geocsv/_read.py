"""Parse self-describing GeoCSV datasets into typed pandas tables."""

from __future__ import annotations

import csv
import hashlib
import io
from datetime import datetime, timezone, tzinfo
import math
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import chain
from os import PathLike
from pathlib import Path
from types import MappingProxyType
from typing import TextIO

import pandas as pd

from ._fetch import GeoCSVDownload, GeoCSVFetchError, GeoCSVFetchResult, _check_integrity


@dataclass(frozen=True)
class GeoCSVComment:
    """Immutable comment preserved from a GeoCSV source line.

    Attributes
    ----------
    raw : str
        Original text without the line ending, retaining quotes and whitespace.
    line_number : int
        One-based physical line number in the source file.
    key : str or None
        Case-sensitive keyword with syntactic padding removed, or None if no colon is present.
    value : str or None
        Header value with surrounding padding removed, or None if no colon is present.
    """

    raw: str
    line_number: int
    key: str | None
    value: str | None


@dataclass(frozen=True)
class GeoCSVMetadata:
    """Immutable dataset metadata stored at ``table.attrs["geocsv"]``.

    Attributes
    ----------
    source_path : pathlib.Path or None
        Resolved absolute path opened by the reader, or None for memory input.
    comments : tuple of GeoCSVComment
        Source comments in order, including repeated and unknown keywords.
    field_types : mapping of str to str
        Required schema types by exact column name.
    field_units : mapping of str to str
        Required schema units by exact column name.
    field_long_names : mapping of str to str
        Declared long names by column name; empty values mean no description.
    field_standard_names : mapping of str to str
        Declared standard names by column name; empty values mean no description.
    schema_version : str
        Required MERMAID payload schema revision.
    created : str
        Literal six-digit UTC file-creation identity.
    delimiter : str
        Decoded, single-character CSV delimiter.
    datetime_resolution_ns : mapping of str to mapping of int to int
        Datetime column names mapped to source indices and timestamp
        spelling resolutions in nanoseconds. Missing timestamps have no entry.
    download : GeoCSVDownload or None
        Retrieval provenance from a fetch result, or None for bare paths/bytes.
    line_numbers : mapping of int to int
        Source indices mapped to one-based physical starting lines,
        including records spanning multiple lines.

    Notes
    -----
    All mappings are read-only, including nested timestamp-resolution mappings.
    Resolution describes source notation, not clock accuracy. Metadata is
    guaranteed on freshly parsed tables; pandas transformations may discard it.
    See the reader specification for metadata and format details:
    https://github.com/Bathymetrix/mermaid-geocsv/blob/main/docs/read.md
    """

    source_path: Path | None
    comments: tuple[GeoCSVComment, ...]
    field_types: Mapping[str, str]
    field_units: Mapping[str, str]
    field_long_names: Mapping[str, str]
    field_standard_names: Mapping[str, str]
    schema_version: str
    created: str
    delimiter: str
    datetime_resolution_ns: Mapping[str, Mapping[int, int]] = field(default_factory=dict)
    download: GeoCSVDownload | None = None
    line_numbers: Mapping[int, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Freeze comments and metadata mappings, including nested resolutions."""
        object.__setattr__(self, "comments", tuple(self.comments))
        for name in (
            "field_types",
            "field_units",
            "field_long_names",
            "field_standard_names",
            "line_numbers",
        ):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))
        object.__setattr__(self, "datetime_resolution_ns", MappingProxyType({
            name: MappingProxyType(dict(resolutions))
            for name, resolutions in self.datetime_resolution_ns.items()
        }))

    def __deepcopy__(self, memo: dict) -> GeoCSVMetadata:
        """Return this immutable value when table metadata is deep-copied."""
        # pandas copies attrs during normal selection. This value is immutable,
        # so sharing it is safe and avoids copying read-only mapping proxies.
        return self


class GeoCSVError(ValueError):
    """Error raised for invalid or unsupported GeoCSV content."""


_SCHEMA_VERSION = "1.0.0-rc3"
_COLUMNS = (
    "type", "measured_time", "derived_time", "network", "station", "location",
    "channel", "data_quality", "measured_latitude", "measured_longitude",
    "measured_hdop", "measured_vdop", "estimated_latitude", "estimated_longitude", "measured_pressure",
    "estimated_pressure", "sample_rate", "sample_count", "clock_offset",
    "time_correction_applied", "source_filename",
)
_TYPES = (
    "string", "datetime", "datetime", "string", "string", "string", "string",
    "string", "float", "float", "float", "float", "float", "float", "float",
    "float", "float", "integer", "float", "float", "string",
)
_UNITS = (
    "unitless", "iso8601", "iso8601", "unitless", "unitless", "unitless",
    "unitless", "unitless", "degrees_north", "degrees_east", "unitless", "unitless",
    "degrees_north", "degrees_east", "mbar", "mbar", "hertz", "unitless",
    "seconds", "seconds", "unitless",
)
_CROSSING_FIELDS = {"derived_time", "estimated_latitude", "estimated_longitude", "estimated_pressure"}
_REQUIRED = {
    "gps": {"measured_time", "measured_latitude", "measured_longitude", "source_filename"},
    "pressure": {"measured_time", "measured_pressure", "source_filename"},
    "downcrossing": _CROSSING_FIELDS,
    "upcrossing": _CROSSING_FIELDS,
    "waveform": {
        "derived_time", "location", "channel", "data_quality", "estimated_latitude",
        "estimated_longitude", "sample_rate", "sample_count", "time_correction_applied",
        "source_filename",
    },
}
_OPTIONAL = {
    "gps": {"clock_offset", "measured_hdop", "measured_vdop"},
    "pressure": {"estimated_latitude", "estimated_longitude"},
    "downcrossing": set(),
    "upcrossing": set(),
    "waveform": {"measured_pressure"},
}
_REQUIRED_HEADERS = {"dataset", "schema", "created", "delimiter", "lineterminator", "field_type", "field_unit"}
_FIELD_HEADERS = {"field_type", "field_unit", "field_long_name", "field_standard_name"}
_INTEGER = re.compile(r"[+-]?[0-9]+\Z")
_FLOAT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
_UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z\Z")
def read(
    source: str | PathLike[str] | bytes | GeoCSVFetchResult | list[GeoCSVFetchResult]
    | tuple[GeoCSVFetchResult, ...],
    *, datetime_timezone: str | tzinfo | None = None,
) -> list[pd.DataFrame]:
    """Read MERMAID GeoCSV 1.0.0-rc3 into typed tables.

    Parameters
    ----------
    source : str, path-like, bytes, GeoCSVFetchResult, list, or tuple
        Local path, UTF-8 bytes, or results returned by ``fetch``. Fetch results
        retain retrieval provenance. The bytes parsed for each fetch result
        are checked against its recorded size and checksum before parsing,
        and any parsed station must exactly match the manifest instrument ID.
        Bare paths and bytes do not infer retrieval provenance from adjacent
        files. Lists and tuples may contain only fetch results.
    datetime_timezone : str or datetime.tzinfo, optional
        Target display timezone accepted by pandas. Default None retains UTC.
        Input timestamps always require the schema's six-digit UTC spelling.

    Returns
    -------
    tables : list of pandas.DataFrame
        One typed table per file, in input order. Each table has a zero-based
        ``source_index`` counting data records. Original column names and
        duplicate timestamps are retained. Immutable ``GeoCSVMetadata`` is stored at
        ``table.attrs["geocsv"]`` on each freshly parsed table.

    Raises
    ------
    GeoCSVError
        Content is malformed or unsupported, including invalid UTC timestamps.
    GeoCSVFetchError
        A fetch result does not match its recorded size, checksum, or instrument ID.
    TypeError
        The source type is unsupported, or a batch contains non-fetch results.
    OSError
        A local input file cannot be opened or read.

    See Also
    --------
    fetch : Retrieve verified GeoCSV files to disk or memory.
    associate : Attach parsed station metadata to ObsPy waveforms.

    Notes
    -----
    All datasets are loaded into memory. Supported syntax, missing values,
    datetime handling, and metadata guarantees are defined in the specification:
    https://github.com/Bathymetrix/mermaid-geocsv/blob/main/docs/read.md
    """
    if isinstance(source, (list, tuple)):
        for index, item in enumerate(source):
            if not isinstance(item, GeoCSVFetchResult):
                raise TypeError(f"source[{index}] must be a GeoCSVFetchResult, got "
                                f"{type(item).__name__}. Pass local paths or bytes individually.")
        return [_read_source(item, datetime_timezone) for item in source]
    return [_read_source(source, datetime_timezone)]


def _open_source(source):
    """Open a local text stream or verify and open the exact fetched bytes."""
    download = None
    source_path = None
    if isinstance(source, GeoCSVFetchResult):
        download = source.provenance
        if source.path is not None:
            source_path = Path(source.path).resolve()
            source = source_path.read_bytes()
        else:
            source = source.content
        if not isinstance(source, bytes):
            raise TypeError("fetch result content must be bytes")
        source = bytes(source)
        _check_integrity(len(source), hashlib.sha256(source).hexdigest(), download)
    if isinstance(source, bytes):
        stream = io.TextIOWrapper(io.BytesIO(source), encoding="utf-8", newline="")
    else:
        source_path = Path(source).resolve()
        stream = source_path.open(encoding="utf-8", newline="")
    return stream, source_path, download


def _read_source(source, datetime_timezone):
    stream, source_path, download = _open_source(source)
    label = source_path or (download.url if download is not None else "<memory>")
    with stream:
        try:
            return _read_dataset(_source_lines(stream), source_path, datetime_timezone, download)
        except GeoCSVError as exc:
            raise GeoCSVError(f"{label}: {exc}") from exc
        except UnicodeDecodeError as exc:
            raise GeoCSVError(f"{label}: invalid UTF-8 input: {exc}") from exc


def _source_lines(stream: TextIO) -> Iterator[tuple[int, str]]:
    for line_number, line in enumerate(stream, start=1):
        if line.count("\r") != int(line.endswith("\r\n")):
            raise GeoCSVError(f"line {line_number}: lone CR line ending is not supported")
        if not line.endswith("\n"):
            raise GeoCSVError(f"line {line_number}: line must end with LF or CRLF")
        yield line_number, line


def _comment(line: str, line_number: int) -> GeoCSVComment:
    raw = line.rstrip("\r\n")
    key, separator, value = raw[1:].partition(":")
    return GeoCSVComment(raw, line_number, key.strip() if separator else None,
                         value.strip() if separator else None)


def _csv_record(
    line: str, remaining: Iterator[tuple[int, str]], delimiter: str, line_number: int
) -> list[str]:
    # csv consumes continuation lines only when a quoted cell spans newlines.
    # Validate their quoting without classifying them as GeoCSV comments.
    state = "start"

    def checked_lines() -> Iterator[str]:
        nonlocal state
        for physical_line, text in chain([(line_number, line)], remaining):
            for character in text.rstrip("\r\n"):
                if state == "quoted":
                    if character == '"':
                        state = "after_quote"
                elif character == delimiter:
                    state = "start"
                elif character == '"':
                    if state == "start":
                        state = "quoted"
                    elif state == "after_quote":
                        state = "quoted"
                    else:
                        raise GeoCSVError(
                            f"line {physical_line}: quote in an unquoted CSV field"
                        )
                elif state == "after_quote":
                    raise GeoCSVError(
                        f"line {physical_line}: content after a closing CSV quote"
                    )
                elif state == "start":
                    state = "unquoted"
            yield text

    reader = csv.reader(checked_lines(), delimiter=delimiter, strict=True)
    try:
        return next(reader)
    except csv.Error as exc:
        raise GeoCSVError(f"line {line_number}: invalid CSV: {exc}") from exc


def _timestamp(value: str) -> pd.Timestamp:
    if not _UTC.fullmatch(value):
        raise ValueError("requires YYYY-MM-DDTHH:MM:SS.ffffffZ")
    parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ")
    return pd.Timestamp(parsed.replace(tzinfo=timezone.utc))


def _convert_value(value: str, field_type: str, field_name: str) -> object:
    if value == "":
        return pd.NaT if field_type == "datetime" else pd.NA
    if not value.strip() and not (field_name == "location" and value == "  "):
        raise ValueError("whitespace-only values are invalid")
    if field_type == "string":
        return value
    if field_type == "datetime":
        return _timestamp(value)
    if field_type == "float":
        if not _FLOAT.fullmatch(value):
            raise ValueError("expected a finite decimal number")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("value overflows finite Float64")
        if number == 0 and Decimal(value) != 0:
            raise ValueError("nonzero value underflows to zero in Float64")
        return number
    if not _INTEGER.fullmatch(value):
        raise ValueError("expected a base-ten integer")
    number = int(value)
    if not -(2**63) <= number < 2**63:
        raise ValueError("outside the nullable Int64 range")
    return number


def _validate_record(record, line_number):
    """Validate the producer's measured and derived field groups."""
    common = {"type", "network", "station"}

    def require(fields):
        for name in sorted(fields):
            if pd.isna(record[name]):
                raise GeoCSVError(f"line {line_number}: missing required {name}")

    require(common)
    kind = record["type"]
    if kind not in _REQUIRED:
        raise GeoCSVError(f"line {line_number}: unsupported row type {kind!r}")
    required = _REQUIRED[kind]
    require(required)
    applicable = common.union(required, _OPTIONAL[kind])
    for name in record:
        if name not in applicable and not pd.isna(record[name]):
            raise GeoCSVError(f"line {line_number}: {name} is inapplicable to {kind}")
    if kind in {"gps", "pressure", "waveform"}:
        filename = record["source_filename"]
        extensions = {"gps": (".MER", ".LOG"), "pressure": (".LOG",),
                      "waveform": (".MER",)}[kind]
        if (not filename.endswith(extensions) or "/" in filename or "\\" in filename
                or not filename.rsplit(".", 1)[0]):
            raise GeoCSVError(f"line {line_number}: invalid source_filename for {kind}")
        if kind == "gps":
            mer_fix = filename.endswith(".MER")
            fields = ("measured_hdop", "measured_vdop") if mer_fix else ("clock_offset",)
            for name in fields:
                if not pd.isna(record[name]):
                    raise GeoCSVError(f"line {line_number}: {name} is inapplicable to {filename}")
    if kind == "pressure" and pd.isna(record["estimated_latitude"]) != pd.isna(record["estimated_longitude"]):
        raise GeoCSVError(f"line {line_number}: pressure estimated coordinates must occur together")
    if kind == "waveform":
        if record["data_quality"] not in {"Q", "D"}:
            raise GeoCSVError(f"line {line_number}: waveform data_quality must be Q or D")
        if record["data_quality"] == "Q":
            require({"measured_pressure"})
        if record["sample_rate"] <= 0 or record["sample_count"] <= 0:
            raise GeoCSVError(f"line {line_number}: waveform sample_rate and sample_count must be positive")
        if not pd.isna(record["measured_pressure"]) and record["measured_pressure"] < 0:
            raise GeoCSVError(f"line {line_number}: waveform measured_pressure must be nonnegative")
    elif kind in {"downcrossing", "upcrossing"} and record["estimated_pressure"] < 0:
        raise GeoCSVError(f"line {line_number}: estimated_pressure must be nonnegative")
    for prefix in ("measured", "estimated"):
        for coordinate, limit in (("latitude", 90), ("longitude", 180)):
            name = f"{prefix}_{coordinate}"
            value = record[name]
            if not pd.isna(value) and not -limit <= value <= limit:
                raise GeoCSVError(f"line {line_number}: {name} outside [{-limit}, {limit}]")


def _read_dataset(lines, source_path, datetime_timezone, download):
    comments, declarations = _read_header(lines)
    columns, data_lines = _read_records(lines)
    if download is not None and data_lines:
        station = columns["station"][0]
        if station != download.instrument_id:
            raise GeoCSVFetchError(
                f"{download.url}: line {data_lines[0]}: station {station!r} "
                f"does not match manifest instrument_id {download.instrument_id!r}")
    return _build_table(columns, data_lines, comments, declarations,
                        source_path, datetime_timezone, download)


def _read_header(lines):
    """Collect and validate declarations and consume the column header."""
    first = next(lines, None)
    if first is None or not first[1].startswith("#"):
        raise GeoCSVError("schema requires dataset: GeoCSV 2.0 on the first physical line")
    dataset = _comment(first[1], first[0])
    if dataset.key != "dataset" or dataset.value != "GeoCSV 2.0":
        raise GeoCSVError("schema requires dataset: GeoCSV 2.0 on the first physical line")
    comments = [dataset]
    declarations = {"dataset": dataset}
    for line_number, line in lines:
        if line.startswith("#"):
            comment = _comment(line, line_number)
            key = comment.key
            if key and key.startswith("field_") and key not in _FIELD_HEADERS:
                raise GeoCSVError(f"line {line_number}: unsupported #{key} declaration")
            if key in _REQUIRED_HEADERS | _FIELD_HEADERS:
                if key in declarations:
                    raise GeoCSVError(f"line {line_number}: duplicate #{key} declaration")
                declarations[key] = comment
            comments.append(comment)
            continue
        missing = _REQUIRED_HEADERS - declarations.keys()
        if missing:
            raise GeoCSVError(f"line {line_number}: missing required declarations {sorted(missing)}")
        for key, expected in (("dataset", "GeoCSV 2.0"), ("delimiter", ","),
                              ("lineterminator", r"\n")):
            if declarations[key].value != expected:
                raise GeoCSVError(f"line {declarations[key].line_number}: #{key} must be {expected!r}")
        schema = declarations["schema"]
        if schema.value != f"MERMAID GeoCSV v{_SCHEMA_VERSION}":
            raise GeoCSVError(f"line {schema.line_number}: unsupported schema {schema.value!r}. "
                              f"Expected MERMAID GeoCSV v{_SCHEMA_VERSION}.")
        created = declarations["created"]
        try:
            _timestamp(created.value)
        except (ValueError, OverflowError) as exc:
            raise GeoCSVError(f"line {created.line_number}: invalid #created "
                              f"timestamp {created.value!r}: {exc}") from exc
        for key in _FIELD_HEADERS & declarations.keys():
            declaration = declarations[key]
            values = [value.strip() for value in _csv_record(
                declaration.value + "\n", iter(()), ",", declaration.line_number)]
            if len(values) != len(_COLUMNS):
                raise GeoCSVError(f"line {declaration.line_number}: #{key} requires {len(_COLUMNS)} entries")
            expected = {"field_type": _TYPES, "field_unit": _UNITS}.get(key)
            if expected is not None and tuple(values) != expected:
                raise GeoCSVError(f"line {declaration.line_number}: #{key} differs from MERMAID schema")
            declarations[key] = values
        if tuple(_csv_record(line, lines, ",", line_number)) != _COLUMNS:
            raise GeoCSVError(f"line {line_number}: column header differs from MERMAID schema")
        return comments, declarations
    raise GeoCSVError("no column header found")


def _read_records(lines):
    """Decode and validate data records in physical source order."""
    columns = {name: [] for name in _COLUMNS}
    data_lines = []
    identities = {}
    for line_number, line in lines:
        if line.startswith("#"):
            raise GeoCSVError(f"line {line_number}: comments after the column header are invalid")
        cells = _csv_record(line, lines, ",", line_number)
        if len(cells) != len(_COLUMNS):
            raise GeoCSVError(f"line {line_number}: data row has {len(cells)} fields; expected {len(_COLUMNS)}")
        record = {}
        for name, value, field_type in zip(_COLUMNS, cells, _TYPES):
            try:
                record[name] = _convert_value(value, field_type, name)
            except (ValueError, OverflowError) as exc:
                raise GeoCSVError(f"line {line_number}, field {name!r}: invalid {field_type} value {value!r}: {exc}") from exc
        _validate_record(record, line_number)
        for name in ("network", "station"):
            if name in identities and record[name] != identities[name]:
                raise GeoCSVError(f"line {line_number}: mixed {name} within one instrument file")
            identities[name] = record[name]
        for name in _COLUMNS:
            columns[name].append(record[name])
        data_lines.append(line_number)
    return columns, data_lines


def _build_table(columns, data_lines, comments, declarations, source_path, datetime_timezone, download):
    """Build typed pandas columns and attach immutable dataset provenance."""
    typed = {}
    for name, kind in zip(_COLUMNS, _TYPES):
        if kind == "datetime":
            try:
                array = pd.array(columns[name], dtype="datetime64[ns, UTC]")
            except pd.errors.OutOfBoundsDatetime:
                # Six-digit Gregorian epochs can exceed pandas' nanosecond range.
                # Microsecond storage preserves their complete source precision.
                array = pd.array(columns[name], dtype="datetime64[us, UTC]")
            if datetime_timezone is not None:
                array = array.tz_convert(datetime_timezone)
        else:
            array = pd.array(columns[name], dtype={"string": "string", "float": "Float64", "integer": "Int64"}[kind])
        typed[name] = array
    table = pd.DataFrame(typed, index=pd.RangeIndex(len(data_lines), name="source_index"))
    table.attrs["geocsv"] = GeoCSVMetadata(
        source_path=source_path, comments=tuple(comments), schema_version=_SCHEMA_VERSION,
        created=declarations["created"].value, field_types=dict(zip(_COLUMNS, _TYPES)),
        field_units=dict(zip(_COLUMNS, _UNITS)),
        field_long_names=dict(zip(_COLUMNS, declarations["field_long_name"])) if "field_long_name" in declarations else {},
        field_standard_names=dict(zip(_COLUMNS, declarations["field_standard_name"])) if "field_standard_name" in declarations else {},
        delimiter=",", datetime_resolution_ns={
            name: {i: 1000 for i, value in enumerate(columns[name]) if not pd.isna(value)}
            for name, kind in zip(_COLUMNS, _TYPES) if kind == "datetime"},
        download=download, line_numbers=dict(enumerate(data_lines)),
    )
    return table
