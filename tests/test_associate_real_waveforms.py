"""Association of a saved EarthScope response and of parsed source location codes."""

import csv
from decimal import ROUND_HALF_EVEN, getcontext, localcontext
import io
import json
from pathlib import Path

import numpy as np
import obspy
import pandas as pd
import pytest
from obspy.io.sac import SACTrace

from mermaid import geocsv


FIXTURE = Path(__file__).parent / "fixtures/association/P0006_20180713_earthscope"
MANIFEST = json.loads((FIXTURE / "manifest.json").read_text())
PRODUCER_FIXTURES = Path(__file__).parents[1] / "data/fixtures/schema-1.0.0-rc5"


@pytest.mark.parametrize("allow_trimmed_or_merged", [False, True], ids=["strict", "anchor"])
def test_association_is_independent_of_caller_decimal_precision(allow_trimmed_or_merged):
    waveform_path = (MANIFEST["request"]["path"] if allow_trimmed_or_merged
                     else MANIFEST["originals"][0]["mseed"]["path"])
    waveform, = obspy.read(str(FIXTURE / waveform_path), format="MSEED")
    tables = geocsv.read(PRODUCER_FIXTURES / "P0006.csv")
    reference = waveform.copy()
    geocsv.associate(reference, tables, allow_trimmed_or_merged=allow_trimmed_or_merged)

    precision = 6 if allow_trimmed_or_merged else 12
    with localcontext(prec=precision, rounding=ROUND_HALF_EVEN):
        geocsv.associate(waveform, tables, allow_trimmed_or_merged=allow_trimmed_or_merged)
        assert getcontext().prec == precision
        assert getcontext().rounding == ROUND_HALF_EVEN

    report = waveform.stats.geocsv.association
    assert report.type == ("anchor_segment" if allow_trimmed_or_merged else "single_segment")
    assert report == reference.stats.geocsv.association


def test_earthscope_response_matches_known_overlapping_originals():
    request = MANIFEST["request"]
    response, = obspy.read(str(FIXTURE / request["path"]), format="MSEED")
    detected, requested = [obspy.read(str(FIXTURE / item["mseed"]["path"]))[0]
                           for item in MANIFEST["originals"]]
    start = obspy.UTCDateTime(request["parameters"]["starttime"])
    end = obspy.UTCDateTime(request["parameters"]["endtime"])
    assert response.id == detected.id == requested.id == "MH.P0006.00.BDH"
    assert detected.stats.starttime < start < requested.stats.starttime
    assert requested.stats.starttime < detected.stats.endtime < end < requested.stats.endtime
    assert start <= response.stats.starttime < detected.stats.endtime
    assert detected.stats.endtime < response.stats.endtime <= end
    assert response.stats.npts == 9403
    assert response.stats.starttime.ns == 1531475290037533000
    assert abs(response.stats.endtime.ns - 1531475759971829792) <= 1
    assert response.stats.mseed.dataquality == "M"
    assert detected.stats.mseed.dataquality == "Q"
    assert requested.stats.mseed.dataquality == "D"
    assert response.stats.sampling_rate == detected.stats.sampling_rate == requested.stats.sampling_rate
    assert (detected.stats.npts, requested.stats.npts) == (4768, 9600)
    assert not np.ma.is_masked(response.data)
    # This is observed equality for this saved response, not an archive policy.
    np.testing.assert_array_equal(response.data[:4630], detected.data[138:4768])
    np.testing.assert_array_equal(response.data[4630:], requested.data[4192:8965])
    for original in MANIFEST["originals"]:
        mseed, = obspy.read(str(FIXTURE / original["mseed"]["path"]))
        sac, = obspy.read(str(FIXTURE / original["sac"]["path"]),
                          round_sampling_interval=False)
        assert sac.id == mseed.id
        np.testing.assert_array_equal(sac.data, mseed.data)


