"""Match waveform-acquisition records and project MERMAID station metadata."""

from bisect import bisect_left, bisect_right
from datetime import datetime
from decimal import Context, Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
from math import fsum, isfinite

from obspy import Stream, Trace, UTCDateTime
from obspy.core.util import AttribDict
from obspy.io.sac import SACTrace
import numpy as np
import pandas as pd
from pandas.api.types import is_float, is_integer

from ._read import GeoCSVMetadata, _SCHEMA_VERSION


IDENTITY = ("network", "station", "location", "channel")
SAMPLE_RATE_TOLERANCE_HZ = 0.00001  # Absolute rate agreement, independent of grid placement.
NANOSECONDS_PER_SECOND = 1_000_000_000
_NANOSECONDS_PER_UNIT = {"s": NANOSECONDS_PER_SECOND, "ms": 1_000_000, "us": 1_000, "ns": 1}
_SAMPLE_TIME_CONTEXT = Context(prec=28, rounding=ROUND_HALF_EVEN)


def _source_name(metadata):
    if metadata.source_path is not None:
        return str(metadata.source_path)
    return metadata.download.url if metadata.download is not None else "<memory>"


def _invalid_identity_fields(codes, *, source=False):
    """Return invalid SNCL field names; only location may be a known empty string."""
    return [field for field, code in zip(IDENTITY, codes)
            if not isinstance(code, str)
            or (not code.strip() and not (field == "location" and code == ("  " if source else "")))]


def _invalid_timing_fields(time, count, rate):
    """Return problems with the timing and sampling parts of a waveform key."""
    problems = []
    if not isinstance(time, datetime) or time.tzinfo is None or time.utcoffset() is None:
        problems.append("derived_time must be a timezone-aware datetime")
    if not is_integer(count) or count <= 0:
        problems.append("sample_count must be a positive integer")
    if not (is_float(rate) or is_integer(rate)) or not isfinite(rate) or rate <= 0:
        problems.append("sample_rate must be finite and positive")
    return problems


def _coordinates(context, record, metadata):
    missing = [field for field in ("estimated_latitude", "estimated_longitude")
               if pd.isna(record.get(field, pd.NA))]
    if missing:
        raise ValueError(f"{context}: coordinate projection requires both estimated_latitude "
                         f"and estimated_longitude; missing {', '.join(missing)}")
    projected = {}
    for field, key, unit, lower, upper in (
        ("estimated_latitude", "latitude", "degrees_north", -90, 90),
        ("estimated_longitude", "longitude", "degrees_east", -180, 180),
    ):
        value = record[field]
        declared_unit = metadata.field_units.get(field)
        if declared_unit != unit:
            raise ValueError(f"{context}: {field} requires declared units {unit}, got {declared_unit!r}")
        try:
            coordinate = float(value)
            valid = isfinite(coordinate) and lower <= value <= upper
        except (ValueError, TypeError, OverflowError):
            valid = False
        if not valid:
            raise ValueError(f"{context}: invalid {field} {value!r}, expected a finite number "
                             f"in [{lower}, {upper}] {unit}")
        projected[key] = coordinate
    return AttribDict(projected)


def _sac_depth(trace_id, match, mbar_per_meter):
    """Return a pressure-derived station depth or None for a REQ without pressure."""
    dataset_index, record_index, record, metadata = match
    context = f"{trace_id}: source {_record_context(dataset_index, record_index, metadata)}"
    pressure = record.get("measured_pressure")
    if pressure is None or pd.isna(pressure):
        quality = record.get("data_quality")
        if not isinstance(quality, str) or quality != "D":
            raise ValueError(f"{context}: missing measured_pressure; "
                             "only REQ source rows (data_quality D) may omit depth")
        return None
    declared_unit = metadata.field_units.get("measured_pressure")
    if declared_unit != "mbar":
        raise ValueError(f"{context}: measured_pressure requires declared units mbar, "
                         f"got {declared_unit!r}")
    max_pressure_mbar = 1_125_000  # 1,125 bar
    try:
        valid = 0 <= pressure <= max_pressure_mbar
    except TypeError:
        valid = False
    if not valid:
        raise ValueError(
            f"{context}: SAC depth requires measured_pressure between 0 and "
            f"{max_pressure_mbar:,} mbar inclusive, got {pressure!r}")
    depth = float(pressure) / mbar_per_meter
    max_depth_meters = 11_250
    if depth > max_depth_meters:
        raise ValueError(f"{context}: projected SAC depth {depth:g} m exceeds "
                         f"{max_depth_meters:,} m with mbar_per_meter={mbar_per_meter:g}")
    return depth


