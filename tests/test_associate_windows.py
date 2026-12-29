"""Containing anchors and grid coverage for clipped or combined windows."""

from copy import deepcopy

import numpy as np
import obspy
import pandas as pd
import pytest

from associate_examples import SYNTHETIC_SOURCE, TIMES, tables, trace
from mermaid import geocsv
from mermaid.geocsv import associate


@pytest.mark.parametrize('value', ['False', 'True', 0, 1, None])
def test_first_segment_permission_requires_a_boolean(tables, value):
    tr = trace()
    tr.data = np.arange(10, dtype=np.float32)
    with pytest.raises(TypeError, match='allow_clipped_or_combined must be a bool'):
        associate(tr, tables, allow_clipped_or_combined=value)
    assert 'geocsv' not in tr.stats


@pytest.mark.parametrize('allow_clipped_or_combined', [False, True])
def test_standard_match_label_with_or_without_first_segment_permission(tables, allow_clipped_or_combined):
    tr = trace()
    tr.stats.mseed = {'dataquality': 'M'}
    associate(tr, tables, allow_clipped_or_combined=allow_clipped_or_combined)
    assert tr.stats.geocsv.association.type == 'single_segment'
    assert tr.stats.mseed.dataquality == 'M'


def test_first_segment_requires_opt_in_and_preserves_anchor_and_waveform(tables):
    tr = trace()
    tr.data = np.arange(10, dtype=np.float32)
    tr.stats.mseed = {'dataquality': 'M'}
    before = tr.copy()
    with pytest.raises(ValueError, match='sample_count=4 differs from npts=10') as exc:
        associate(tr, tables)
    assert 'MH.SYN01.00.BDH' in str(exc.value)
    assert str(SYNTHETIC_SOURCE.resolve()) in str(exc.value)
    assert "'source_index': 1" in str(exc.value)
    assert tr.stats == before.stats
    associate(tr, tables, allow_clipped_or_combined=True)
    assert tr.stats.geocsv.association.type == 'anchor_segment'
    assert tr.stats.geocsv.sample_count == 4
    assert tr.stats.geocsv.data_quality == 'Q'
    assert tr.stats.geocsv.source_index == 1
    assert dict(tr.stats.coordinates) == {'latitude': 10., 'longitude': 20.}
    assert all(tr.stats[key] == value for key, value in before.stats.items())
    np.testing.assert_array_equal(tr.data, before.data)


@pytest.mark.parametrize('start_sample,count,anchor_index', [
    (0, 2, 1), (0, 9, 1), (1, 2, 1), (2, 5, 1), (2, 8, 1), (4, 3, 7), (9, 1, 7),
])
def test_clipped_windows_require_containing_anchor_and_complete_coverage(
        tables, start_sample, count, anchor_index):
    tr = trace()
    tr.stats.starttime = obspy.UTCDateTime(ns=tr.stats.starttime.ns + start_sample * 50_000_000)
    tr.data = np.arange(start_sample, start_sample + count, dtype=np.float32)
    before = tr.copy()
    with pytest.raises(ValueError, match='no match'):
        associate(tr, tables)
    associate(tr, tables, allow_clipped_or_combined=True, time_tolerance_seconds=0)
    assert tr.stats.geocsv.association.type == 'anchor_segment'
    assert tr.stats.geocsv.source_index == anchor_index
    assert tr.stats.geocsv.sample_count == tables[0].loc[anchor_index, 'sample_count']
    assert tr.stats.geocsv.association.waveform.sample_count == count
    assert tr.stats.coordinates.latitude == tables[0].loc[anchor_index, 'estimated_latitude']
    assert tr.stats == {**before.stats, 'geocsv': tr.stats.geocsv,
                        'coordinates': tr.stats.coordinates}
    np.testing.assert_array_equal(tr.data, before.data)


@pytest.mark.parametrize('offset_ns', [150_000_001, 175_000_000, 450_000_001])
def test_nearest_prior_row_is_not_a_containing_anchor(tables, offset_ns):
    tr = trace()
    tr.stats.starttime = obspy.UTCDateTime(ns=tr.stats.starttime.ns + offset_ns)
    tr.data = np.arange(1, dtype=np.float32)
    with pytest.raises(ValueError, match='no match'):
        associate(tr, tables, allow_clipped_or_combined=True, time_tolerance_seconds=0)
    assert 'geocsv' not in tr.stats