def test_clipped_earthscope_response_association_and_sac_export(tmp_path):
    # Read raw response bytes directly: no client trim, explicit merge, resampling or fill.
    waveform, = obspy.read(str(FIXTURE / MANIFEST["request"]["path"]), format="MSEED")
    tables = geocsv.read(PRODUCER_FIXTURES / "P0006.csv")
    original = waveform.copy()
    with pytest.raises(ValueError, match="no match"):
        geocsv.associate(waveform, tables, time_tolerance_seconds=0.001)
    assert waveform.stats == original.stats
    np.testing.assert_array_equal(waveform.data, original.data)
    # Source-grid placement is automatic; no absolute time override is needed.
    geocsv.associate(waveform, tables, allow_trimmed_or_merged=True, create_sac_header=True)
    attached = waveform.stats.geocsv
    report = attached.association
    assert report.type == "anchor_segment"
    assert attached.source_index == 237
    assert attached.sample_count == 4768
    assert attached.data_quality == "Q"  # Native archive M is not a selection hint.
    assert report.waveform.sample_count == waveform.stats.npts == 9403
    assert report.waveform_start_offset_seconds == 6.897559
    first, second = report.coverage_segments
    assert first.location == second.location == waveform.stats.location == "00"
    assert [(segment.dataset_index, segment.source_index, segment.source_line)
            for segment in (first, second)] == [(0, 237, 252), (0, 238, 253)]
    assert [(segment.waveform_sample_start, segment.waveform_sample_stop)
            for segment in (first, second)] == [(0, 4630), (438, 9403)]
    assert first.starttime < waveform.stats.starttime < first.endtime
    assert second.starttime < waveform.stats.endtime < second.endtime
    assert first.waveform_sample_stop - second.waveform_sample_start == 4192
    assert dict(report.max_sample_grid_offset) == {
        "seconds": 0.021031578, "dataset_index": 0, "source_index": 238,
        "source_line": 253, "waveform_sample_index": 438}
    assert report.max_sample_grid_offset.seconds < waveform.stats.delta / 2
    assert report.max_sample_rate_difference.hz == pytest.approx(1.8617771502252525e-7, abs=1e-15)
    assert all(waveform.stats[key] == value for key, value in original.stats.items())
    np.testing.assert_array_equal(waveform.data, original.data)

    before_export = waveform.copy()
    output = tmp_path / "P0006_clipped.sac"
    assert waveform.write(str(output), format="SAC") is None
    actual = SACTrace.read(str(output))
    reference = SACTrace.read(str(FIXTURE / MANIFEST["originals"][0]["sac"]["path"]))
    for key, field in (("stla", "estimated_latitude"), ("stlo", "estimated_longitude")):
        # The export must exactly reflect the current source at SAC precision.
        assert getattr(actual, key) == np.float32(attached[field])
        # GeoCSV's float64 calculation and the independent float32 SAC
        # reference may round to adjacent representable float32 values.
        np.testing.assert_array_max_ulp(
            np.float32(getattr(actual, key)),
            np.float32(getattr(reference, key)), maxulp=1)
    assert actual.stdp == reference.stdp
    assert actual.stel is None
    assert actual.npts == waveform.stats.npts
    assert actual.delta == np.float32(waveform.stats.delta)
    reopened = actual.to_obspy_trace(round_sampling_interval=False)
    assert reopened.id == waveform.id
    assert abs(reopened.stats.starttime.ns - waveform.stats.starttime.ns) <= 1000
    np.testing.assert_array_equal(actual.data, original.data.astype(np.float32))
    assert waveform.stats == before_export.stats
    np.testing.assert_array_equal(waveform.data, before_export.data)


