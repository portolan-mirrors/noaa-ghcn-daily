# Agent guide: GHCN-Daily records by year

NOAA's `parquet/by_year/` partitions in `s3://noaa-ghcn-pds` (us-east-1,
anonymous), linked in place. Query them through the glob, or take exact
HTTPS URLs from the year items or `items.parquet`.

## Read it

The glob reads as a Hive-partitioned table. `YEAR` and `ELEMENT` come from
the path; the files themselves hold only the seven data columns. Here the
annual precipitation at one station, joined to its name. Only 2024's PRCP
files are read:

```sql
SET s3_region = 'us-east-1';
SELECT s.name, round(sum(d.DATA_VALUE) / 10, 1) AS prcp_mm, count(*) AS days
FROM read_parquet('s3://noaa-ghcn-pds/parquet/by_year/YEAR=2024/ELEMENT=PRCP/*.parquet') d
JOIN read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/stations/stations.parquet') s
  ON s.id = d.ID
WHERE d.ID = 'USW00094728' AND d.Q_FLAG IS NULL
GROUP BY s.name;
```

A sum over days with missing rows undercounts: compare `days` with the
days in the year before you trust a total.

Over HTTPS, read the file URLs from `items.parquet`. One row per year, and
the `assets` struct has one field per file, `<ELEMENT>_<part>`:

```sql
SELECT id, assets.TMAX_0.href, assets.TMAX_0."file:size", assets.TMAX_0."file:checksum"
FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/daily-by-year/items.parquet')
WHERE id = '2020';
```

`file:checksum` is a multihash: `d50110` then the MD5 hex digest, which
is the object's ETag. A file with no checksum was a multipart upload, whose
ETag is not an MD5.

## Flags

