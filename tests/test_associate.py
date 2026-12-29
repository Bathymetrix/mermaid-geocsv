"""Original-segment matching and association attachments."""

from copy import deepcopy
from decimal import Decimal

import numpy as np
import obspy
import pandas as pd
import pytest

from associate_examples import SYNTHETIC_SOURCE, TIMES, tables, trace
from mermaid import geocsv
from mermaid.geocsv import associate


def test_complete_projection_and_source_snapshot(tables):
    tr = trace()
    before = deepcopy(tr.stats)
    assert 'coordinates' not in tr.stats.defaults
    assert associate(tr, tables) is None
    assert dict(tr.stats.coordinates) == {'latitude': 10., 'longitude': 20.}
    assert tr.stats.geocsv.source_index == 1  # GPS records are ineligible.
    assert tr.stats.geocsv.derived_time.value == tr.stats.starttime.ns
    assert all(tr.stats[key] == value for key, value in before.items())
    tables[0].loc[1, 'estimated_latitude'] = 80
    assert tr.stats.geocsv.estimated_latitude == 10


@pytest.mark.parametrize('argument, message', [
    (lambda tables: tables[0], r'wrap a single table as \[table\]'),
    (lambda tables: [tables[0], 'metadata.csv'], r'tables\[1\].*DataFrame.*got str'),
    (lambda tables: None, r'tables.*DataFrames.*got NoneType'),
])
def test_invalid_tables_argument_explains_expected_input(tables, argument, message):
    tr = trace()
    before = tr.copy()
    with pytest.raises(TypeError, match=message):
        associate(tr, argument(tables))
    assert tr.stats == before.stats
    np.testing.assert_array_equal(tr.data, before.data)


@pytest.mark.parametrize('station', ['SYN03', 'SYN04', 'SYN05'])
def test_incomplete_pair_fails(station, tables):
    tr = trace(station)
    before = deepcopy(tr.stats)
    with pytest.raises(ValueError, match='requires both estimated_latitude and estimated_longitude'):
        associate(tr, tables)
    assert tr.stats == before


def test_missing_pair_does_not_partially_modify_stream(tables):
    st = obspy.Stream([trace(), trace('SYN03')])
    before = [deepcopy(tr.stats) for tr in st]
    with pytest.raises(ValueError, match='requires both'):
        associate(st, tables)
    assert [tr.stats for tr in st] == before


@pytest.mark.parametrize('key,value', [
    ('geocsv', {}), ('geocsv', None),
    ('coordinates', {}),
    ('coordinates', {'latitude': 10., 'longitude': 20.}),
    ('coordinates', {'latitude': -80.}),
])
def test_existing_destinations_fail_without_mutation(key, value, tables):
    tr = trace()
    tr.stats[key] = value
    before = deepcopy(tr.stats)
    with pytest.raises(ValueError, match=f'stats.{key} already exists'):
        associate(tr, tables)
    assert tr.stats == before


def test_later_trace_destination_conflict_leaves_batch_unchanged(tables):
    st = obspy.Stream([trace(), trace('SYN02')])
    st[1].stats.coordinates = {}
    before = [deepcopy(tr.stats) for tr in st]
    with pytest.raises(ValueError, match='stats.coordinates already exists'):
        associate(st, tables)
    assert [tr.stats for tr in st] == before


def test_core_stats_and_processing_history_are_preserved(tables):
    tr = trace()
    tr.stats.calib = 2.5
    tr.stats.processing = ['existing upstream operation']
    before = deepcopy(tr.stats)
    associate(tr, tables)
    for key, value in before.items():
        assert tr.stats[key] == value
    assert set(tr.stats.defaults) == {
        'network', 'station', 'location', 'channel', 'starttime', 'endtime',
        'sampling_rate', 'delta', 'npts', 'calib'}
    assert 'processing' not in trace().stats
    assert 'processing' not in tr.stats.defaults


def test_sncl_mismatch_is_not_repaired_from_geocsv(tables):
    tr = trace()
    tr.stats.location = '20'
    before = deepcopy(tr.stats)
    with pytest.raises(ValueError, match='no match'):
        associate(tr, tables)
    assert tr.stats == before


