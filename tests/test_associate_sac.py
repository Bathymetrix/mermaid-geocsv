"""ObsPy's fresh SAC baseline plus GeoCSV station location fields."""

from dataclasses import replace
import json
from pathlib import Path

import numpy as np
import obspy
import pandas as pd
import pytest
from obspy.io.sac import SACTrace

from mermaid import geocsv


ROOT = Path(__file__).parents[1]
FIXTURES = ROOT / "data/fixtures/P0006/waveforms"
EXAMPLES = json.loads((FIXTURES / "manifest.json").read_text())["examples"]


@pytest.fixture(scope="module")
def producer_tables():
    return geocsv.read(ROOT / "data/fixtures/schema-1.0.0-rc3/P0006.csv")


def event(producer_tables):
    example = EXAMPLES[0]
    trace, = obspy.read(str(FIXTURES / example["mseed"]["path"]))
    return trace, producer_tables[0].loc[[example["source_record_index"]]].copy()


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda item: item["mseed"]["path"])
def test_real_roundtrip_and_independent_sac_reference(example, producer_tables, tmp_path):
    trace, = obspy.read(str(FIXTURES / example["mseed"]["path"]))
    original = trace.copy()
    baseline = SACTrace.from_obspy_trace(trace, keep_sac_header=False).to_obspy_trace(
        round_sampling_interval=False).stats.sac
    assert geocsv.associate(trace, producer_tables, create_sac_header=True) is None
    source = trace.stats.geocsv
    expected = dict(baseline, stla=float(source.estimated_latitude), stlo=float(source.estimated_longitude),
                    stdp=-12345.0 if pd.isna(source.measured_pressure)
                    else float(source.measured_pressure) / 100)
    assert trace.stats.sac == expected
    assert all(trace.stats[key] == value for key, value in original.stats.items())
    np.testing.assert_array_equal(trace.data, original.data)
    before_write = trace.copy()
    path = tmp_path / "located.sac"
    trace.write(str(path), format="SAC")
    actual = SACTrace.read(str(path))
    # Independent comparison reference is never supplied to association.
    reference = SACTrace.read(str(FIXTURES / example["sac"]["path"]))
    for field, key in (("estimated_latitude", "stla"), ("estimated_longitude", "stlo")):
        assert getattr(actual, key) == np.float32(source[field])
        tolerance = 0.5e-6 + abs(float(np.spacing(np.float32(getattr(reference, key)))))
        assert getattr(actual, key) == pytest.approx(getattr(reference, key), abs=tolerance)
    assert actual.stdp == reference.stdp
    assert actual.stel is None
    np.testing.assert_array_equal(actual.data, trace.data.astype(np.float32))
    np.testing.assert_array_equal(actual.data, reference.data)
    assert actual.npts == trace.stats.npts == reference.npts
    assert actual.delta == np.float32(trace.stats.delta)
    assert actual.scale == np.float32(trace.stats.calib)
    reopened = actual.to_obspy_trace(round_sampling_interval=False)
    # Pressure supplies station depth; earthquake-source fields stay undefined.
    for field in ("evla", "evlo", "evel", "evdp"):
        assert field not in reopened.stats.sac
    assert reopened.id == trace.id
    assert abs(reopened.stats.starttime.ns - trace.stats.starttime.ns) <= 1000
    assert abs(reopened.stats.starttime.ns - reference.to_obspy_trace(
        round_sampling_interval=False).stats.starttime.ns) <= 1000
    assert trace.stats == before_write.stats
    np.testing.assert_array_equal(trace.data, before_write.data)


@pytest.mark.parametrize("existing", [None, {}, {"stla": -70, "user0": 99}])
def test_requested_destination_must_be_absent(producer_tables, existing):
    trace, table = event(producer_tables)
    trace.stats.sac = existing
    before = trace.copy()
    with pytest.raises(ValueError, match=r"stats.sac already exists"):
        geocsv.associate(trace, [table], create_sac_header=True)
    assert trace.stats == before.stats
    np.testing.assert_array_equal(trace.data, before.data)


def test_default_leaves_existing_sac_untouched(producer_tables):
    trace, table = event(producer_tables)
    trace.stats.sac = {"stla": -70, "user0": 99}
    before = trace.stats.sac.copy()
    geocsv.associate(trace, [table])
    assert trace.stats.sac == before
    other, table = event(producer_tables)
    geocsv.associate(other, [table])
    assert "sac" not in other.stats


@pytest.mark.parametrize("value", [None, 0, 1, "true"])
def test_option_requires_bool(value):
    with pytest.raises(TypeError, match="create_sac_header must be a bool"):
        geocsv.associate(obspy.Stream(), [], create_sac_header=value)