def _sac_header(trace, coordinates, ranges, mbar_per_meter):
    """Create a SAC baseline with anchor coordinates and mean source depth."""
    depths = []
    for match, _, _, _ in ranges:
        depth = _sac_depth(trace.id, match, mbar_per_meter)
        if depth is not None:
            depths.append(depth)
    depth = fsum(depths) / len(depths) if depths else -12345.0  # SAC undefined.
    sac = SACTrace.from_obspy_trace(trace, keep_sac_header=False)
    headers = sac.to_obspy_trace(round_sampling_interval=False).stats.sac
    headers.update({"stla": coordinates.latitude, "stlo": coordinates.longitude, "stdp": depth})
    return headers


def _timestamp_ns(value):
    """Convert a zoned pandas timestamp to Python integer UTC nanoseconds."""
    timestamp = pd.Timestamp(value)
    # Convert to a Python int before scaling beyond pandas' int64 range.
    return int(timestamp.asm8.view("int64")) * _NANOSECONDS_PER_UNIT[timestamp.unit]


def _sample_offset_ns(sample_index, rate):
    """Return the relative sample time rounded to integer nanoseconds."""
    with localcontext(_SAMPLE_TIME_CONTEXT):
        return round(Decimal(sample_index) * NANOSECONDS_PER_SECOND / rate)


def _source_last_sample_ns(time_ns, record):
    """Return last-sample UTC nanoseconds for a validated waveform row."""
    count, rate = record["sample_count"], record["sample_rate"]
    return time_ns + _sample_offset_ns(int(count) - 1, Decimal(str(rate)))


def _record_context(dataset_index, record_index, metadata):
    return {"source": _source_name(metadata), "dataset": dataset_index,
            "source_index": record_index,
            "source_line": metadata.line_numbers.get(record_index, "unknown")}


def _overlapping_events(trace, datasets, tolerance_ns):
    """Yield same-SNCL interval candidates overlapping the trace within tolerance."""
    sncl = tuple(trace.stats[key] for key in IDENTITY)
    for dataset_index, event_index, metadata in datasets:
        indexed = event_index.get(sncl)
        if indexed is None:
            continue
        event_table, timed_records, timed_times, latest_ends = indexed
        first = bisect_left(latest_ends, trace.stats.starttime.ns - tolerance_ns)
        last = bisect_right(timed_times, trace.stats.endtime.ns + tolerance_ns)
        for time_ns, record_index in timed_records[first:last]:
            record = event_table.loc[record_index]
            end_ns = _source_last_sample_ns(time_ns, record)
            if end_ns < trace.stats.starttime.ns - tolerance_ns:
                continue
            yield dataset_index, record_index, record, metadata


