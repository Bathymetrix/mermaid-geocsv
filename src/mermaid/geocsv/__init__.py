# Bathymetrix®
# https://bathymetrix.com
# © 2026 Bathymetrix, LLC
# Author: Joel D. Simon <jdsimon@bathymetrix.com>
# SPDX-License-Identifier: MIT

"""Fetch and read MERMAID GeoCSV metadata and associate ObsPy waveforms."""

from ._fetch import GeoCSVDownload, GeoCSVFetchError, GeoCSVFetchResult, fetch
from ._read import GeoCSVComment, GeoCSVError, GeoCSVMetadata, read

__author__ = "Joel D. Simon <jdsimon@bathymetrix.com>"
__license__ = "MIT"
__copyright__ = "© 2026 Bathymetrix, LLC"
__version__ = "0.34.0"

__all__ = [
    "__version__",
    "read",
    "fetch",
    "associate",
    "GeoCSVError",
    "GeoCSVComment",
    "GeoCSVMetadata",
    "GeoCSVDownload",
    "GeoCSVFetchError",
    "GeoCSVFetchResult",
]


def associate(waveforms, tables, *, time_tolerance_seconds=0.001, allow_clipped_or_combined=False,
              create_sac_header=False, mbar_per_meter=100.0):
    """Attach uniquely matched GeoCSV station metadata to ObsPy waveforms.

    Parameters
    ----------
    waveforms : obspy.Trace or obspy.Stream
        MiniSEED-derived waveforms with nonempty, loaded, unmasked samples.
        The destinations ``stats.geocsv`` and ``stats.coordinates`` must be
        absent. Every match and projection validates before any trace is modified.
    tables : list of pandas.DataFrame
        Tables returned by ``read``, retaining source indices and immutable
        ``table.attrs["geocsv"]`` metadata. Each table with waveform rows
        requires a unique integer index named ``source_index``, with every
        label in the original source line map. Tables may span datasets and
        files. Every waveform row requires complete SNCL, a timezone-aware
        start, a positive integer sample count, and a finite positive sample
        rate in ``hertz``. Known blank source location is exactly two literal
        spaces.
        Coordinates require latitude and longitude in ``degrees_north``
        and ``degrees_east``.
    time_tolerance_seconds : float, optional
        Inclusive absolute start/containment tolerance in seconds. Default 0.001
        is 1 millisecond; zero requires exact times. Must be finite and nonnegative.
        Comparisons use integer UTC nanoseconds across the reader's date range.
    allow_clipped_or_combined : bool, optional
        Default False requires the original segment's sample count. True permits
        a clipped or combined window with one source segment containing its start
        and gap-free source sample coverage of its grid. Multiple containing anchors
        raise, even if one passes standard matching. No waveform merge is performed.
    create_sac_header : bool, optional
        Default False leaves ``stats.sac`` untouched. True requires it to be absent
        and creates ObsPy's fresh SAC baseline. ``stla`` and ``stlo`` come from
        the matched row or window anchor. ``stdp`` is the arithmetic mean
        of the available depths from the source rows covering the trace.
        Each source row contributes at most one depth. The projection accepts
        pressure between 0 and 1,125,000 mbar and depth between 0 and 11,250 m,
        inclusive. Source quality D may omit pressure. If all covering rows
        omit it, ``stdp`` is undefined. Write with ObsPy's ``Trace.write`` or
        ``Stream.write``.
    mbar_per_meter : float, optional
        Finite positive pressure change in mbar per metre for the SAC depth
        projection. The default is 100.0. With ``create_sac_header=True``,
        each source depth is ``measured_pressure / mbar_per_meter`` in metres
        positive downward.

    Returns
    -------
    None
        Each trace receives fresh ``stats.geocsv`` and ``stats.coordinates``
        containers, plus ``stats.sac`` when requested. Samples and native waveform
        headers are preserved. In rc3, coordinate elevation is absent and SAC
        stel is undefined.

    Raises
    ------
    TypeError
        Unsupported waveform type, ``tables`` argument or table element,
        non-boolean flag, or nonnumeric ``mbar_per_meter``.
    ValueError
        Inputs, provenance, or destinations are invalid, matching is absent or
        ambiguous, source coverage is incomplete, or a projection is invalid.

    See Also
    --------
    read : Parse GeoCSV sources into tables with provenance.

    Notes
    -----
    Standard matches require start/count agreement and rates within 0.00001 Hz.
    Source ``data_quality`` and MiniSEED quality are retained independently, without
    filtering matches. Later processing does not refresh the association snapshot.
    Matching rules, report fields, and projection conventions are documented at:
    https://github.com/Bathymetrix/mermaid-geocsv/blob/main/docs/associate.md
    """
    from ._associate import associate as _associate

    return _associate(waveforms, tables, time_tolerance_seconds=time_tolerance_seconds,
                      allow_clipped_or_combined=allow_clipped_or_combined,
                      create_sac_header=create_sac_header, mbar_per_meter=mbar_per_meter)
