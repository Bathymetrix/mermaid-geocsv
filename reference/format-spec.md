# MERMAID GeoCSV schema

## 1.0.0-rc4 payload

MERMAID GeoCSV 1.0.0-rc4 is a profile of the [GeoCSV 2.0 container](GeoCSV_v2.0.4.pdf).
Automaid v4.13.0 writes rc4. The first column is `record_type`, replacing
the rc3 name `type`. The reader requires the rc4 schema declaration and
column header. Schema revisions and software versions are independent.

## File and header

Each UTF-8 `.csv` file contains one dataset and one table. All data records in
the file share the same `network` and `station`. A file with a complete header
and zero data records yields an empty typed table. The publisher excludes
recordless files from snapshots.

The writer emits comma-delimited CSV with LF line endings. The reader accepts
LF and CRLF and requires a terminator on the final physical line. Blank records
are invalid. Each CSV data record has exactly 21 fields, including trailing
empty cells.

Enclose fields containing a comma, double quote or line break in double quotes.
Double any interior quote. Padding outside enclosing quotes is invalid.
A quoted multiline cell remains part of one CSV data record, including when
a continuation line begins with `#`.

The first physical line declares `dataset`. The remaining required
declarations may appear in any order before the column header. Each required
declaration occurs exactly once.

| Declaration | Required value |
| --- | --- |
| `dataset` | `GeoCSV 2.0` |
| `schema` | `MERMAID GeoCSV v1.0.0-rc4` |
| `created` | File creation time in the six-digit UTC spelling below |
| `delimiter` | Literal unquoted comma |
| `lineterminator` | Literal unquoted backslash and letter n, `\n` |
| `field_unit` | Exactly the 21 schema units below, in column order |
| `field_type` | Exactly the 21 schema types below, in column order |

Comments start with `#` in the first character and precede the column header.
Declaration keywords are case-sensitive. Surrounding padding on keywords,
declaration values and individual field-list entries is ignored. Raw comments
are retained in order. Optional `field_long_name` and `field_standard_name`
declarations each occur at most once and contain 21 entries in column order.
Their entries may be empty. Other `field_*` declarations, including
`field_missing`, are invalid.

Automaid writes `instrument`, `description`, `producer`, `publisher`, `hoster`
and `consumer` comments. The `producer` comment identifies the Automaid
version. The reader preserves these and other descriptive comments as
provenance. The publisher requires a shared literal `created` value for the
files in a snapshot.

## Columns, types and units

Column names, case and order are exact. The declarations and header are
shown in their canonical CSV spelling.

```text
# field_unit: unitless,iso8601,iso8601,unitless,unitless,unitless,unitless,unitless,degrees_north,degrees_east,unitless,unitless,degrees_north,degrees_east,mbar,mbar,hertz,unitless,seconds,seconds,unitless
# field_type: string,datetime,datetime,string,string,string,string,string,float,float,float,float,float,float,float,float,float,integer,float,float,string
record_type,measured_time,derived_time,network,station,location,channel,data_quality,measured_latitude,measured_longitude,measured_hdop,measured_vdop,estimated_latitude,estimated_longitude,measured_pressure,estimated_pressure,sample_rate,sample_count,clock_offset,time_correction_applied,source_filename
```

| Column | Type | Unit | Meaning and domain when populated |
| --- | --- | --- | --- |
| `record_type` | string | unitless | `gps`, `pressure`, `downcrossing`, `upcrossing` or `waveform` |
| `measured_time` | datetime | iso8601 | Source epoch of a GPS fix or pressure observation |
| `derived_time` | datetime | iso8601 | Crossing position-anchor epoch or corrected waveform first-sample time |
| `network` | string | unitless | Source network code |
| `station` | string | unitless | Source station code |
| `location` | string | unitless | Source waveform location code, including two ASCII spaces for known blank |
| `channel` | string | unitless | Source waveform channel code |
| `data_quality` | string | unitless | Original waveform quality, `Q` for DET or `D` for REQ |
| `measured_latitude` | float | degrees_north | GPS fix latitude, within [−90, 90] |
| `measured_longitude` | float | degrees_east | GPS fix longitude, within [−180, 180] |
| `measured_hdop` | float | unitless | Horizontal dilution of precision from a LOG GPS fix |
| `measured_vdop` | float | unitless | Vertical dilution of precision from a LOG GPS fix |
| `estimated_latitude` | float | degrees_north | Producer-estimated receiver latitude, within [−90, 90] |
| `estimated_longitude` | float | degrees_east | Producer-estimated receiver longitude, within [−180, 180] |
| `measured_pressure` | float | mbar | Signed gauge reading on a pressure row or nonnegative source pressure on a waveform row |
| `estimated_pressure` | float | mbar | Nonnegative pressure proxy for the configured crossing boundary |
| `sample_rate` | float | hertz | Original waveform sample rate, strictly positive |
| `sample_count` | integer | unitless | Original waveform sample count, from 1 through 2⁶³ − 1 |
| `clock_offset` | float | seconds | Signed acquisition-board time minus GPS time at a MER GPS fix |
| `time_correction_applied` | float | seconds | Signed correction already added to the original waveform start |
| `source_filename` | string | unitless | Original MER or LOG basename with its extension |