def _association_details(trace, anchor, association_type, ranges):
    """Snapshot the source ranges and alignment evidence used for this trace."""
    rate = Decimal(str(trace.stats.sampling_rate))
    segments = []
    max_grid = None
    max_rate = None
    # Stable ordering also determines the reported source/sample in a tie.
    ranges = sorted(ranges, key=lambda item: (
        _timestamp_ns(item[0][2]["derived_time"]), item[0][0], item[0][1]))
    for match, first_sample, clipped_first, clipped_stop in ranges:
        dataset_index, record_index, record, metadata = match
        start_ns = _timestamp_ns(record["derived_time"])
        source_rate = Decimal(str(record["sample_rate"]))
        reference = {"dataset_index": dataset_index,
                     "source_index": int(record_index),
                     "source_line": metadata.line_numbers.get(record_index)}
        segments.append(AttribDict({
            **{key: record[key] for key in IDENTITY},
            "starttime": UTCDateTime(ns=start_ns),
            "endtime": UTCDateTime(ns=_source_last_sample_ns(start_ns, record)),
            "sampling_rate_hz": float(source_rate),
            "sample_count": int(record["sample_count"]),
            **reference,
            "waveform_sample_start": clipped_first,
            "waveform_sample_stop": clipped_stop,
        }))
        offset_ns = start_ns - trace.stats.starttime.ns
        for sample in (clipped_first, clipped_stop - 1):
            source_ns = offset_ns + _sample_offset_ns(sample - first_sample, source_rate)
            waveform_ns = _sample_offset_ns(sample, rate)
            difference_ns = abs(source_ns - waveform_ns)
            if max_grid is None or difference_ns > max_grid[0]:
                max_grid = (difference_ns, {**reference, "waveform_sample_index": sample})
        difference_hz = abs(float(source_rate) - trace.stats.sampling_rate)
        if max_rate is None or difference_hz > max_rate[0]:
            max_rate = (difference_hz, reference)
    return AttribDict({
        "type": association_type,
        "waveform": {
            **{key: trace.stats[key] for key in IDENTITY},
            "starttime": UTCDateTime(ns=trace.stats.starttime.ns),
            "endtime": UTCDateTime(ns=trace.stats.endtime.ns),
            "sampling_rate_hz": trace.stats.sampling_rate,
            "sample_count": trace.stats.npts,
        },
        "coverage_segments": tuple(segments),
        "waveform_start_offset_seconds": (
            trace.stats.starttime.ns - _timestamp_ns(anchor[2]["derived_time"])
        ) / NANOSECONDS_PER_SECOND,
        "max_sample_grid_offset": {"seconds": max_grid[0] / NANOSECONDS_PER_SECOND,
                                   **max_grid[1]},
        "max_sample_rate_difference": {"hz": max_rate[0], **max_rate[1]},
    })


def _coverage_range_context(coverage_range):
    if coverage_range is None:
        return "none"
    (dataset_index, record_index, _, metadata), _, start, stop = coverage_range
    return f"[{start}, {stop}) from {_record_context(dataset_index, record_index, metadata)}"


def _rates_agree(waveform_rate, source_rate):
    return (waveform_rate - SAMPLE_RATE_TOLERANCE_HZ <= float(source_rate)
            <= waveform_rate + SAMPLE_RATE_TOLERANCE_HZ)


def _validate_coverage(trace, overlapping):
    """Return clipped source ranges with unambiguous, gap-free grid coverage."""
    rate = Decimal(str(trace.stats.sampling_rate))
    ranges = []
    for dataset_index, record_index, record, metadata in overlapping:
        context = f"source coverage {_record_context(dataset_index, record_index, metadata)}"
        count, source_rate = record["sample_count"], record["sample_rate"]
        if not _rates_agree(trace.stats.sampling_rate, source_rate):
            raise ValueError(f"{context}: incompatible sample_rate={source_rate} Hz "
                             f"for waveform sampling_rate={trace.stats.sampling_rate} Hz "
                             f"within {SAMPLE_RATE_TOLERANCE_HZ} Hz")
        offset_ns = _timestamp_ns(record["derived_time"]) - trace.stats.starttime.ns
        first_sample = round(Decimal(offset_ns) * rate / NANOSECONDS_PER_SECOND)
        stop_sample = first_sample + int(count)
        clipped_first = max(0, first_sample)
        clipped_stop = min(trace.stats.npts, stop_sample)
        if clipped_stop <= clipped_first:
            continue
        # Only the retained source samples must align. Source data outside the
        # downloaded window do not have to fit inside that window.
        for sample in (clipped_first, clipped_stop - 1):
            source_ns = offset_ns + round(
                Decimal(sample - first_sample) * NANOSECONDS_PER_SECOND / Decimal(str(source_rate)))
            # Compare in sample units before rounding the waveform time to ns.
            # A half-sample tie has no unique placement, even at a window edge.
            displacement = Decimal(source_ns) * rate / NANOSECONDS_PER_SECOND - sample
            if abs(displacement) == Decimal("0.5"):
                raise ValueError(f"{context}: retained sample {sample} is exactly halfway "
                                 "between waveform sample indices; source coverage is ambiguous")
            if abs(displacement) > Decimal("0.5"):
                raise ValueError(f"{context}: retained sample {sample} is off the waveform "
                                 "sample grid by more than half a sample interval")
        ranges.append(((dataset_index, record_index, record, metadata),
                       first_sample, clipped_first, clipped_stop))
    covered = 0
    previous_range = None
    for coverage_range in sorted(ranges, key=lambda item: (item[2], item[3])):
        _, _, first_sample, stop_sample = coverage_range
        if first_sample > covered:
            raise ValueError(f"source coverage has a gap at sample {covered} "
                             f"(missing waveform range [{covered}, {first_sample})). "
                             f"Previous source range {_coverage_range_context(previous_range)}. "
                             f"Next source range {_coverage_range_context(coverage_range)}.")
        if stop_sample > covered:
            covered = stop_sample
            previous_range = coverage_range
    if covered != trace.stats.npts:
        raise ValueError(f"source coverage contains {covered} unique samples "
                         f"after clipping and overlap removal; requires exactly "
                         f"npts={trace.stats.npts}. Missing waveform range [{covered}, {trace.stats.npts}). "
                         f"Last source range {_coverage_range_context(previous_range)}.")

    return ranges


