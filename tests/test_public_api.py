"""Public package imports and signatures."""

import inspect

from mermaid import geocsv


def test_package_version():
    assert geocsv.__version__ == "0.33.0"


def test_fetch_public_api():
    assert {"fetch", "GeoCSVFetchResult", "GeoCSVDownload", "GeoCSVFetchError"} <= set(geocsv.__all__)
    parameters = inspect.signature(geocsv.fetch).parameters
    assert parameters["instrument_ids"].default is None
    assert parameters["base_url"].default is inspect.Parameter.empty
    assert parameters["output_dir"].default == "."
    assert parameters["release"].default is None


def test_associate_public_signature():
    assert "associate" in geocsv.__all__
    assert str(inspect.signature(geocsv.associate)) == (
        "(waveforms, tables, *, time_tolerance=0.001, allow_first_segment=False, "
        "create_sac_header=False, mbar_per_meter=100.0)"
    )


def test_writer_is_not_a_public_operation():
    assert "write_sac" not in geocsv.__all__
    assert not hasattr(geocsv, "write_sac")