Numeric fields use base-ten syntax with an optional sign. Floats may include a
decimal point and exponent. Conversion is to finite binary64, with rejection
of overflow and nonzero values that underflow to zero. Integer fields accept
digits with an optional sign and must fit a signed 64-bit integer. Numeric
cells have no surrounding whitespace or unit suffixes.

## Field applicability by record type

**R** means required, **O** means optional, and **—** means the cell must be
empty. Both crossing types have the same field requirements. GPS source kind
is determined by the extension of `source_filename`.

| Field | GPS (MER) | GPS (LOG) | Pressure | Crossings | Waveform |
| --- | --- | --- | --- | --- | --- |
| `record_type`, `network`, `station` | R | R | R | R | R |
| `measured_time` | R | R | R | — | — |
| `derived_time` | — | — | — | R | R |
| `location`, `channel`, `data_quality` | — | — | — | — | R |
| `measured_latitude`, `measured_longitude` | R | R | — | — | — |
| `measured_hdop`, `measured_vdop` | — | O each | — | — | — |
| `estimated_latitude`, `estimated_longitude` | — | — | O as a pair | R | R |
| `measured_pressure` | — | — | R | — | R for `Q`, O for `D` |
| `estimated_pressure` | — | — | — | R | — |
| `sample_rate`, `sample_count` | — | — | — | — | R |
| `clock_offset` | O | — | — | — | — |
| `time_correction_applied` | — | — | — | — | R |
| `source_filename` | R (`.MER`) | R (`.LOG`) | R (`.LOG`) | — | R (`.MER`) |

Source filename extensions are case-sensitive. A required filename has a
nonempty stem and contains neither a slash nor a backslash. A GPS row names
the file containing its fix, a pressure row names the LOG that reported the
observation, and a waveform row names the MER containing the event binary.

## Missing values and identity

Only a decoded empty cell denotes absence. Bare empty cells and quoted
`""` are equivalent. Optional missing values remain missing. A missing
required field or a populated inapplicable field is invalid, including a
literal zero in an inapplicable field.

String values retain their case, leading zeros and whitespace. Nonempty
`nan`, `NA`, `NULL` and `NaT` are literal strings and invalid as numbers or
timestamps. Whitespace-only cells are invalid except for the waveform
location code of exactly two ASCII spaces. This code is present and matches
an empty ObsPy location in association. An empty CSV waveform location is
missing and fails parsing. A code such as `00` or `01` retains its exact value.

The reader preserves CSV data record order and repeated timestamps. It
preserves zero and signed gauge observations and supplies no source defaults.

## Timestamps and clock conventions

`created`, `measured_time` and `derived_time` use
`YYYY-MM-DDTHH:MM:SS.ffffffZ`. The calendar date must be valid, the hour must
be 00–23, and minutes and seconds must be 00–59. The literal `Z` and six
fractional digits are required. Automaid rounds source epochs to the nearest
microsecond with ties to even and carries into the next second when needed.
The six digits specify notation. Clock accuracy depends on the source.

GPS and pressure rows keep their measured epochs. At a MER GPS
synchronization, a positive `clock_offset` means the acquisition board is
ahead of GPS. Large negative values can record resets to Unix time zero
(1970). LOG GPS rows report their own fixes and leave `clock_offset` empty.

A waveform's `derived_time` already includes its signed
`time_correction_applied`. A positive correction moves the start later.
Subtract it from `derived_time` to recover the uncorrected start at the
precision of the stored values. The GPS offset and waveform correction refer
to different epochs, so their magnitudes need not match. The correction is
in seconds. MiniSEED separately encodes correction history and an applied bit.

## Pressure, positions and crossings

Pressure rows preserve reported gauge values, including finite negative
readings. A pressure row can include a receiver position estimated at its
measured epoch. Automaid supplies the coordinate pair when the modeled
dive phase and position anchors bracket that epoch and the calculation
returns a position at that epoch.

A downcrossing exits the base of the configured upper mixed layer during
descent. An upcrossing enters it during ascent. The configured boundary is
approximately 50 m deep at the producer default. `estimated_pressure` is the
boundary depth expressed in mbar using the producer's pressure-to-depth
approximation. A crossing's `derived_time` is the epoch of the position
anchor used by Automaid. The close-fix fallback can retain a GPS fix and its
epoch, which can differ from the pressure-interpolated threshold-crossing
time. No waveform clock correction applies to a crossing.

