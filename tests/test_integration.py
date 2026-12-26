"""Exercise fetch, read, and associate together through public entry points."""

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from mermaid import geocsv


FIXTURES = Path(__file__).parent / "fixtures"


def test_memory_result_associates_without_losing_download_provenance(collection):
    obspy = pytest.importorskip("obspy")
    import numpy as np

    content = (FIXTURES / "schema-1.0.0-rc3/synthetic.csv").read_bytes()
    (collection.directory / "P0006.csv").write_bytes(content)
    collection.manifest["files"][0].update(size_bytes=len(content),
                                           sha256=hashlib.sha256(content).hexdigest())
    collection.manifest_path.write_text(json.dumps(collection.manifest), encoding="utf-8")
    results = geocsv.fetch("P0006", base_url=collection.url, output_dir=None)
    trace = obspy.Trace(np.arange(4, dtype=np.float32), header={
        "network": "MH", "station": "SYN01", "location": "00", "channel": "BDH",
        "sampling_rate": 20,
        "starttime": obspy.UTCDateTime(ns=pd.Timestamp("2025-01-01T00:00:00.123456789Z").value),
    })
    geocsv.associate(trace, geocsv.read(results))
    assert trace.stats.geocsv.metadata.source_path is None
    assert trace.stats.geocsv.metadata.download is results[0].provenance
    assert trace.stats.coordinates.latitude == 10
    assert trace.stats.geocsv.source_index == 1


@pytest.mark.parametrize('memory', [False, True])
@pytest.mark.parametrize('clipped', [False, True])
def test_real_download_read_associate_write_sac_pipeline(collection, memory, clipped):
    obspy = pytest.importorskip('obspy')
    import numpy as np
    from obspy.io.sac import SACTrace

    downloads = geocsv.fetch('P0045', base_url=collection.url,
                             output_dir=None if memory else collection.client)
    tables = geocsv.read(downloads)
    directory = FIXTURES / 'association/P0045_20220115'
    manifest = json.loads((directory / 'manifest.json').read_text())
    item = manifest['selected'][0]
    trace, = obspy.read(str(directory / item['mseed']['path']))
    if clipped:
        trace.stats.starttime += 10 / trace.stats.sampling_rate
        trace.data = trace.data[10:110].copy()
    geocsv.associate(trace, tables, time_tolerance=0.001, allow_first_segment=clipped,
                     create_sac_header=True)
    assert trace.stats.geocsv.metadata.download is downloads[0].provenance
    assert trace.stats.geocsv.association.type == ('anchor_segment' if clipped else 'single_segment')
    output = collection.client / 'located.sac'
    trace.write(str(output), format="SAC")
    actual = SACTrace.read(str(output))
    reference = SACTrace.read(str(directory / item['sac']['path']))
    assert actual.to_obspy_trace(round_sampling_interval=False).id == trace.id
    assert actual.stla == np.float32(trace.stats.geocsv.estimated_latitude)
    assert actual.stlo == np.float32(trace.stats.geocsv.estimated_longitude)
    assert actual.stdp is reference.stdp is None  # REQ has no measured pressure.
    expected = reference.data[10:110] if clipped else reference.data
    np.testing.assert_array_equal(actual.data, expected)