def test_earlier_containing_row_wins_over_a_nearer_row_that_already_ended(tables):
    tables[0].loc[1, 'sample_count'] = 20
    tables[0].loc[7, 'sample_count'] = 2
    tr = trace()
    tr.stats.starttime += 0.4
    tr.data = np.arange(2, dtype=np.float32)
    associate(tr, tables, allow_clipped_or_combined=True, time_tolerance_seconds=0)
    assert tr.stats.geocsv.source_index == 1
    assert tr.stats.geocsv.sample_count == 20
    assert tr.stats.coordinates.latitude == 10


def test_containment_accepts_nearest_sample_start_with_exact_time_tolerance(tables):
    tr = trace()
    tr.stats.starttime = obspy.UTCDateTime(ns=tr.stats.starttime.ns + 50_100_001)
    tr.data = np.arange(2, dtype=np.float32)
    original = tr.copy()
    associate(tr, tables, allow_clipped_or_combined=True, time_tolerance_seconds=0)
    assert tr.stats.geocsv.association.type == 'anchor_segment'
    assert tr.stats.geocsv.association.max_sample_grid_offset.seconds == 0.000100001
    assert tr.stats.starttime.ns == original.stats.starttime.ns
    np.testing.assert_array_equal(tr.data, original.data)


def test_containing_anchor_ambiguity_lists_all_affected_traces_and_source_lines():
    # Exact source-start/count agreement must not select one of two containing
    # anchors when the caller explicitly requests the containing-segment policy.
    content = SYNTHETIC_SOURCE.read_bytes().replace(b'.323456Z', b'.223456Z')
    tables = geocsv.read(content)
    tr = trace()
    tr.stats.starttime += 0.1
    tr.data = np.arange(6, dtype=np.float32)  # Exact match to the second record.
    stream = obspy.Stream([tr, tr.copy()])
    before = [item.copy() for item in stream]
    with pytest.raises(ValueError, match='ambiguous .*containing anchor rows') as exc:
        associate(stream, tables, allow_clipped_or_combined=True)
    message = str(exc.value)
    assert 'trace 0 MH.SYN01.00.BDH' in message
    assert 'trace 1 MH.SYN01.00.BDH' in message
    assert "'source': '<memory>'" in message
    assert "'source_index': 1, 'source_line': 12" in message
    assert "'source_index': 7, 'source_line': 18" in message
    assert 'fill headers manually' in message
    for item, original in zip(stream, before):
        assert item.stats == original.stats
        np.testing.assert_array_equal(item.data, original.data)


def test_overlapping_source_ranges_count_each_sample_once(tables):
    tables[0].loc[7, 'derived_time'] = pd.Timestamp('2025-01-01T00:00:00.223456789Z')
    first = trace()
    second = first.copy()
    second.stats.starttime += 0.1
    second.data = np.arange(2, 8, dtype=np.float32)
    stream = obspy.Stream([first, second])
    stream.merge(method=1, misalignment_threshold=0)
    tr, = stream
    assert tr.stats.npts == 8
    associate(tr, tables, allow_clipped_or_combined=True)
    report = tr.stats.geocsv.association
    assert [(segment.waveform_sample_start, segment.waveform_sample_stop)
            for segment in report.coverage_segments] == [(0, 4), (2, 8)]
    assert report.type == 'anchor_segment'
    assert tr.stats.geocsv.sample_count == 4  # Anchor remains unchanged.
    assert tr.stats.coordinates.latitude == 10.0
    np.testing.assert_array_equal(tr.data, np.arange(8, dtype=np.float32))


def test_merged_coverage_rejects_ambiguous_grid_alignment(tables):
    tr = trace()
    tr.data = np.arange(10, dtype=np.float32)
    tables[0].loc[7, 'derived_time'] += pd.Timedelta(milliseconds=25)
    with pytest.raises(ValueError, match='exactly halfway.*ambiguous'):
        associate(tr, tables, allow_clipped_or_combined=True, time_tolerance_seconds=0)
    assert 'geocsv' not in tr.stats


def test_exact_merged_alignment_uses_integer_nanosecond_sample_times(tables):
    tables[0].loc[[1, 7], 'sample_rate'] = 3.0
    tables[0].loc[7, 'derived_time'] = (pd.Timestamp(TIMES['SYN01'])
                                    + pd.Timedelta(nanoseconds=1_333_333_333))
    tr = trace()
    tr.stats.sampling_rate = 3.0
    tr.data = np.arange(10, dtype=np.float32)
    associate(tr, tables, allow_clipped_or_combined=True, time_tolerance_seconds=0)
    assert tr.stats.geocsv.association.type == 'anchor_segment'
    assert tr.stats.geocsv.association.waveform_start_offset_seconds == 0