@pytest.mark.parametrize('location', ['  ', '"  "'])
@pytest.mark.parametrize('allow_clipped_or_combined', [False, True])
def test_known_empty_location_associates_exactly(tmp_path, location, allow_clipped_or_combined):
    source = tmp_path / 'empty_location.csv'
    source.write_text(SYNTHETIC_SOURCE.read_text().replace(',00,BDH,', f',{location},BDH,'))
    tables = geocsv.read(source)
    tables[0] = tables[0].loc[[0, 1, 7]].copy()
    assert tables[0].loc[1, 'location'] == '  '
    tr = trace()
    tr.stats.location = ''
    if allow_clipped_or_combined:
        tr.data = np.arange(10, dtype=np.float32)
    before = tr.copy()
    associate(tr, tables, allow_clipped_or_combined=allow_clipped_or_combined)
    assert tr.stats.geocsv.location == '  '
    assert tr.stats.geocsv.source_index == 1
    assert tr.stats.geocsv.association.type == ('anchor_segment' if allow_clipped_or_combined else 'single_segment')
    assert all(tr.stats[key] == value for key, value in before.stats.items())
    np.testing.assert_array_equal(tr.data, before.data)

    tr = trace()  # Populated location is not a match for a known empty code.
    with pytest.raises(ValueError, match='no match'):
        associate(tr, tables)
    assert 'geocsv' not in tr.stats


@pytest.mark.parametrize('field', ['network', 'station', 'channel', 'location'])
def test_missing_source_identity_fails_preflight_without_mutation(tables, field):
    tables[0].loc[1, field] = pd.NA
    tr = trace()
    if field == 'location':
        tr.stats.location = ''
    before = tr.copy()
    with pytest.raises(ValueError, match=f'invalid event identity fields.*{field}') as exc:
        associate(tr, tables)
    assert str(SYNTHETIC_SOURCE.resolve()) in str(exc.value)
    assert 'dataset 0' in str(exc.value) and 'rows [1]' in str(exc.value)
    assert 'source lines [12]' in str(exc.value)
    assert tr.stats == before.stats
    np.testing.assert_array_equal(tr.data, before.data)


@pytest.mark.parametrize('field', ['network', 'station', 'channel'])
def test_empty_source_and_waveform_required_codes_are_rejected(tables, field):
    tables[0].loc[1, field] = ''
    tr = trace()
    tr.stats[field.lower()] = ''
    with pytest.raises(ValueError, match=f'invalid event identity fields.*{field}'):
        associate(tr, tables)
    assert 'geocsv' not in tr.stats

    tables[0].loc[1, field] = {'network': 'MH', 'station': 'SYN01', 'channel': 'BDH'}[field]
    with pytest.raises(ValueError, match=f'invalid waveform identity fields.*{field}'):
        associate(tr, tables)
    assert 'geocsv' not in tr.stats


def test_absent_source_location_column_is_not_an_empty_code(tables):
    tr = trace()
    tr.stats.location = ''
    with pytest.raises(ValueError, match='lacks columns.*location'):
        associate(tr, [tables[0].drop(columns='location')])
    assert 'geocsv' not in tr.stats


def test_duplicate_empty_location_rows_fail_source_preflight(tables):
    tables[0]['location'] = '  '
    duplicate = tables[0].loc[[1]].copy()
    duplicate.loc[1, 'data_quality'] = 'D'  # Quality cannot rescue duplicate keys.
    tr = trace('SYN02')  # The ambiguous source record is unrelated to this trace.
    tr.stats.location = ''
    with pytest.raises(ValueError, match='ambiguous duplicate GeoCSV event rows') as exc:
        associate(tr, tables + [duplicate])
    assert "('MH', 'SYN01', '', 'BDH')" in str(exc.value)
    assert '(source, dataset, source_index)' in str(exc.value)
    assert 'geocsv' not in tr.stats


def test_same_identity_and_time_with_different_counts_can_be_unique(tables):
    tables[0].loc[7, 'derived_time'] = tables[0].loc[1, 'derived_time']
    tr = trace()
    associate(tr, tables)
    assert tr.stats.geocsv.source_index == 1
    tr = trace()
    tr.data = np.arange(6, dtype=np.float32)
    associate(tr, tables)
    assert tr.stats.geocsv.source_index == 7