@pytest.mark.parametrize("field,value", [
    ("estimated_latitude", pd.NA), ("estimated_longitude", None), ("estimated_latitude", 91),
    ("estimated_longitude", -181), ("estimated_latitude", np.inf), ("estimated_latitude", "unknown"),
    ("measured_pressure", pd.NA), ("measured_pressure", -1), ("measured_pressure", np.inf),
    ("measured_pressure", "unknown"),
    ("data_quality", pd.NA),
])
def test_invalid_geographic_source_fails_without_mutation(producer_tables, field, value):
    trace, table = event(producer_tables)
    table[field] = value
    if field == "data_quality":
        table.loc[:, "measured_pressure"] = pd.NA
    before = trace.copy()
    with pytest.raises(ValueError) as exc:
        geocsv.associate(trace, [table], create_sac_header=True)
    source_index = table.index[0]
    metadata = table.attrs["geocsv"]
    assert str(metadata.source_path) in str(exc.value)
    assert f"'source_index': {source_index}, 'source_line': {metadata.line_numbers[source_index]}" in str(exc.value)
    assert trace.stats == before.stats
    np.testing.assert_array_equal(trace.data, before.data)


@pytest.mark.parametrize("pressure,depth", [(0, 0), (1_125_000, 11_250)])
def test_sac_depth_bounds_roundtrip(producer_tables, tmp_path, pressure, depth):
    trace, table = event(producer_tables)
    table.loc[:, "measured_pressure"] = pressure

    geocsv.associate(trace, [table], create_sac_header=True)

    assert trace.stats.geocsv.measured_pressure == pressure
    assert trace.stats.sac.stdp == depth
    path = tmp_path / "depth.sac"
    trace.write(str(path), format="SAC")
    assert SACTrace.read(str(path)).stdp == depth


def test_custom_sac_depth_scale_roundtrip(producer_tables, tmp_path):
    trace, table = event(producer_tables)
    pressure = table["measured_pressure"].iloc[0]
    expected_depth = pressure / 80.0

    geocsv.associate(trace, [table], create_sac_header=True, mbar_per_meter=80.0)

    assert trace.stats.geocsv.measured_pressure == pressure
    assert trace.stats.sac.stdp == expected_depth
    path = tmp_path / "scaled-depth.sac"
    trace.write(str(path), format="SAC")
    assert SACTrace.read(str(path)).stdp == np.float32(expected_depth)


@pytest.mark.parametrize("scale, error_type, message", [
    (0, ValueError, "finite and positive"),
    (float("inf"), ValueError, "finite and positive"),
    (True, TypeError, "real number"),
    (10, ValueError, "projected SAC depth.*exceeds"),
])
def test_invalid_sac_depth_scale_fails_without_mutation(producer_tables, scale, error_type, message):
    trace, table = event(producer_tables)
    before = trace.stats.copy()

    with pytest.raises(error_type, match=message):
        geocsv.associate(trace, [table], create_sac_header=True, mbar_per_meter=scale)

    assert trace.stats == before


@pytest.mark.parametrize("pressure", [np.nextafter(1_125_000.0, np.inf), 1e41],
                         ids=["just-above-limit", "float32-overflow"])
def test_pressure_above_sac_limit_raises_without_mutation(producer_tables, pressure):
    trace, table = event(producer_tables)
    table.loc[:, "measured_pressure"] = pressure
    before = trace.copy()

    with pytest.raises(ValueError, match="measured_pressure.*1,125,000 mbar"):
        geocsv.associate(trace, [table], create_sac_header=True)

    assert trace.stats == before.stats
    np.testing.assert_array_equal(trace.data, before.data)
    geocsv.associate(trace, [table])
    assert trace.stats.geocsv.measured_pressure == pressure
    assert "sac" not in trace.stats


@pytest.mark.parametrize("field,unit", [
    ("estimated_latitude", "radians"), ("estimated_longitude", None),
    ("measured_pressure", "dbar"), ("sample_rate", "kilohertz"),
])
def test_declared_units_are_required(producer_tables, field, unit):
    trace, table = event(producer_tables)
    metadata = table.attrs["geocsv"]
    table.attrs["geocsv"] = replace(metadata, field_units={**metadata.field_units, field: unit})
    before = trace.copy()
    with pytest.raises(ValueError, match=rf"{field} requires declared units .*got {unit!r}"):
        geocsv.associate(trace, [table], create_sac_header=True)
    assert trace.stats == before.stats


def test_fresh_headers_use_source_quality_and_are_independent(producer_tables):
    trace, table = event(producer_tables)
    request = trace.copy()
    requested = table.copy()
    requested.loc[:, "measured_pressure"] = pd.NA
    requested.loc[:, "data_quality"] = "D"  # Synthetic policy case; native Q stays Q.
    repeated = trace.copy()
    geocsv.associate(obspy.Stream([trace, repeated]), [table], create_sac_header=True)
    assert repeated.stats.sac is not trace.stats.sac
    repeated.stats.sac.stla = -70
    assert trace.stats.sac.stla != -70
    geocsv.associate(request, [requested], create_sac_header=True)
    assert request.stats.mseed.dataquality == "Q"
    assert request.stats.sac.stdp == -12345
    assert trace.stats.sac.stdp != -12345
    request.stats.sac.stla = -80
    assert trace.stats.sac.stla != -80