def test_later_merged_count_failure_leaves_entire_batch_unchanged(tables):
    first, second = trace(), trace('SYN02')
    second.data = np.arange(11, dtype=np.float32)
    stream = obspy.Stream([first, second])
    before = [tr.copy() for tr in stream]
    with pytest.raises(ValueError, match=r'requires exactly npts=11.*\[10, 11\)') as exc:
        associate(stream, tables, allow_clipped_or_combined=True)
    assert "Last source range [4, 10)" in str(exc.value)
    assert "'source_index': 8, 'source_line': 19" in str(exc.value)
    for tr, original in zip(stream, before):
        assert tr.stats == original.stats
        np.testing.assert_array_equal(tr.data, original.data)


@pytest.mark.parametrize('problem', ['one_extra', 'gap', 'off_grid',
                                    'overlap_sum', 'rate', 'rate_drift'])
def test_combined_window_requires_gap_free_grid_coverage(tables, problem):
    tr = trace()
    tr.data = np.arange(10, dtype=np.float32)
    if problem == 'one_extra':
        tr.data = np.arange(11, dtype=np.float32)
    elif problem == 'gap':
        tables[0].loc[7, 'derived_time'] += pd.Timedelta(milliseconds=50)
        tr.data = np.arange(11, dtype=np.float32)
    elif problem == 'off_grid':
        tables[0].loc[7, 'derived_time'] += pd.Timedelta(milliseconds=25)
    elif problem == 'overlap_sum':
        tables[0].loc[7, 'derived_time'] -= pd.Timedelta(milliseconds=100)
        # The sum is 4 + 6 = 10, but the union contains only 8 samples.
    elif problem == 'rate':
        tables[0].loc[7, 'sample_rate'] = 21
    elif problem == 'rate_drift':
        # Within 0.00001 Hz, but a long 1 Hz range drifts by more than half a sample.
        tr.stats.sampling_rate = 1.
        tables[0].loc[1, 'sample_rate'] = 1.
        tables[0].loc[7, 'sample_rate'] = 0.999991
        tables[0].loc[7, 'derived_time'] = pd.Timestamp(TIMES['SYN01']) + pd.Timedelta(seconds=4)
        tables[0].loc[7, 'sample_count'] = 60000
        tr.data = np.arange(60004, dtype=np.float32)
    before = tr.copy()
    with pytest.raises(ValueError, match='source coverage') as exc:
        associate(tr, tables, allow_clipped_or_combined=True)
    if problem == 'gap':
        message = str(exc.value)
        assert message.count(tr.id) == 1
        assert 'missing waveform range [4, 5)' in message
        assert 'Previous source range [0, 4)' in message
        assert "'source_index': 1, 'source_line': 12" in message
        assert 'Next source range [5, 11)' in message
        assert "'source_index': 7, 'source_line': 18" in message
    assert tr.stats == before.stats
    np.testing.assert_array_equal(tr.data, before.data)


@pytest.mark.parametrize('offset_ns', [-100_000, 100_000])
def test_combined_window_accepts_small_grid_offsets(tables, offset_ns):
    tables[0].loc[7, 'derived_time'] += pd.Timedelta(nanoseconds=offset_ns)
    tr = trace()
    tr.data = np.arange(10, dtype=np.float32)
    associate(tr, tables, allow_clipped_or_combined=True)
    assert tr.stats.geocsv.association.type == 'anchor_segment'


@pytest.mark.parametrize('problem', ['rate', 'time', 'sncl', 'ambiguous',
                                    'missing_coordinates', 'missing_count'])
def test_first_segment_permission_does_not_bypass_other_requirements(tables, problem):
    tr = trace()
    tr.data = np.arange(10, dtype=np.float32)
    if problem == 'rate':
        tr.stats.sampling_rate = 21
    elif problem == 'time':
        tr.stats.starttime += 1
    elif problem == 'sncl':
        tr.stats.location = '99'
    elif problem == 'ambiguous':
        tables = tables + tables
    elif problem == 'missing_coordinates':
        tables[0].loc[1, 'estimated_longitude'] = pd.NA
    elif problem == 'missing_count':
        tables[0].loc[1, 'sample_count'] = pd.NA
    before = tr.copy()
    with pytest.raises(ValueError):
        associate(tr, tables, allow_clipped_or_combined=True)
    assert tr.stats == before.stats
    np.testing.assert_array_equal(tr.data, before.data)