def test_all_matches_preflight_before_coordinate_projection(tables):
    tables[0].loc[1, 'estimated_latitude'] = pd.NA
    tables[0].loc[8] = tables[0].loc[2]
    tables[0].loc[8, 'derived_time'] += pd.Timedelta(nanoseconds=1)
    stream = obspy.Stream([trace(), trace('SYN02')])
    before = [tr.copy() for tr in stream]
    with pytest.raises(ValueError, match=r'ambiguous \(2 matches\)'):
        associate(stream, tables)
    for tr, original in zip(stream, before):
        assert tr.stats == original.stats
        np.testing.assert_array_equal(tr.data, original.data)


def test_multiple_traces_and_quality_preservation(tables):
    st = obspy.Stream([trace(), trace('SYN02')])
    st[0].stats.mseed = {'dataquality': 'D'}
    associate(st, tables)
    assert st[0].stats.mseed.dataquality == 'D'
    assert st[0].stats.geocsv.data_quality == 'Q'
    assert st[1].stats.geocsv.data_quality == 'D'


def test_missing_quality_remains_source_missingness(tables):
    tables[0].loc[1, 'data_quality'] = pd.NA
    tr = trace()
    tr.stats.mseed = {'dataquality': 'Q'}
    associate(tr, tables)
    assert pd.isna(tr.stats.geocsv.data_quality)
    assert tr.stats.mseed.dataquality == 'Q'


def test_known_empty_location_on_independently_read_miniseed(tmp_path):
    source = tmp_path / 'empty_location.csv'
    source.write_text(SYNTHETIC_SOURCE.read_text().replace(',00,BDH,', ',"  ",BDH,'))
    tables = geocsv.read(source)
    original = trace()
    original.stats.location = ''
    waveform = tmp_path / 'empty_location.mseed'
    original.write(str(waveform), format='MSEED', reclen=512)
    tr, = obspy.read(str(waveform))
    before = tr.copy()
    assert tr.stats.location == ''

    associate(tr, tables)

    assert tr.stats.geocsv.location == '  '
    assert tr.stats.geocsv.source_index == 1
    assert all(tr.stats[key] == value for key, value in before.stats.items())
    np.testing.assert_array_equal(tr.data, before.data)


def test_ambiguous_and_absent_matches(tables):
    tr = trace()
    with pytest.raises(ValueError, match='ambiguous'):
        associate(tr, tables + tables)
    assert 'geocsv' not in tr.stats
    tr.stats.location = '99'
    with pytest.raises(ValueError, match='no match'):
        associate(tr, tables)


@pytest.mark.parametrize('field,value', [
    pytest.param('derived_time', pd.NaT, id='missing-start'),
    pytest.param('derived_time', pd.Timestamp('2025-01-01'), id='naive-start'),
    pytest.param('derived_time', 'bad time', id='malformed-start'),
    pytest.param('sample_count', pd.NA, id='missing-count'),
    pytest.param('sample_count', 0, id='zero-count'),
    pytest.param('sample_count', 2.5, id='fractional-count'),
    pytest.param('sample_count', True, id='boolean-count'),
    pytest.param('sample_rate', pd.NA, id='missing-rate'),
    pytest.param('sample_rate', 0, id='zero-rate'),
    pytest.param('sample_rate', np.inf, id='infinite-rate'),
])
def test_invalid_matching_key_in_unrelated_row_fails_preflight(tables, field, value):
    table = tables[0]
    table[field] = table[field].astype(object)
    table.loc[2, field] = value  # SYN02 is unrelated to both supplied traces.
    stream = obspy.Stream([trace(), trace('SYN06')])
    before = stream.copy()

    with pytest.raises(ValueError, match=f'invalid waveform matching key.*{field}') as exc:
        associate(stream, tables)

    message = str(exc.value)
    assert str(SYNTHETIC_SOURCE.resolve()) in message
    assert "'dataset': 0, 'source_index': 2, 'source_line': 13" in message
    for tr, original in zip(stream, before):
        assert tr.stats == original.stats
        np.testing.assert_array_equal(tr.data, original.data)


@pytest.mark.parametrize('kind', ['rate', 'count'])
def test_waveform_mismatch_fails(tables, kind):
    tr = trace()
    if kind == 'rate':
        tr.stats.sampling_rate = 21
    else:
        tr.data = np.arange(5, dtype=np.float32)
    with pytest.raises(ValueError, match='no match'):
        associate(tr, tables)