def associate(waveforms, tables, *, time_tolerance_seconds=0.001, allow_clipped_or_combined=False,
              create_sac_header=False, mbar_per_meter=100.0):
    """Validate and attach metadata for the public association operation.

    See ``mermaid.geocsv.associate`` for parameters, errors, and guarantees.
    """
    if not isinstance(allow_clipped_or_combined, bool):
        raise TypeError("allow_clipped_or_combined must be a bool")
    if not isinstance(create_sac_header, bool):
        raise TypeError("create_sac_header must be a bool")
    if not (is_float(mbar_per_meter) or is_integer(mbar_per_meter)):
        raise TypeError("mbar_per_meter must be a real number")
    try:
        mbar_per_meter = float(mbar_per_meter)
    except OverflowError as exc:
        raise ValueError("mbar_per_meter must be finite and positive") from exc
    if not isfinite(mbar_per_meter) or mbar_per_meter <= 0:
        raise ValueError("mbar_per_meter must be finite and positive")
    tolerance_ns = _time_tolerance_ns(time_tolerance_seconds)
    traces, indexed_tables = _prepare_inputs(waveforms, tables, create_sac_header)
    datasets = _index_waveform_rows(indexed_tables, traces, tolerance_ns)
    associations = _match_waveforms(traces, datasets, tolerance_ns, allow_clipped_or_combined)
    plans = _plan_projections(associations, create_sac_header, mbar_per_meter)

    for trace, attachment, coordinates, headers in plans:
        trace.stats.geocsv = attachment
        trace.stats.coordinates = coordinates
        if headers is not None:
            trace.stats.sac = headers


def _time_tolerance_ns(time_tolerance_seconds):
    try:
        with localcontext(_SAMPLE_TIME_CONTEXT):
            tolerance = Decimal(str(time_tolerance_seconds))
    except InvalidOperation as exc:
        raise ValueError("time_tolerance_seconds must be finite, nonnegative seconds") from exc
    if not tolerance.is_finite() or tolerance < 0:
        raise ValueError("time_tolerance_seconds must be finite, nonnegative seconds")
    # All compared times are integer nanoseconds. Floor the inclusive bound exactly.
    numerator, denominator = tolerance.as_integer_ratio()
    return numerator * NANOSECONDS_PER_SECOND // denominator


def _prepare_inputs(waveforms, tables, create_sac_header):
    """Collect inputs and verify that attachment destinations are available."""
    if isinstance(waveforms, Trace):
        traces = [waveforms]
    elif isinstance(waveforms, Stream):
        traces = list(waveforms)
    else:
        raise TypeError("waveforms must be an ObsPy Trace or Stream")

    if isinstance(tables, pd.DataFrame):
        raise TypeError("tables must contain pandas DataFrames from geocsv.read. "
                        "Pass the list returned by geocsv.read or wrap a single table as [table].")
    try:
        indexed_tables = enumerate(tables)
    except TypeError as exc:
        raise TypeError(f"tables must contain pandas DataFrames from geocsv.read, "
                        f"got {type(tables).__name__}") from exc

    destinations = (("geocsv", "coordinates", "sac") if create_sac_header
                    else ("geocsv", "coordinates"))
    for trace in traces:
        for key in destinations:
            if key in trace.stats:
                raise ValueError(f"{trace.id}: stats.{key} already exists; "
                                 "use a trace without this destination, such as a fresh waveform")
    return traces, indexed_tables