@pytest.mark.parametrize("transform, message", [
    pytest.param(lambda table: table.reset_index(drop=True), "unique integer",
                 id="reset-index"),
    pytest.param(lambda table: pd.concat([table], ignore_index=True), "unique integer",
                 id="concat-ignore-index"),
    pytest.param(lambda table: table.loc[[237, 0, 0]], "unique integer",
                 id="duplicate-index"),
    pytest.param(lambda table: table.set_axis(table.index.astype("float64")), "unique integer",
                 id="float-index"),
    pytest.param(lambda table: table.reindex([237, 999999]), "999999.*source line map",
                 id="reindex-unknown-label"),
])
def test_invalid_source_index_fails_before_attachment(transform, message):
    table, = geocsv.read(PRODUCER_FIXTURES / "P0006.csv")
    waveform, = obspy.read(str(FIXTURE / MANIFEST["originals"][0]["mseed"]["path"]))
    before = waveform.copy()

    with pytest.raises(ValueError, match=f"source_index.*{message}") as exc:
        geocsv.associate(waveform, [transform(table.loc[[237, 0]])], create_sac_header=True)

    assert "dataset 0" in str(exc.value) and "P0006.csv" in str(exc.value)
    assert waveform.stats == before.stats
    np.testing.assert_array_equal(waveform.data, before.data)


def test_filtered_and_sorted_table_preserves_source_citations():
    table, = geocsv.read(PRODUCER_FIXTURES / "P0006.csv")
    waveform, = obspy.read(str(FIXTURE / MANIFEST["originals"][0]["mseed"]["path"]))
    subset = table.loc[[237, 238]].sort_index(ascending=False)

    geocsv.associate(waveform, [subset])

    attached = waveform.stats.geocsv
    assert (attached.source_index, attached.source_line) == (237, 252)
    segment, = attached.association.coverage_segments
    assert (segment.source_index, segment.source_line) == (237, 252)


@pytest.mark.parametrize("allow_trimmed_or_merged", [False, True])
def test_missing_req_start_blocks_association_of_matching_det(allow_trimmed_or_merged):
    tables = geocsv.read(PRODUCER_FIXTURES / "P0006.csv")
    tables[0].loc[238, "derived_time"] = pd.NaT
    waveform, = obspy.read(str(FIXTURE / MANIFEST["originals"][0]["mseed"]["path"]))
    before = waveform.copy()

    with pytest.raises(ValueError, match=r"'source_index': 238, 'source_line': 253.*derived_time"):
        geocsv.associate(waveform, tables, allow_trimmed_or_merged=allow_trimmed_or_merged)

    assert waveform.stats == before.stats
    np.testing.assert_array_equal(waveform.data, before.data)


@pytest.mark.parametrize("source_code,trace_code", [("40", "40"), ("  ", "")])
def test_associate_preserves_literal_location_codes_from_parsed_payload(source_code, trace_code):
    lines = (PRODUCER_FIXTURES / "P0006.csv").read_text().splitlines(keepends=True)
    header = next(i for i, line in enumerate(lines) if not line.startswith("#"))
    fields = next(csv.reader([lines[header]]))
    record = next(item for item in csv.DictReader(lines[header:]) if item["record_type"] == "waveform")
    record.update(location=source_code, channel="MDH", sample_rate="2.5", sample_count="4")
    contents = io.StringIO(newline="")
    contents.writelines(lines[:header + 1])
    csv.DictWriter(contents, fields, quoting=csv.QUOTE_ALL, lineterminator="\n").writerow(record)
    tables = geocsv.read(contents.getvalue().encode())
    trace = obspy.Trace(np.arange(4, dtype=np.int32), header={
        "network": record["network"], "station": record["station"], "location": trace_code,
        "channel": "MDH", "starttime": obspy.UTCDateTime(record["derived_time"]),
        "sampling_rate": 2.5,
    })
    geocsv.associate(trace, tables, create_sac_header=True)
    assert trace.stats.geocsv.location == source_code
    assert trace.stats.geocsv.record_type == "waveform"
    assert trace.stats.geocsv.source_index == 0
    assert "source_filename" not in trace.stats.geocsv
    assert pd.isna(trace.stats.geocsv.measured_clock_error)
    assert pd.isna(trace.stats.geocsv.measured_hdop)
    assert pd.isna(trace.stats.geocsv.measured_vdop)
    assert set(trace.stats.coordinates) == {"latitude", "longitude"}
    assert "stel" not in trace.stats.sac