def test_empty_waveform_leaves_entire_stream_unchanged(tables):
    first, empty = trace('SYN02'), trace()
    empty.data = np.array([], dtype=np.float32)
    stream = obspy.Stream([first, empty])
    with pytest.raises(ValueError, match='nonempty loaded samples'):
        associate(stream, tables)
    assert all('geocsv' not in item.stats for item in stream)
    assert all('coordinates' not in item.stats for item in stream)


@pytest.mark.parametrize('station', ['SYN01', 'SYN02'])
@pytest.mark.parametrize('offset_ns', [-1_000_001, -1_000_000, 1_000_000, 1_000_001])
def test_default_time_tolerance_is_fixed_and_inclusive(tables, station, offset_ns):
    tr = trace(station)
    source_ns = tr.stats.starttime.ns
    tr.stats.starttime = obspy.UTCDateTime(ns=source_ns + offset_ns)
    if abs(offset_ns) <= 1_000_000:
        associate(tr, tables)
        assert tr.stats.geocsv.derived_time.value == source_ns
        assert tr.stats.starttime.ns == source_ns + offset_ns
    else:
        with pytest.raises(ValueError, match='no match'):
            associate(tr, tables)
        assert 'geocsv' not in tr.stats


def test_explicit_time_tolerance_overrides_default(tables):
    tr = trace()
    tr.stats.starttime = obspy.UTCDateTime(ns=tr.stats.starttime.ns + 800)
    associate(tr, tables, time_tolerance_seconds=0.000001)
    tr = trace()
    tr.stats.starttime = obspy.UTCDateTime(ns=tr.stats.starttime.ns + 1)
    with pytest.raises(ValueError, match='no match'):
        associate(tr, tables, time_tolerance_seconds=0)


def test_fractional_nanosecond_tolerance_is_not_rounded_up(tables):
    tolerance = Decimal('0.0000000019')
    tr = trace()
    start_ns = tr.stats.starttime.ns
    tr.stats.starttime = obspy.UTCDateTime(ns=start_ns + 1)
    associate(tr, tables, time_tolerance_seconds=tolerance)
    assert tr.stats.geocsv.association.waveform_start_offset_seconds == 1e-9

    tr = trace()
    tr.stats.starttime = obspy.UTCDateTime(ns=start_ns + 2)
    with pytest.raises(ValueError, match='no match'):
        associate(tr, tables, time_tolerance_seconds=tolerance)


@pytest.mark.parametrize('year', ['1600', '2300'])
def test_associate_matches_epochs_outside_pandas_nanosecond_range(year):
    stamp = f'{year}-01-01T00:00:00.123456Z'
    content = SYNTHETIC_SOURCE.read_bytes().replace(
        b'2025-01-01T00:00:00.123456Z', stamp.encode())
    tables = geocsv.read(content, output_timezone='Pacific/Honolulu')
    tr = trace()
    tr.stats.starttime = obspy.UTCDateTime(stamp)
    start_ns = tr.stats.starttime.ns

    associate(tr, tables, time_tolerance_seconds=0)

    attached = tr.stats.geocsv
    assert attached.source_index == 1
    assert attached.association.waveform_start_offset_seconds == 0
    assert attached.association.max_sample_grid_offset.seconds == 0
    source, = attached.association.coverage_segments
    assert source.starttime.ns == start_ns
    assert source.endtime.ns == start_ns + 150_000_000


def test_writer_rounding_boundary_preserves_both_input_times(tables):
    tr = trace('SYN06')
    original_ns = pd.Timestamp('2025-01-01T00:00:00Z').value + 999_600
    tr.stats.starttime = obspy.UTCDateTime(ns=original_ns)
    associate(tr, tables)
    assert tr.stats.starttime.ns == original_ns
    assert tr.stats.geocsv.derived_time.value == pd.Timestamp(TIMES['SYN06']).value


@pytest.mark.parametrize('tolerance', [None, -1, float('inf'), float('nan'), 'invalid'])
def test_bad_tolerance_fails(tables, tolerance):
    with pytest.raises(ValueError, match='finite, nonnegative'):
        associate(trace(), tables, time_tolerance_seconds=tolerance)