def _index_waveform_rows(indexed_tables, traces, tolerance_ns):
    """Validate waveform datasets and index their source rows by SNCL and time."""
    datasets = []
    seen_events = {}
    for dataset_index, table in indexed_tables:
        if not isinstance(table, pd.DataFrame):
            raise TypeError(f"tables[{dataset_index}] must be a pandas DataFrame from geocsv.read, "
                            f"got {type(table).__name__}")
        metadata = table.attrs.get("geocsv")
        if "record_type" not in table:
            continue
        event_table = table.loc[table["record_type"].eq("waveform")]
        if event_table.empty:
            continue
        _validate_waveform_dataset(dataset_index, table, event_table, metadata)
        event_index = _index_dataset(
            dataset_index, event_table, metadata, seen_events, traces, tolerance_ns)
        datasets.append((dataset_index, event_index, metadata))
    return datasets


def _validate_waveform_dataset(dataset_index, table, event_table, metadata):
    required = set(IDENTITY) | {"derived_time", "sample_rate", "sample_count"}
    missing = required - set(event_table.columns)
    if missing:
        raise ValueError(f"waveform dataset {dataset_index} lacks columns {sorted(missing)}")
    if not isinstance(metadata, GeoCSVMetadata) or metadata.schema_version != _SCHEMA_VERSION:
        raise ValueError(f"dataset {dataset_index} lacks geocsv.read provenance")
    source_indices = table.index
    if (source_indices.name != "source_index"
            or not pd.api.types.is_integer_dtype(source_indices.dtype)
            or not source_indices.is_unique):
        raise ValueError(
            f"dataset {dataset_index} ({_source_name(metadata)}): source_index must be "
            "the original unique integer index. Preserve it when filtering or sorting.")
    for source_index in source_indices:
        if source_index not in metadata.line_numbers:
            raise ValueError(
                f"dataset {dataset_index} ({_source_name(metadata)}): source_index "
                f"{source_index!r} is absent from the GeoCSV source line map")
    declared_unit = metadata.field_units.get("sample_rate")
    if declared_unit != "hertz":
        raise ValueError(f"dataset {dataset_index} ({_source_name(metadata)}): "
                         f"sample_rate requires declared units hertz, got {declared_unit!r}")
    reserved = {"source_index", "source_line", "dataset_index", "metadata",
                "association"} & set(table.columns)
    if reserved:
        raise ValueError(f"event columns collide with attachment keys: {sorted(reserved)}")
    container_conflicts = set(table.columns) & set(dir(AttribDict))
    if container_conflicts:
        raise ValueError(
            f"event dataset {dataset_index} ({_source_name(metadata)}): columns collide "
            f"with reserved ObsPy AttribDict attributes or methods: "
            f"{sorted(container_conflicts)}; stats.geocsv uses this container, "
            "so source columns must not shadow its attributes or methods")