def test_mixed_batch_labels_and_failure_atomicity(tables):
    first, second = trace(), trace('SYN02')
    second.data = np.arange(10, dtype=np.float32)
    bad = trace('SYN03')
    st = obspy.Stream([first, second, bad])
    before = [deepcopy(tr.stats) for tr in st]
    with pytest.raises(ValueError, match='requires both'):
        associate(st, tables, allow_clipped_or_combined=True)
    assert [tr.stats for tr in st] == before
    associate(obspy.Stream([first, second]), tables, allow_clipped_or_combined=True)
    assert first.stats.geocsv.association.type == 'single_segment'
    assert second.stats.geocsv.association.type == 'anchor_segment'
    assert first.stats.geocsv is not second.stats.geocsv


def test_anchor_report_retains_original_segments_and_clipped_ranges(tables):
    # Start inside the first source segment; clip the second at the output end.
    tables[0].loc[7, 'derived_time'] += pd.Timedelta(nanoseconds=50_000)
    tables[0].loc[7, 'sample_rate'] = 20.000001
    tr = trace()
    tr.stats.starttime += 0.05
    tr.data = np.arange(6, dtype=np.float32)
    associate(tr, tables, allow_clipped_or_combined=True)
    report = tr.stats.geocsv.association
    assert report.type == 'anchor_segment'
    assert report.waveform_start_offset_seconds == 0.05
    first, second = report.coverage_segments
    assert (first.source_index, first.source_line) == (1, 12)
    assert (second.source_index, second.source_line) == (7, 18)
    assert (first.waveform_sample_start, first.waveform_sample_stop) == (0, 3)
    assert (second.waveform_sample_start, second.waveform_sample_stop) == (3, 6)
    assert first.sample_count == 4 and second.sample_count == 6
    assert first.starttime.ns == pd.Timestamp(TIMES['SYN01']).value
    assert first.endtime.ns == first.starttime.ns + 150_000_000
    assert second.endtime.ns > tr.stats.endtime.ns
    assert dict(report.max_sample_grid_offset) == {
        'seconds': 0.00005, 'dataset_index': 0, 'source_index': 7,
        'source_line': 18, 'waveform_sample_index': 3}
    assert report.max_sample_rate_difference.hz == abs(20.000001 - 20.)
    assert report.max_sample_rate_difference.source_index == 7
    assert report.max_sample_rate_difference.source_line == 18


@pytest.mark.parametrize('rate', [20., 40.])
@pytest.mark.parametrize('boundary_offset_ns', [-1, 0, 1])
def test_half_sample_placement_boundary(tables, rate, boundary_offset_ns):
    tr = trace()
    tr.stats.sampling_rate = rate
    tr.data = np.arange(10, dtype=np.float32)
    tables[0].loc[[1, 7], 'sample_rate'] = rate
    interval_ns = int(1_000_000_000 / rate)
    tables[0].loc[7, 'derived_time'] = (
        pd.Timestamp(TIMES['SYN01'])
        + pd.Timedelta(nanoseconds=4 * interval_ns + interval_ns // 2 + boundary_offset_ns))
    original = tr.copy()
    if boundary_offset_ns < 0:
        associate(tr, tables, allow_clipped_or_combined=True, time_tolerance_seconds=0)
        report = tr.stats.geocsv.association
        assert report.coverage_segments[1].waveform_sample_start == 4
        assert report.max_sample_grid_offset.seconds == (interval_ns // 2 - 1) / 1e9
    else:
        message = 'exactly halfway' if boundary_offset_ns == 0 else 'gap at sample 4'
        with pytest.raises(ValueError, match=message):
            associate(tr, tables, allow_clipped_or_combined=True, time_tolerance_seconds=0)
        assert tr.stats == original.stats
    np.testing.assert_array_equal(tr.data, original.data)


def test_coverage_includes_source_start_just_beyond_waveform_end(tables):
    tr = trace()
    tr.data = np.arange(5, dtype=np.float32)
    tables[0].loc[7, 'derived_time'] += pd.Timedelta(milliseconds=20)
    associate(tr, tables, allow_clipped_or_combined=True, time_tolerance_seconds=0)
    segment = tr.stats.geocsv.association.coverage_segments[1]
    assert segment.starttime > tr.stats.endtime
    assert (segment.waveform_sample_start, segment.waveform_sample_stop) == (4, 5)
    assert tr.stats.geocsv.association.max_sample_grid_offset.seconds == 0.02