@pytest.mark.parametrize('direction', [-1, 1])
@pytest.mark.parametrize('position', ['inside', 'endpoint', 'outside'])
def test_rate_tolerance_uses_inclusive_representable_endpoints(tables, direction, position):
    source_rate = 20.0 + direction * 0.00001
    if position == 'inside':
        source_rate = np.nextafter(source_rate, 20.0)
    elif position == 'outside':
        source_rate = np.nextafter(source_rate, direction * np.inf)
    tables[0].loc[1, 'sample_rate'] = source_rate
    tr = trace()
    if position == 'outside':
        with pytest.raises(ValueError, match='no match'):
            associate(tr, tables)
        assert 'geocsv' not in tr.stats
    else:
        associate(tr, tables)
        assert tr.stats.geocsv.sample_rate == source_rate
    assert tr.stats.sampling_rate == 20.0
    assert tables[0].loc[1, 'sample_rate'] == source_rate


def indexed_tables():
    table, = geocsv.read(SYNTHETIC_SOURCE.with_name('indexed.csv'))
    table.loc[0, 'derived_time'] += pd.Timedelta(nanoseconds=1)
    table.loc[3, 'derived_time'] += pd.Timedelta(nanoseconds=999)
    table.loc[5, 'station'] = 'SYN02'
    return [table]


def test_associate_selects_expected_record_from_unsorted_table():
    tables = indexed_tables()
    tr = trace()
    tr.stats.starttime = obspy.UTCDateTime(ns=1735689600000100000)

    associate(tr, tables, time_tolerance_seconds=0.0001)

    # The wider default correctly exposes three eligible rows in this toy table.
    trace_with_default = trace()
    trace_with_default.stats.starttime = obspy.UTCDateTime(ns=1735689600000100000)
    with pytest.raises(ValueError, match=r'ambiguous \(3 matches\)'):
        associate(trace_with_default, tables)
    assert 'geocsv' not in trace_with_default.stats

    # Expected from the invented input, independently of the returned selection.
    assert tr.stats.geocsv.source_index == 1
    assert tr.stats.coordinates.latitude == 10.0
    assert tr.stats.geocsv.association.waveform_start_offset_seconds == 0.0001


def test_associate_reports_ambiguity_even_with_an_exact_time_match():
    tables = indexed_tables()
    tables[0].loc[4, 'sample_count'] = 4
    tr = trace()
    tr.stats.starttime = obspy.UTCDateTime(ns=1735689600000100000)
    before = tr.copy()

    with pytest.raises(ValueError, match=r'ambiguous \(2 matches\)'):
        associate(tr, tables, time_tolerance_seconds=0.0001)

    assert tr.stats == before.stats
    np.testing.assert_array_equal(tr.data, before.data)


def test_time_matching_does_not_require_source_resolution_metadata(tables):
    from dataclasses import replace
    tables[0].attrs['geocsv'] = replace(tables[0].attrs['geocsv'],
                                       datetime_resolution_ns={})
    tr = trace()
    associate(tr, tables)
    assert tr.stats.geocsv.source_index == 1


@pytest.mark.parametrize('allow_clipped_or_combined', [False, True])
def test_masked_gaps_are_not_contiguous_segments(tables, allow_clipped_or_combined):
    tr = trace()
    tr.data = np.ma.array(np.arange(10, dtype=np.float32), mask=[False] * 5 + [True] + [False] * 4)
    with pytest.raises(ValueError, match='masked gaps'):
        associate(tr, tables, allow_clipped_or_combined=allow_clipped_or_combined)
    assert 'geocsv' not in tr.stats


@pytest.mark.parametrize('column', ['association', 'metadata', 'dataset_index',
                                    'source_index'])
def test_association_columns_are_reserved(tables, column):
    tables[0][column] = 'source value'
    tr = trace()
    before = deepcopy(tr.stats)
    with pytest.raises(ValueError, match=f'collide.*{column}'):
        associate(tr, tables)
    assert tr.stats == before


