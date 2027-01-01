"""Shared synthetic inputs for association tests."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mermaid import geocsv


SYNTHETIC_SOURCE = Path(__file__).parent / 'fixtures/schema-1.0.0-rc6/synthetic.csv'
TIMES = {'SYN01': '2025-01-01T00:00:00.123456000Z',
         'SYN02': '2025-01-01T00:00:01.120Z',
         'SYN03': '2025-01-01T00:00:02Z',
         'SYN04': '2025-01-01T00:00:03Z',
         'SYN05': '2025-01-01T00:00:04Z',
         'SYN06': '2025-01-01T00:00:00.001Z'}


def trace(station='SYN01'):
    from obspy import Trace, UTCDateTime

    start = pd.Timestamp(TIMES[station]).value
    return Trace(np.arange(4, dtype=np.float32), header={
        'network': 'MH', 'station': station, 'location': '00', 'channel': 'BDH',
        'sampling_rate': 20, 'starttime': UTCDateTime(ns=start)})


@pytest.fixture
def tables():
    tables = geocsv.read(SYNTHETIC_SOURCE)
    # Deliberate in-memory test scenarios, derived from valid synthetic input.
    table = tables[0]
    table['station'] = ['SYN01', 'SYN01', 'SYN02', 'SYN03', 'SYN04', 'SYN05', 'SYN06', 'SYN01', 'SYN02']
    table.loc[[3, 5], 'estimated_latitude'] = pd.NA
    table.loc[[4, 5], 'estimated_longitude'] = pd.NA
    return tables