def _index_dataset(dataset_index, event_table, metadata, seen_events, traces, tolerance_ns):
    """Index one dataset and check its keys against all datasets seen so far."""
    event_index = {}
    for sncl, identity_table in event_table.groupby(list(IDENTITY), sort=False, dropna=False):
        invalid = _invalid_identity_fields(sncl, source=True)
        if invalid:
            source_lines = [metadata.line_numbers[index] for index in identity_table.index]
            raise ValueError(
                f"{_source_name(metadata)}, dataset {dataset_index}, rows "
                f"{list(identity_table.index)}, source lines {source_lines}: "
                f"invalid event identity fields {invalid}; "
                "network, station, channel require nonempty strings; location "
                "requires a nonempty code or two literal spaces")
        # Compare the defined source blank code without rewriting either identity.
        sncl = tuple("" if field == "location" and code == "  " else code
                     for field, code in zip(IDENTITY, sncl))
        timed_records = []
        # Scalar access avoids pandas 2.3.3's bulk conversion of zoned timestamps
        # outside the nanosecond range, which can crash during row iteration.
        for record_index in identity_table.index:
            time = identity_table.at[record_index, "derived_time"]
            count = identity_table.at[record_index, "sample_count"]
            source_rate = identity_table.at[record_index, "sample_rate"]
            source = _record_context(dataset_index, record_index, metadata)
            invalid = _invalid_timing_fields(time, count, source_rate)
            if invalid:
                raise ValueError(f"invalid waveform matching key {source}: {', '.join(invalid)}")
            time_ns = _timestamp_ns(time)
            key = (sncl, time_ns, int(count), float(source_rate))
            if key in seen_events:
                record = identity_table.loc[record_index]
                end_ns = _source_last_sample_ns(time_ns, record)
                affected = [
                    f"trace {index} {trace.id} at {trace.stats.starttime} "
                    f"through {trace.stats.endtime}"
                    for index, trace in enumerate(traces)
                    if tuple(trace.stats[name] for name in IDENTITY) == sncl
                    and time_ns - tolerance_ns <= trace.stats.starttime.ns
                    <= end_ns + tolerance_ns]
                raise ValueError(
                    f"ambiguous duplicate GeoCSV event rows for SNCL {sncl}, "
                    f"UTC derived_time={pd.Timestamp(time).tz_convert('UTC').isoformat()}, "
                    f"sample_count={count}, sample_rate={source_rate}: "
                    f"(source, dataset, source_index) {seen_events[key]} and {source}; "
                    f"affected traces: {affected}; source line numbers are one-based "
                    "physical starting lines. Quality and coordinates do not "
                    "disambiguate matching keys. No anchor was chosen; resolve "
                    "the source ambiguity or fill headers manually outside "
                    "geocsv.associate")
            seen_events[key] = source
            timed_records.append((time_ns, record_index))
        timed_records.sort()
        timed_times = tuple(item[0] for item in timed_records)
        latest_ends = []
        for time_ns, record_index in timed_records:
            end_ns = _source_last_sample_ns(time_ns, identity_table.loc[record_index])
            latest_ends.append(max(end_ns, latest_ends[-1] if latest_ends else time_ns))
        event_index[sncl] = (identity_table, timed_records, timed_times, latest_ends)
    return event_index


def _validate_trace(trace, trace_index):
    sncl = tuple(trace.stats[key] for key in IDENTITY)
    invalid = _invalid_identity_fields(sncl)
    if invalid:
        raise ValueError(f"trace {trace_index} {trace.id}: invalid waveform identity "
                         f"fields {invalid}; only location may be an empty string; "
                         "no identity field may be missing")
    if not len(trace.data):
        raise ValueError(f"{trace.id}: association requires nonempty loaded samples")
    if trace.stats.npts != len(trace.data):
        raise ValueError(f"trace {trace_index} {trace.id}: npts={trace.stats.npts} differs "
                         f"from data length {len(trace.data)}. Load the waveform samples.")
    rate = trace.stats.sampling_rate
    if not isfinite(rate) or rate <= 0:
        raise ValueError(f"{trace.id}: sampling_rate must be finite and positive")
    if np.ma.is_masked(trace.data):
        raise ValueError(f"trace {trace_index} {trace.id}: masked gaps prevent "
                         "contiguous segment association")
    return sncl, rate


def _strict_matches(trace, datasets, sncl, rate, tolerance_ns):
    """Return strict matches and diagnostics for the SNCL and start-time candidates."""
    matches, candidates = [], []
    trace_time_ns = trace.stats.starttime.ns
    for dataset_index, event_index, metadata in datasets:
        indexed = event_index.get(sncl)
        if indexed is None:
            continue
        event_table, timed_records, timed_times, _ = indexed
        first = bisect_left(timed_times, trace_time_ns - tolerance_ns)
        last = bisect_right(timed_times, trace_time_ns + tolerance_ns)
        for _, record_index in timed_records[first:last]:
            record = event_table.loc[record_index]
            count, source_rate = record["sample_count"], record["sample_rate"]
            reasons = []
            if count != trace.stats.npts:
                reasons.append(f"sample_count={count} differs from npts={trace.stats.npts}")
            if not _rates_agree(rate, source_rate):
                reasons.append(f"sample_rate={source_rate} incompatible with {rate} Hz")
            match = (dataset_index, record_index, record, metadata)
            candidates.append({**_record_context(dataset_index, record_index, metadata),
                               "reasons": reasons})
            if reasons:
                continue
            matches.append(match)
    return matches, candidates