From [readme.txt](https://noaa-ghcn-pds.s3.amazonaws.com/readme.txt) section III. A null flag is NOAA's blank.

- `M_FLAG`: `A` to `G` precipitation totals from 6-, 12- or 24-hour reports
  (`B` two 12-hour totals, `D` four six-hour totals). `H` has two meanings.
  On TMAX, TMIN or TAVG it is the highest or lowest hourly temperature or the
  average of hourly values. On PRCP the station reported 0, or the amount
  could not be calculated, but precipitation was noted in the present weather
  observations, so a trace or more may have fallen: do not count an `H` zero
  as a dry day. `I` no precipitation
  reported and none observed, `K` converted from knots, `L` temperature
  lagged against the observation hour, `O` converted from oktas, `P`
  missing presumed zero, `T` trace, `W` converted from 16-point WBAN wind code.
- `Q_FLAG`: `D` duplicate, `G` gap, `I` internal consistency, `K`
  streak or frequent value, `L` multiday period length, `M`
  megaconsistency, `N` naught, `O` climatological outlier, `R` lagged
  range, `S` spatial consistency, `T` temporal consistency, `W` too warm
  for snow, `X` bounds, `Z` Datzilla investigation.
- `S_FLAG`: the source, such as `0` U.S. Cooperative Summary of the Day,
  `7` Coop via WxCoder3, `A` U.S. ASOS real-time, `C` Environment Canada,
  `E` ECA&D, `N` CoCoRaHS, `S` Global Summary of the Day, `W` WBAN/ASOS
  from ISD. NOAA lists thirty codes and the order in which it prefers them
  when sources overlap.

## Element codes

From readme.txt section III, units as NOAA states them.

| Code | Meaning and unit |
|---|---|
| `PRCP` | Precipitation (tenths of mm) (core element) |
| `SNOW` | Snowfall (mm) (core element) |
| `SNWD` | Snow depth (mm) (core element) |
| `TMAX` | Maximum temperature (tenths of degrees C) (core element) |
| `TMIN` | Minimum temperature (tenths of degrees C) (core element) |
| `ACMC` | Average cloudiness midnight to midnight from 30-second ceilometer data (percent) |
| `ACMH` | Average cloudiness midnight to midnight from manual observations (percent) |
| `ACSC` | Average cloudiness sunrise to sunset from 30-second ceilometer data (percent) |
| `ACSH` | Average cloudiness sunrise to sunset from manual observations (percent) |
| `ADPT` | Average dew point temperature for the day (tenths of degrees C) |
| `ASLP` | Average sea level pressure for the day (hPa * 10) |
| `ASTP` | Average station level pressure for the day (hPa * 10) |
| `AWBT` | Average wet bulb temperature for the day (tenths of degrees C) |
| `AWDR` | Average daily wind direction (degrees) |
| `AWND` | Average daily wind speed (tenths of meters per second) |
| `DAEV` | Number of days included in the multiday evaporation total (MDEV) |
| `DAPR` | Number of days included in the multiday precipitation total (MDPR) |
| `DASF` | Number of days included in the multiday snowfall total (MDSF) |
| `DATN` | Number of days included in the multiday minimum temperature (MDTN) |
| `DATX` | Number of days included in the multiday maximum temperature (MDTX) |
| `DAWM` | Number of days included in the multiday wind movement (MDWM) |
| `DWPR` | Number of days with non-zero precipitation included in the multiday precipitation total (MDPR) |
| `EVAP` | Evaporation of water from evaporation pan (tenths of mm) |
| `FMTM` | Time of fastest mile or fastest 1-minute wind (hours and minutes, HHMM) |
| `FRGB` | Base of frozen ground layer (cm) |
| `FRGT` | Top of frozen ground layer (cm) |
| `FRTH` | Thickness of frozen ground layer (cm) |
| `GAHT` | Difference between river and gauge height (cm) |
| `MDEV` | Multiday evaporation total (tenths of mm; use with DAEV) |
| `MDPR` | Multiday precipitation total (tenths of mm; use with DAPR and DWPR) |
| `MDSF` | Multiday snowfall total |
| `MDTN` | Multiday minimum temperature (tenths of degrees C; use with DATN) |
| `MDTX` | Multiday maximum temperature (tenths of degrees C; use with DATX) |
| `MDWM` | Multiday wind movement (km) |
| `MNPN` | Daily minimum temperature of water in an evaporation pan (tenths of degrees C) |
| `MXPN` | Daily maximum temperature of water in an evaporation pan (tenths of degrees C) |
| `PGTM` | Peak gust time (hours and minutes, HHMM) |
| `PSUN` | Daily percent of possible sunshine (percent) |
| `RHAV` | Average relative humidity for the day (percent) |
| `RHMN` | Minimum relative humidity for the day (percent) |
| `RHMX` | Maximum relative humidity for the day (percent) |
| `TAVG` | Average daily temperature (tenths of degrees C) |
| `TAXN` | Average daily temperature computed as (TMAX+TMIN)/2.0 (tenths of degrees C) |
| `THIC` | Thickness of ice on water (tenths of mm) |
| `TOBS` | Temperature at the time of observation (tenths of degrees C) |
| `TSUN` | Daily total sunshine (minutes) |
| `WDF1` | Direction of fastest 1-minute wind (degrees) |
| `WDF2` | Direction of fastest 2-minute wind (degrees) |
| `WDF5` | Direction of fastest 5-second wind (degrees) |
| `WDFG` | Direction of peak wind gust (degrees) |
| `WDFI` | Direction of highest instantaneous wind (degrees) |
| `WDFM` | Fastest mile wind direction (degrees) |
| `WDMV` | 24-hour wind movement (km) |
| `WESD` | Water equivalent of snow on the ground (tenths of mm) |
| `WESF` | Water equivalent of snowfall (tenths of mm) |
| `WSF1` | Fastest 1-minute wind speed (tenths of meters per second) |
| `WSF2` | Fastest 2-minute wind speed (tenths of meters per second) |
| `WSF5` | Fastest 5-second wind speed (tenths of meters per second) |
| `WSFG` | Peak gust wind speed (tenths of meters per second) |
| `WSFI` | Highest instantaneous wind speed (tenths of meters per second) |
| `WSFM` | Fastest mile wind speed (tenths of meters per second) |
| `SN*#` | Minimum soil temperature (tenths of degrees C); `*` is the ground cover code and `#` the depth code below |
| `SX*#` | Maximum soil temperature (tenths of degrees C), same codes |
| `WT**` | Weather type; `**` is a code below. A row means the type was observed: every WT value in 2020 is 1 (measured) |
| `WV**` | Weather in the vicinity; `**` is a code below |

Ground cover (`*`): `0` unknown; `1` grass; `2` fallow; `3` bare ground; `4` brome grass; `5` sod; `6` straw mulch; `7` grass muck; `8` bare muck.
Depth (`#`): `1` 5 cm; `2` 10 cm; `3` 20 cm; `4` 50 cm; `5` 100 cm; `6` 150 cm; `7` 180 cm.

Weather types (`WT**`): `01` Fog, ice fog, or freezing fog (may include heavy fog); `02` Heavy fog or heavy freezing fog (not always distinguished from fog); `03` Thunder; `04` Ice pellets, sleet, snow pellets, or small hail; `05` Hail (may include small hail); `06` Glaze or rime; `07` Dust, volcanic ash, blowing dust, blowing sand, or blowing obstruction; `08` Smoke or haze; `09` Blowing or drifting snow; `10` Tornado, waterspout, or funnel cloud; `11` High or damaging winds; `12` Blowing spray; `13` Mist; `14` Drizzle; `15` Freezing drizzle; `16` Rain (may include freezing rain, drizzle, and freezing drizzle); `17` Freezing rain; `18` Snow, snow pellets, snow grains, or ice crystals; `19` Unknown source of precipitation; `21` Ground fog; `22` Ice fog or freezing fog.

Weather in the vicinity (`WV**`): `01` Fog, ice fog, or freezing fog (may include heavy fog); `03` Thunder; `07` Ash, dust, sand, or other blowing obstruction; `18` Snow or ice crystals; `20` Rain or snow shower.

Each of the element codes in the bucket listing is defined above.
<!-- claim-check: every WT value in 2020 is 1
SELECT DATA_VALUE FROM read_parquet('s3://noaa-ghcn-pds/parquet/by_year/YEAR=2020/ELEMENT=WT*/*.parquet')
WHERE DATA_VALUE <> 1 LIMIT 1
-->

## Quirks

- `DATE` is a string. Compare it with strings such as `'20200101'`, or
  convert with `strptime(DATE, '%Y%m%d')`.
- Leave out `YEAR=1750` (`WHERE YEAR <> 1750`): NOAA's stale partition of
  rows dated 1750 for stations whose records start later.
- The multiday elements (`MDPR`, `MDSF`, `MDTX` and so on) hold totals
  over the number of days in the matching `DAPR`, `DASF`, `DATX` rows.
  A daily sum that ignores them misses precipitation reported as multiday
  totals.
- Item geometry is the bounding box of the stations whose inventory span
  covers the year, not of the rows in the files.

## Related collections

- [stations](../stations/AGENTS.md): names, coordinates and record spans; join on `ID`.
- [daily-by-station](../daily-by-station/AGENTS.md): the same values, one file per station and element.