A waveform's estimated coordinates describe the receiver at the original
segment's first sample. Association uses `waveform` rows and their derived
time, SNCL, sample rate and count. The raw attachment retains every source
field. The payload has no depth or elevation column. Optional SAC headers
use estimated coordinates for `stla` and `stlo` and measured waveform
pressure for `stdp` in metres positive down. The default approximation is
100 mbar per metre. A combined window uses the arithmetic mean of available
pressure-derived depths with one contribution per covering row. If all
covering pressures are missing, `stdp` is undefined. SAC `stel` is undefined.
See the [producer rules](https://github.com/earthscopeoceans/automaid/blob/master/docs/geocsv.md#scientific-source-rules)
and [association reference](association-details.md).

Automaid bounds normal output by the retained measured GPS span, including
both endpoints. A supplied deployment window includes its start and excludes
its end. The publisher independently requires each row's populated time to
fall within the GPS span. The reader accepts structurally valid rows
independently of their time coverage.

## Complete synthetic example

The eight CSV data records cover all five record types. The values illustrate
the schema and do not describe an observed instrument history.

```csv
# dataset: GeoCSV 2.0
# schema: MERMAID GeoCSV v1.0.0-rc4
# created: 2026-10-29T00:00:00.123456Z
# description: Synthetic schema example; not an observed instrument history
# producer: Synthetic test data
# lineterminator: \n
# delimiter: ,
# field_unit: unitless,iso8601,iso8601,unitless,unitless,unitless,unitless,unitless,degrees_north,degrees_east,unitless,unitless,degrees_north,degrees_east,mbar,mbar,hertz,unitless,seconds,seconds,unitless
# field_type: string,datetime,datetime,string,string,string,string,string,float,float,float,float,float,float,float,float,float,integer,float,float,string
record_type,measured_time,derived_time,network,station,location,channel,data_quality,measured_latitude,measured_longitude,measured_hdop,measured_vdop,estimated_latitude,estimated_longitude,measured_pressure,estimated_pressure,sample_rate,sample_count,clock_offset,time_correction_applied,source_filename
gps,2026-01-01T12:00:00.000000Z,,MH,PTEST,,,,-20.123456,-150.654321,,,,,,,,,2.000000,,synthetic_0.MER
pressure,2026-01-01T12:00:01.000000Z,,MH,PTEST,,,,,,,,,,1013,,,,,,synthetic_1.LOG
downcrossing,,2026-01-01T12:10:00.000000Z,MH,PTEST,,,,,,,,-20.123500,-150.654400,,5000,,,,,
waveform,,2026-01-01T12:20:00.250000Z,MH,PTEST,  ,BDH,Q,,,,,-20.123600,-150.654500,123400,,20.000000,2000,,-0.750000,synthetic_3.MER
upcrossing,,2026-01-01T13:00:00.000000Z,MH,PTEST,,,,,,,,-20.124000,-150.655000,,5000,,,,,
gps,2026-01-01T13:10:00.000000Z,,MH,PTEST,,,,-20.124100,-150.655100,0.6,0.92,,,,,,,,,synthetic_5.LOG
gps,2026-01-01T14:00:00.000000Z,,MH,PTEST,,,,-20.124200,-150.655200,,,,,,,,,-1.000000,,synthetic_6.MER
waveform,,2026-01-01T14:20:01.500000Z,MH,PTEST,01,BDH,D,,,,,-20.124300,-150.655300,,,20.000000,2400,,1.500000,synthetic_7.MER
```

The DET row retains two location spaces and a −0.750000 s correction.
Its uncorrected start of `12:20:01.000000Z` becomes `12:20:00.250000Z`.
The REQ row retains location `01` and missing pressure. Its +1.500000 s
correction moves `14:20:00.000000Z` to `14:20:01.500000Z`. The MER GPS rows
show positive and negative offsets. The LOG GPS row has HDOP and VDOP and
leaves the offset empty.

## Reader acceptance and rejection examples

| Case | Reader result |
| --- | --- |
| Complete synthetic example | One table with eight rows and 21 columns, in source order |
| Finite negative gauge reading on a `pressure` row | Preserve the reading |
| Empty REQ pressure or MER GPS offset | Preserve the absence |
| Explicit zero GPS offset or waveform time correction | Preserve the zero |
| `nan` in every `station` cell | Preserve the literal station string |
| Waveform location of two spaces or `01` | Preserve both spaces or the leading zero, respectively |
| Quoted empty optional cell | Treat as missing |
| Quoted comma, double quote or line break in a valid string field | Decode and preserve the value |
| Repeated timestamps or unknown descriptive comments | Preserve in source order |
| Missing, duplicate or unsupported required declaration | Reject |
| `type` as the first column, or any extra or reordered column | Reject |
| `field_missing`, a wrong unit or type, or a second dataset | Reject |
| Short or long record, blank record, malformed quote or comment after the column header | Reject |
| Empty or one-space waveform location | Reject |
| Missing DET pressure, unpaired pressure-row coordinates or a populated inapplicable field | Reject |
| Nonfinite number, negative waveform pressure, nonpositive rate or count, or out-of-range coordinate | Reject |
| Mixed networks or stations in one file | Reject |
| Wrong timestamp precision, invalid date or missing or alternate UTC designator | Reject |

The [rc4 fixture subsets](../data/fixtures/schema-1.0.0-rc4/README.md) contain
representative measurement and waveform rows, including an observed
acquisition-board reset, with mappings to the full source exports.