@pytest.mark.parametrize('column', ['readonly', '_types', 'keys', '__dict__'])
def test_attribdict_columns_fail_before_batch_mutation(tables, column):
    # In-memory extension columns must not alter the attachment container.
    tables[0][column] = 'association'
    source = SYNTHETIC_SOURCE
    original_table = tables[0].copy(deep=True)
    stream = obspy.Stream([trace(), trace('SYN02')])
    original_traces = [tr.copy() for tr in stream]

    with pytest.raises(ValueError, match='collide.*reserved ObsPy AttribDict') as exc:
        associate(stream, tables)

    message = str(exc.value)
    assert repr(column) in message
    assert str(source.resolve()) in message
    assert 'dataset 0' in message
    assert 'attributes or methods' in message
    for tr, original in zip(stream, original_traces):
        assert tr.stats == original.stats
        np.testing.assert_array_equal(tr.data, original.data)
    pd.testing.assert_frame_equal(tables[0], original_table)


def test_nonreserved_extension_column_is_preserved(tables):
    tables[0]['ResearchNote'] = 'independent source value'
    tr = trace()

    associate(tr, tables)

    assert tr.stats.geocsv.ResearchNote == 'independent source value'
    assert tr.stats.geocsv['ResearchNote'] == 'independent source value'


@pytest.mark.parametrize('allow_clipped_or_combined', [False, True])
def test_batch_starttime_differences_are_signed_and_independent(tables, allow_clipped_or_combined):
    offsets_ns = [1, -1, 0]  # Deliberately unsorted. All match the same source record.
    st = obspy.Stream()
    source_time = pd.Timestamp(TIMES['SYN01'])
    for offset_ns in offsets_ns:
        tr = trace()
        if allow_clipped_or_combined:
            tr.data = np.arange(10, dtype=np.float32)
        tr.stats.starttime = obspy.UTCDateTime(ns=source_time.value + offset_ns)
        st.append(tr)
    before = [deepcopy(tr.stats) for tr in st]

    associate(st, tables, allow_clipped_or_combined=allow_clipped_or_combined)

    for tr, offset_ns, original in zip(st, offsets_ns, before):
        assert tr.stats.geocsv.association.waveform_start_offset_seconds == offset_ns / 1_000_000_000
        assert tr.stats.geocsv.derived_time == source_time
        assert tr.stats.geocsv.source_index == 1
        assert tr.stats.geocsv.association.type == ('anchor_segment' if allow_clipped_or_combined else 'single_segment')
        assert all(tr.stats[key] == value for key, value in original.items())
    assert len({id(tr.stats.geocsv) for tr in st}) == len(st)


def test_single_segment_report_is_complete_and_independent(tables):
    first, second = trace(), trace()
    associate(obspy.Stream([first, second]), tables)
    report = first.stats.geocsv.association
    assert set(report) == {
        'type', 'waveform', 'coverage_segments', 'waveform_start_offset_seconds',
        'max_sample_grid_offset', 'max_sample_rate_difference'}
    assert report.type == 'single_segment'
    assert dict(report.waveform) == {
        'network': 'MH', 'station': 'SYN01', 'location': '00', 'channel': 'BDH',
        'starttime': first.stats.starttime, 'endtime': first.stats.endtime,
        'sampling_rate_hz': 20., 'sample_count': 4}
    assert report.waveform.starttime is not first.stats.starttime
    assert report.waveform.endtime is not first.stats.endtime
    segment, = report.coverage_segments
    assert dict(segment) == {
        **dict(report.waveform), 'dataset_index': 0, 'source_index': 1,
        'source_line': 12, 'waveform_sample_start': 0, 'waveform_sample_stop': 4}
    assert dict(report.max_sample_grid_offset) == {
        'seconds': 0., 'dataset_index': 0, 'source_index': 1,
        'source_line': 12, 'waveform_sample_index': 0}
    assert dict(report.max_sample_rate_difference) == {
        'hz': 0., 'dataset_index': 0, 'source_index': 1,
        'source_line': 12}
    other = second.stats.geocsv.association
    assert report is not other
    for key in ('waveform', 'max_sample_grid_offset', 'max_sample_rate_difference'):
        assert report[key] is not other[key]
    assert segment is not other.coverage_segments[0]
    segment.station = 'CHANGED'
    report.waveform.station = 'CHANGED'
    assert second.stats.geocsv.association.coverage_segments[0].station == 'SYN01'
    assert second.stats.geocsv.association.waveform.station == 'SYN01'
    first.stats.starttime += 1
    tables[0].loc[1, 'sample_count'] = 99
    assert report.waveform.starttime.ns == pd.Timestamp(TIMES['SYN01']).value
    assert report.waveform.sample_count == segment.sample_count == 4