def _containing_anchors(trace, datasets, tolerance_ns):
    """Find the source intervals containing the first waveform sample."""
    trace_time_ns = trace.stats.starttime.ns
    anchors = []
    for match in _overlapping_events(trace, datasets, tolerance_ns):
        record = match[2]
        source_ns = _timestamp_ns(record["derived_time"])
        end_ns = _source_last_sample_ns(source_ns, record)
        if source_ns - tolerance_ns <= trace_time_ns <= end_ns + tolerance_ns:
            anchors.append(match)
    return anchors


def _match_waveforms(traces, datasets, tolerance_ns, allow_clipped_or_combined):
    """Resolve every match and validate fallback coverage before projection."""
    associations = []
    failures = []
    for trace_index, trace in enumerate(traces):
        sncl, rate = _validate_trace(trace, trace_index)
        matches, candidates = _strict_matches(trace, datasets, sncl, rate, tolerance_ns)
        association_type = "single_segment"
        ranges = None
        if allow_clipped_or_combined:
            anchors = _containing_anchors(trace, datasets, tolerance_ns)
            if len(anchors) > 1:
                contexts = [dict(_record_context(item[0], item[1], item[3]),
                                 derived_time=str(item[2]["derived_time"]),
                                 sample_count=item[2]["sample_count"],
                                 sample_rate=item[2]["sample_rate"])
                            for item in anchors]
                failures.append(
                    f"trace {trace_index} {trace.id} at {trace.stats.starttime} through "
                    f"{trace.stats.endtime}: ambiguous ({len(anchors)} containing anchor rows). "
                    f"Source candidates (zero-based source index, one-based physical starting line): "
                    f"{contexts}. No anchor was chosen. Resolve the source ambiguity or "
                    "fill headers manually outside geocsv.associate.")
                continue
            if not matches and len(anchors) == 1:
                try:
                    # Coverage selection uses half a waveform sample at either
                    # edge, independently of the absolute anchor time tolerance.
                    rate_numerator, rate_denominator = Decimal(str(rate)).as_integer_ratio()
                    grid_tolerance_ns = (
                        NANOSECONDS_PER_SECOND * rate_denominator // (2 * rate_numerator))
                    coverage = _overlapping_events(trace, datasets, grid_tolerance_ns)
                    with localcontext(_SAMPLE_TIME_CONTEXT):
                        ranges = _validate_coverage(trace, coverage)
                except ValueError as exc:
                    failures.append(f"trace {trace_index} {trace.id}: {exc}")
                    continue
                matches = anchors
                association_type = "anchor_segment"
        if len(matches) != 1:
            outcome = "no match" if not matches else f"ambiguous ({len(matches)} matches)"
            if not matches and allow_clipped_or_combined and not anchors:
                outcome += " (no containing source segment for the waveform start)"
            failures.append(
                f"trace {trace_index} {trace.id} at {trace.stats.starttime} "
                f"through {trace.stats.endtime}: {outcome}; "
                f"required npts={trace.stats.npts}, rate={rate} Hz "
                f"within {SAMPLE_RATE_TOLERANCE_HZ} Hz; "
                f"SNCL/time candidates (source, dataset, source_index, line, reasons): {candidates}")
            continue
        if ranges is None:
            ranges = [(matches[0], 0, 0, trace.stats.npts)]
        associations.append((trace, matches[0], association_type, ranges))

    if failures:
        raise ValueError("GeoCSV association failed; no traces were modified:\n"
                         + "\n".join(failures))
    return associations


def _plan_projections(associations, create_sac_header, mbar_per_meter):
    """Build and validate all fresh attachments before modifying any trace."""
    plans = []
    for trace, anchor, association_type, ranges in associations:
        dataset_index, record_index, record, metadata = anchor
        context = f"{trace.id}: source {_record_context(dataset_index, record_index, metadata)}"
        attachment = AttribDict({**record.to_dict(), "source_index": record_index,
                                 "source_line": metadata.line_numbers.get(record_index),
                                 "dataset_index": dataset_index, "metadata": metadata,
                                 "association": _association_details(
                                     trace, anchor, association_type, ranges)})
        coordinates = _coordinates(context, record, metadata)
        headers = None
        if create_sac_header:
            headers = _sac_header(trace, coordinates, ranges, mbar_per_meter)
        plans.append((trace, attachment, coordinates, headers))
    return plans
