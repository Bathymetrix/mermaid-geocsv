"""Controlled MERMAID profile: structure, typed values and immutable provenance."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from decimal import Decimal
from pathlib import Path
import csv
import hashlib
import io
import json
import re

import pandas as pd
import pytest
from mermaid import geocsv

FIXTURE = Path(__file__).parent / 'fixtures/schema-1.0.0-rc6/example.csv'
ROOT = Path(__file__).parents[1]
PRODUCER_FIXTURES = ROOT / "data/fixtures/schema-1.0.0-rc6"


def payload(edit_records=None, headers=None):
    lines = FIXTURE.read_text().splitlines(keepends=True)
    boundary = next(i for i, line in enumerate(lines) if line.startswith('record_type,'))
    if headers is not None:
        lines[:boundary] = headers(lines[:boundary])
        boundary = next(i for i, line in enumerate(lines) if line.startswith('record_type,'))
    if edit_records is not None:
        records = list(csv.reader(lines[boundary:]))
        edit_records(records)
        stream = io.StringIO(newline='')
        csv.writer(stream, lineterminator='\n').writerows(records)
        return (''.join(lines[:boundary]) + stream.getvalue()).encode()
    return ''.join(lines).encode()


def test_complete_example_types_order_and_provenance(tmp_path):
    source = tmp_path / 'source.csv'
    source.write_bytes(payload())
    table, = geocsv.read(source)
    assert table.shape == (8, 20)
    assert table.columns[0] == 'record_type'
    assert table.columns[8] == 'measured_clock_error'
    assert table.columns[-1] == 'time_correction_applied'
    assert 'source_filename' not in table
    assert table.record_type.dtype == 'string'
    assert table.record_type.tolist() == [
        'gps', 'pressure', 'downcrossing', 'waveform', 'upcrossing', 'gps', 'gps', 'waveform',
    ]
    assert table.index.equals(pd.RangeIndex(8, name='source_index'))
    assert str(table.measured_time.dtype) == 'datetime64[ns, UTC]'
    assert table.sample_count.dtype == 'Int64'
    assert table.measured_pressure.dtype == 'Int64'
    assert table.estimated_pressure.dtype == 'Int64'
    assert all(table[name].dtype == 'Float64' for name in ['measured_latitude', 'estimated_latitude', 'measured_clock_error'])
    assert table.location.loc[3] == '  '
    assert table.location.loc[7] == '01'
    assert pd.isna(table.measured_pressure.loc[7]) and pd.isna(table.measured_clock_error.loc[5])
    assert table.time_correction_applied.loc[3] == -.75
    assert table.time_correction_applied.loc[7] == 1.5
    metadata = table.attrs['geocsv']
    assert metadata.source_path == source.resolve()
    assert metadata.schema_version == '1.0.0-rc6'
    assert metadata.created == '2026-10-29T00:00:00.123456Z'
    assert metadata.field_types['record_type'] == 'string'
    assert metadata.field_units['measured_clock_error'] == 'seconds'
    assert metadata.field_units['measured_pressure'] == 'mbar'
    assert metadata.field_types['measured_pressure'] == 'integer'
    assert metadata.field_types['estimated_pressure'] == 'integer'
    assert dict(metadata.datetime_resolution_ns['measured_time']) == dict.fromkeys([0, 1, 5, 6], 1000)
    assert dict(metadata.datetime_resolution_ns['derived_time']) == dict.fromkeys([2, 3, 4, 7], 1000)
    assert metadata.line_numbers[0] == 11
    assert deepcopy(metadata) is metadata
    with pytest.raises(TypeError):
        metadata.field_types['measured_time'] = 'string'
    with pytest.raises(FrozenInstanceError):
        metadata.created = 'changed'
    converted, = geocsv.read(source, output_timezone='Pacific/Honolulu')
    assert converted.measured_time.loc[0].value == table.measured_time.loc[0].value


@pytest.mark.parametrize('literal', ['nan', 'NA', 'NULL', 'NaT', '01', ' comma,"quote"\n#continuation'])
def test_literal_strings_and_csv_escaping(literal):
    content = payload(edit_records=lambda records: [record.__setitem__(4, literal) for record in records[1:]])
    table, = geocsv.read(content)
    assert table.station.tolist() == [literal] * 8
    assert table.attrs['geocsv'].line_numbers[1] == (13 if '\n' in literal else 12)


@pytest.mark.parametrize('field,value', [
    ('location', ''), ('location', ' '), ('measured_pressure', ''),
    ('measured_pressure', '-1'), ('sample_rate', '0'), ('sample_count', '0'),
    ('sample_count', '1.0'), ('sample_count', '9223372036854775808'),
    ('time_correction_applied', ''), ('estimated_latitude', '91'),
    ('estimated_longitude', '-181'), ('estimated_latitude', 'nan'),
    ('estimated_latitude', 'inf'), ('estimated_latitude', '1e999'),
    ('estimated_latitude', '1e-999'), ('estimated_latitude', ' 1'),
    ('measured_clock_error', '0'), ('data_quality', 'M'), ('record_type', 'unknown'),
])
def test_invalid_waveform_record(field, value):
    with pytest.raises(geocsv.GeoCSVError):
        geocsv.read(payload(edit_records=lambda records: records[4].__setitem__(records[0].index(field), value)))


@pytest.mark.parametrize('stamp', ['2026-01-01T12:00:00Z', '2026-01-01T12:00:00.000Z', '2026-01-01T12:00:00.0000000Z', '2026-01-01T12:00:00.000000', '2026-01-01T12:00:00.000000+00:00', '2026-02-30T12:00:00.000000Z', '2026-01-01T12:00:60.000000Z', '2026-01-01T24:00:00.000000Z'])
def test_invalid_time_spelling(stamp):
    with pytest.raises(geocsv.GeoCSVError):
        geocsv.read(payload(edit_records=lambda records: records[1].__setitem__(1, stamp)))


@pytest.mark.parametrize('key', ['schema', 'dataset', 'created', 'delimiter', 'lineterminator', 'field_type', 'field_unit'])
@pytest.mark.parametrize('operation', ['missing', 'duplicate', 'wrong'])
def test_required_declarations(key, operation):
    def edit(headers):
        selected = next(line for line in headers if line.startswith(f'# {key}:'))
        if operation == 'missing': return [line for line in headers if line != selected]
        if operation == 'duplicate': return headers + [selected]
        return [line.replace(selected, selected.split(': ', 1)[0] + ': unsupported\n') for line in headers]
    with pytest.raises(geocsv.GeoCSVError):
        geocsv.read(payload(headers=edit))


@pytest.mark.parametrize('extra', ['#field_missing: \n', '#field_unknown: x\n'])
def test_unsupported_field_declarations(extra):
    with pytest.raises(geocsv.GeoCSVError):
        geocsv.read(payload(headers=lambda headers: headers + [extra]))


def test_descriptive_comments_and_absence():
    def edit(headers):
        return [line for line in headers if not line.startswith(('# description:', '# producer:'))] + ['#opaque: untouched\n', '#opaque: repeated\n']
    table, = geocsv.read(payload(headers=edit))
    assert [c.raw for c in table.attrs['geocsv'].comments][-2:] == ['#opaque: untouched', '#opaque: repeated']
    assert table.attrs['geocsv'].field_long_names == {}
    assert not any(c.key in {'description', 'producer'} for c in table.attrs['geocsv'].comments)


@pytest.mark.parametrize('field', [3, 4])
def test_mixed_file_identity_rejected(field):
    with pytest.raises(geocsv.GeoCSVError, match='mixed'):
        geocsv.read(payload(edit_records=lambda records: records[1].__setitem__(field, 'other')))


@pytest.mark.parametrize('mutation', [lambda b: b + b'\n', lambda b: b + b'#comment\n', lambda b: b + b'#dataset: GeoCSV\n', lambda b: b[:-1], lambda b: b.replace(b'waveform,', b'unknown,'), lambda b: b.replace(b'record_type,measured_time', b'record_type,start_time'), lambda b: b.replace(b',seconds,degrees_north,', b',meters,degrees_north,')])
def test_invalid_structure(mutation):
    with pytest.raises(geocsv.GeoCSVError):
        geocsv.read(mutation(payload()))


@pytest.mark.parametrize('mutation', [lambda records: records[1].append(''), lambda records: records[1].pop(), lambda records: records[0].append('extra'), lambda records: records[0].reverse()])
def test_exact_width_and_column_order(mutation):
    with pytest.raises(geocsv.GeoCSVError):
        geocsv.read(payload(edit_records=mutation))


def test_crlf_preserves_equal_times_and_quoted_empty_cells():
    content = payload(edit_records=lambda records: records[2].__setitem__(1, records[1][1]))
    content = b''.join(line[:-1] + b'""\n' if line.startswith((b'downcrossing,', b'upcrossing,'))
                       else line for line in content.splitlines(keepends=True))
    content = content.replace(b'\n', b'\r\n')
    assert content.count(b',""\r\n') == 2
    table, = geocsv.read(content)
    assert table.measured_time.loc[0] == table.measured_time.loc[1]
    assert table.index.tolist() == list(range(8))
    assert table.loc[[2, 4], 'time_correction_applied'].isna().all()


@pytest.mark.parametrize('record', [b'"broken\n', b'not"quoted\n', b'"closed" padding\n'])
def test_malformed_quotes(record):
    prefix = payload().split(b'gps,', 1)[0]
    with pytest.raises(geocsv.GeoCSVError):
        geocsv.read(prefix + record)


def test_signed_gauge_measurement_is_preserved_without_changing_depth_rules():
    table, = geocsv.read(payload(edit_records=lambda records: records[2].__setitem__(records[0].index('measured_pressure'), '-1')))
    assert table.loc[1, 'measured_pressure'] == -1
    with pytest.raises(geocsv.GeoCSVError):
        geocsv.read(payload(edit_records=lambda records: records[3].__setitem__(records[0].index('estimated_pressure'), '-1')))


@pytest.mark.parametrize('row,field', [(2, 'measured_pressure'), (3, 'estimated_pressure')])
@pytest.mark.parametrize('value', ['1000.0', '1000.5', '1e3'])
def test_pressure_requires_integer_spelling(row, field, value):
    def edit(records):
        records[row][records[0].index(field)] = value

    with pytest.raises(geocsv.GeoCSVError, match=f"{field}.*base-ten integer"):
        geocsv.read(payload(edit_records=edit))


@pytest.mark.parametrize('year', ['0001', '9999'])
def test_valid_gregorian_epochs_outside_nanosecond_storage_range(year):
    stamp = f'{year}-01-01T12:00:00.123456Z'
    table, = geocsv.read(payload(edit_records=lambda records: [record.__setitem__(1 if record[1] else 2, stamp) for record in records[1:]]))
    assert str(table.measured_time.dtype) == 'datetime64[us, UTC]'
    assert table.measured_time.iloc[0].year == int(year)
    assert table.measured_time.iloc[0].microsecond == 123456


@pytest.mark.parametrize('declaration', [b'unknown schema', b'MERMAID GeoCSV v1.0.0-rc5'])
def test_unsupported_schema_declaration_rejected(declaration):
    with pytest.raises(geocsv.GeoCSVError, match='line 2: unsupported schema') as exc:
        geocsv.read(payload().replace(b'MERMAID GeoCSV v1.0.0-rc6', declaration))
    assert declaration.decode() in str(exc.value)
    assert 'Expected MERMAID GeoCSV v1.0.0-rc6' in str(exc.value)


def test_rc6_requires_record_type_header():
    with pytest.raises(geocsv.GeoCSVError, match='column header differs'):
        geocsv.read(payload().replace(b'\nrecord_type,', b'\ntype,', 1))


def test_header_padding_is_normalized_without_trimming_data_or_raw_comments():
    def padded(headers):
        return [('#\t ' + line[2:].replace(': ', ' \t:  ', 1).rstrip('\n') + ' \t\n') for line in headers]
    table, = geocsv.read(payload(headers=padded))
    metadata = table.attrs['geocsv']
    assert metadata.comments[0].key == 'dataset'
    assert metadata.comments[0].value == 'GeoCSV 2.0'
    assert metadata.comments[0].raw.startswith('#\t dataset \t:')
    assert metadata.comments[0].raw.endswith(' \t')
    assert table.location.loc[3] == '  '
    assert table.location.loc[7] == '01'


def test_field_list_padding_and_unquoted_delimiter():
    content = payload().replace(b'# field_type: ', b'#field_type :  ').replace(b'string,datetime', b' string , datetime ')
    table, = geocsv.read(content)
    assert table.attrs['geocsv'].field_types['measured_time'] == 'datetime'
    with pytest.raises(geocsv.GeoCSVError, match='delimiter'):
        geocsv.read(content.replace(b'# delimiter: ,', b"# delimiter: ','"))
    with pytest.raises(geocsv.GeoCSVError, match='lineterminator'):
        geocsv.read(content.replace(b'# lineterminator: \\n', b"# lineterminator: '\\n'"))


def test_rc6_fixtures_preserve_archived_record_values():
    manifest = json.loads((PRODUCER_FIXTURES / "manifest.json").read_text())
    source_directory = (PRODUCER_FIXTURES / manifest["source_manifest"]).parent
    for entry in [*manifest["files"], manifest["measurement_example"]]:
        archived = (source_directory / entry["path"]).read_bytes()
        assert hashlib.sha256(archived).hexdigest() == entry["source_subset_sha256"]
        current = (PRODUCER_FIXTURES / entry["path"]).read_bytes()
        old_records, new_records = (
            list(csv.DictReader(line for line in content.decode().splitlines() if not line.startswith("#")))
            for content in (archived, current)
        )
        assert len(old_records) == len(new_records)
        for old, new in zip(old_records, new_records):
            for field in ("measured_hdop", "measured_vdop"):
                if old[field]:
                    assert Decimal(old[field]) == Decimal(new[field])
                    old[field] = format(Decimal(old[field]), ".3f")
            assert new == old


def test_read_producer_fixtures_preserves_provenance_and_dtypes():
    manifest = json.loads((PRODUCER_FIXTURES / "manifest.json").read_text())
    for entry in manifest["files"]:
        path = PRODUCER_FIXTURES / entry["path"]
        content = path.read_bytes()
        assert len(content) == entry["size_bytes"]
        assert hashlib.sha256(content).hexdigest() == entry["sha256"]
        table, = geocsv.read(path)
        metadata = table.attrs["geocsv"]
        assert metadata.schema_version == "1.0.0-rc6"
        assert metadata.created == manifest["created"]
        assert table.index.equals(pd.RangeIndex(len(table), name="source_index"))
        for name in ("measured_time", "derived_time"):
            assert str(table[name].dtype) == "datetime64[ns, UTC]"
            assert set(metadata.datetime_resolution_ns[name]) == set(table.index[table[name].notna()])
        assert str(table["sample_count"].dtype) == "Int64"
        assert str(table["measured_pressure"].dtype) == "Int64"
        assert str(table["estimated_pressure"].dtype) == "Int64"
        assert str(table["measured_hdop"].dtype) == "Float64"
        assert str(table["measured_vdop"].dtype) == "Float64"
        assert str(table["measured_clock_error"].dtype) == "Float64"
        assert metadata.field_units["estimated_pressure"] == "mbar"
        waveforms = table.loc[table["record_type"].eq("waveform")]
        assert "00" in set(waveforms.location)
        assert waveforms.measured_time.isna().all()
        assert waveforms.time_correction_applied.notna().all()
    table, = geocsv.read(PRODUCER_FIXTURES / "P0006.csv")
    assert set(table["record_type"]) == {"gps", "pressure", "downcrossing", "upcrossing", "waveform"}
    assert table.loc[table["record_type"].eq("pressure"), "estimated_latitude"].notna().any()
    gps_fixes = table.loc[table["record_type"].eq("gps")]
    log_fixes = gps_fixes.loc[gps_fixes[["measured_hdop", "measured_vdop"]].notna().any(axis=1)]
    assert log_fixes.measured_hdop.notna().any()
    assert log_fixes.measured_vdop.notna().any()
    assert log_fixes.measured_clock_error.isna().all()
    mer_fixes = gps_fixes.loc[gps_fixes.measured_clock_error.notna()]
    assert mer_fixes.measured_clock_error.notna().any()
    assert mer_fixes[["measured_hdop", "measured_vdop"]].isna().all().all()


def test_acquisition_board_reset_preserves_reported_offset():
    entry = json.loads((PRODUCER_FIXTURES / "manifest.json").read_text())["measurement_example"]
    content = (PRODUCER_FIXTURES / entry["path"]).read_bytes()
    assert len(content) == entry["size_bytes"]
    assert hashlib.sha256(content).hexdigest() == entry["sha256"]
    table, = geocsv.read(content)
    reset = table.loc[4]
    assert reset.measured_time == pd.Timestamp("2019-05-07T02:54:46Z")
    assert reset.measured_clock_error == -1555980026.031464
    assert pd.isna(reset.measured_hdop) and pd.isna(reset.measured_vdop)
    fix = table.loc[5]
    assert fix.measured_hdop == 0.53 and fix.measured_vdop == 0.92
    assert pd.isna(fix.measured_clock_error)
    assert table.loc[6, "measured_clock_error"] == 0


@pytest.mark.parametrize("kind,changes,message", [
    ("downcrossing", {"time_correction_applied": "0"}, "inapplicable to downcrossing"),
    ("pressure", {"estimated_latitude": "10", "estimated_longitude": ""}, "occur together"),
    ("pressure", {"derived_time": "2018-07-01T00:00:00.000000Z"}, "inapplicable to pressure"),
    ("waveform", {"sample_count": "0"}, "must be positive"),
    ("gps", {"measured_latitude": "91"}, "outside"),
    ("waveform", {"measured_hdop": "1"}, "inapplicable to waveform"),
    ("gps", {"measured_clock_error": "0", "measured_hdop": "1"}, "cannot occur with HDOP or VDOP"),
    ("gps", {"measured_clock_error": "-1", "measured_vdop": "1"}, "cannot occur with HDOP or VDOP"),
])
def test_read_rejects_inapplicable_or_invalid_fields(kind, changes, message):
    lines = (PRODUCER_FIXTURES / "P0006.csv").read_text().splitlines(keepends=True)
    header = next(i for i, line in enumerate(lines) if not line.startswith("#"))
    fields = next(csv.reader([lines[header]]))
    record = next(item for item in csv.DictReader(lines[header:]) if item["record_type"] == kind)
    record.update(changes)
    contents = io.StringIO(newline="")
    contents.writelines(lines[:header + 1])
    csv.DictWriter(contents, fields, lineterminator="\n").writerow(record)
    with pytest.raises(geocsv.GeoCSVError, match=message):
        geocsv.read(contents.getvalue().encode())


def test_complete_specification_example_matches_fixture():
    example = re.findall(r'```csv\n(.*?)```', (ROOT / 'reference/format-spec.md').read_text(), re.S)[-1]
    assert example.encode() == FIXTURE.read_bytes()
    table, = geocsv.read(example.encode())
    assert set(table['record_type']) == {'gps', 'pressure', 'downcrossing', 'upcrossing', 'waveform'}


def test_six_digit_timestamp_resolution_and_metadata_immutability():
    table, = geocsv.read(FIXTURE.with_name('synthetic.csv'))
    resolution = table.attrs['geocsv'].datetime_resolution_ns['derived_time']
    assert resolution[1] == 1000
    assert resolution[2] == 1000  # Every source timestamp has six digits.
    assert table.loc[1, 'derived_time'].value == 1735689600123456000
    with pytest.raises(TypeError):
        resolution[1] = 1000


def test_byte_input_uses_same_parser_and_no_invented_provenance():
    content = FIXTURE.with_name('typed.csv').read_bytes()
    table, = geocsv.read(content, output_timezone="UTC")
    assert table.attrs["geocsv"].source_path is None
    assert table.attrs["geocsv"].download is None
    assert str(table["derived_time"].dtype).endswith(", UTC]")
    with pytest.raises(geocsv.GeoCSVError, match="<memory>:.*invalid UTF-8"):
        geocsv.read(b"# MERMAID GeoCSV schema: 1.0.0\n#opaque: \xff\n")
    with pytest.raises(geocsv.GeoCSVError, match="LF or CRLF"):
        geocsv.read(FIXTURE.with_name('typed.csv').read_bytes()[:-1])
    with pytest.raises(TypeError, match=r"source\[0\].*GeoCSVFetchResult.*Pass local paths"):
        geocsv.read([FIXTURE.with_name('typed.csv')])


def test_saved_result_is_reverified_when_read(collection):
    result, = geocsv.fetch("P0006", base_url=collection.url, output_dir=collection.client)
    result.path.write_bytes(b"modified after fetch\n")
    with pytest.raises(geocsv.GeoCSVFetchError, match="byte count"):
        geocsv.read(result)


def test_saved_result_parses_verified_bytes_after_path_replacement(collection, monkeypatch):
    result, = geocsv.fetch("P0006", base_url=collection.url, output_dir=collection.client)
    original = result.path.read_bytes()
    changed = original.replace(b"-14.387562", b"-24.387562")
    assert changed != original
    replacement = result.path.with_name("replacement.csv")
    replacement.write_bytes(changed)
    original_open = Path.open

    @contextmanager
    def replace_on_close(stream):
        with stream:
            yield stream
        replacement.replace(result.path)

    def open_with_replacement(path, mode="r", *args, **kwargs):
        stream = original_open(path, mode, *args, **kwargs)
        if path == result.path and mode == "rb":
            return replace_on_close(stream)
        return stream

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", open_with_replacement)
        table, = geocsv.read(result)

    assert result.path.read_bytes() == changed
    assert table.loc[237, "estimated_latitude"] == -14.387562
    assert table.attrs["geocsv"].source_path == result.path
    assert table.attrs["geocsv"].download is result.provenance


def test_memory_result_with_mismatched_checksum_is_rejected(collection):
    result, = geocsv.fetch("P0006", base_url=collection.url, output_dir=None)
    changed = result.content.replace(b"-14.387562", b"-24.387562")
    assert changed != result.content
    with pytest.raises(geocsv.GeoCSVFetchError, match="SHA-256"):
        geocsv.read(replace(result, content=changed))


@pytest.mark.parametrize("memory", [False, True], ids=["disk", "memory"])
def test_fetched_station_must_match_manifest_instrument(collection, memory):
    content = (collection.directory / "P0045.csv").read_bytes()
    (collection.directory / "P0006.csv").write_bytes(content)
    collection.manifest["files"][0].update(size_bytes=len(content),
                                           sha256=hashlib.sha256(content).hexdigest())
    collection.manifest_path.write_text(json.dumps(collection.manifest), encoding="utf-8")

    result, = geocsv.fetch("P0006", base_url=collection.url,
                           output_dir=None if memory else collection.client)

    with pytest.raises(geocsv.GeoCSVFetchError,
                       match=r"P0006\.csv: line \d+: station 'P0045'.*instrument_id 'P0006'"):
        geocsv.read(result)


def test_fetched_station_check_allows_a_different_local_basename(collection):
    result, = geocsv.fetch("P0006", base_url=collection.url, output_dir=collection.client)
    renamed = result.path.rename(result.path.with_name("local-copy.csv"))

    table, = geocsv.read(replace(result, path=renamed))

    assert table["station"].eq("P0006").all()
    assert table.attrs["geocsv"].source_path == renamed
    assert table.attrs["geocsv"].download is result.provenance


def test_fetched_parser_error_identifies_url(collection):
    path = collection.directory / "P0006.csv"
    content = path.read_bytes()[:-1]
    path.write_bytes(content)
    collection.manifest["files"][0].update(size_bytes=len(content),
                                           sha256=hashlib.sha256(content).hexdigest())
    collection.manifest_path.write_text(json.dumps(collection.manifest), encoding="utf-8")
    results = geocsv.fetch("P0006", base_url=collection.url, output_dir=None)
    with pytest.raises(geocsv.GeoCSVError, match=r"http://.*P0006\.csv:.*LF or CRLF"):
        geocsv.read(results)