def test_batch_projection_failure_is_transactional(producer_tables):
    first, good = event(producer_tables)
    second = first.copy()
    second.stats.station = "BAD01"
    bad = good.copy()
    bad.loc[:, "station"] = second.stats.station
    bad.loc[:, "measured_pressure"] = 1_125_001
    before = [trace.copy() for trace in (first, second)]
    with pytest.raises(ValueError, match="measured_pressure"):
        geocsv.associate(obspy.Stream([first, second]), [good, bad], create_sac_header=True)
    for trace, original in zip((first, second), before):
        assert trace.stats == original.stats
        np.testing.assert_array_equal(trace.data, original.data)


def test_default_does_not_require_pressure(producer_tables):
    trace, table = event(producer_tables)
    table.loc[:, "measured_pressure"] = pd.NA
    geocsv.associate(trace, [table])
    assert "sac" not in trace.stats


def test_existing_sac_on_later_trace_leaves_whole_batch_unchanged(producer_tables):
    first, table = event(producer_tables)
    second = first.copy()
    second.stats.sac = {}
    before = [trace.copy() for trace in (first, second)]
    with pytest.raises(ValueError, match=r"stats.sac already exists"):
        geocsv.associate(obspy.Stream([first, second]), [table], create_sac_header=True)
    for trace, original in zip((first, second), before):
        assert trace.stats == original.stats
        np.testing.assert_array_equal(trace.data, original.data)


@pytest.mark.parametrize("start_sample", [0, 10])
def test_clipped_real_det_uses_containing_anchor_geography(producer_tables, tmp_path, start_sample):
    trace, table = event(producer_tables)
    trace.stats.starttime += start_sample / trace.stats.sampling_rate
    trace.data = trace.data[start_sample:start_sample + 25].copy()
    geocsv.associate(trace, [table], allow_first_segment=True, create_sac_header=True)
    source = trace.stats.geocsv
    assert source.association.type == "anchor_segment"
    assert source.sample_count != trace.stats.npts == source.association.waveform.sample_count == 25
    path = tmp_path / "clipped.sac"
    trace.write(str(path), format="SAC")
    actual = SACTrace.read(str(path))
    assert actual.stla == np.float32(source.estimated_latitude)
    assert actual.stlo == np.float32(source.estimated_longitude)
    assert actual.stdp == np.float32(source.measured_pressure / 100)
    assert actual.stel is None


def test_stream_mixes_standard_and_anchor_matches_with_fresh_sac_headers(producer_tables):
    """Create independent SAC projections for strict and clipped Stream members."""
    original, table = event(producer_tables)
    clipped = original.copy()
    clipped.stats.starttime += 10 / clipped.stats.sampling_rate
    clipped.data = clipped.data[10:35].copy()
    stream = obspy.Stream([original, clipped])
    before = stream.copy()

    assert geocsv.associate(stream, [table], allow_first_segment=True,
                            create_sac_header=True) is None
    assert [trace.stats.geocsv.association.type for trace in stream] == [
        "single_segment", "anchor_segment"]
    record = table.iloc[0]
    expected = {"stla": float(record.estimated_latitude), "stlo": float(record.estimated_longitude),
                "stdp": float(record.measured_pressure) / 100}
    for trace, native in zip(stream, before):
        assert trace.stats.geocsv.source_index == table.index[0]
        assert trace.stats.geocsv.sample_count == record.sample_count
        assert trace.stats.geocsv.association.waveform.sample_count == trace.stats.npts
        assert {key: trace.stats.sac[key] for key in expected} == expected
        assert all(trace.stats[key] == value for key, value in native.stats.items())
        np.testing.assert_array_equal(trace.data, native.data)
    for key in ("geocsv", "coordinates", "sac"):
        assert stream[0].stats[key] is not stream[1].stats[key]
    assert stream[0].stats.geocsv.association is not stream[1].stats.geocsv.association


def test_native_nanoseconds_and_calibration_survive_header_initialization(producer_tables):
    trace, table = event(producer_tables)
    trace.stats.starttime += 0.000000123
    trace.stats.calib = 2.5
    before = trace.copy()
    geocsv.associate(trace, [table], create_sac_header=True)
    assert trace.stats.starttime.ns == before.stats.starttime.ns
    assert trace.stats.sampling_rate == before.stats.sampling_rate
    assert trace.stats.calib == 2.5
    assert trace.stats.sac.scale == np.float32(2.5)
    np.testing.assert_array_equal(trace.data, before.data)
