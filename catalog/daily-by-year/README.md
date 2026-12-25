# GHCN-Daily records by year

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/noaa-ghcn-daily/daily-by-year/collection.json) · [Source repository](https://github.com/portolan-mirrors/noaa-ghcn-daily) · [Report a problem](https://github.com/portolan-mirrors/noaa-ghcn-daily/issues) · [Hosting repository](https://source.coop/portolan-mirrors/noaa-ghcn-daily)

Every daily value in GHCN-Daily, the station archive that NOAA's National
Centers for Environmental Information (NCEI) compile, in the Parquet layout
that NOAA's Open Data Dissemination (NODD) program publishes in
`s3://noaa-ghcn-pds`. One file set per year and element, so a query for one
element over many stations and a few years reads only those files. The
record runs from 1763 to the current year and NOAA keeps adding to it. One
row is one station-day of one element: a daily maximum temperature, a
precipitation total, a snow depth.

This collection links NOAA's files in place. Each STAC item is one year, with
one asset per file (`TMAX_0`, `TMAX_1` and so on, since a large element
is split into parts). The items sit in one subcatalog per decade. Every year
item is also a row of [items.parquet](https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/daily-by-year/items.parquet),
and `partition:file_count` in the collection JSON gives the number of files.

## Read it

The whole archive is one glob,
`s3://noaa-ghcn-pds/parquet/by_year/YEAR=*/ELEMENT=*/*.parquet`, which DuckDB
reads as a Hive-partitioned table with `YEAR` and `ELEMENT` columns.
Narrow the glob to the years and elements you need:

```sql
SET s3_region = 'us-east-1';
SELECT YEAR, count(DISTINCT ID) AS stations_reporting_tmax
FROM read_parquet('s3://noaa-ghcn-pds/parquet/by_year/YEAR=19[0-9]0/ELEMENT=TMAX/*.parquet')
GROUP BY YEAR ORDER BY YEAR;
```

For one station, use the [by-station collection](../daily-by-station/README.md)
instead: these files carry no column statistics, so a filter on `ID` reads
every file it touches.

## Schema

| Column | Type | Meaning |
|---|---|---|
| `ID` | string | Station id; joins to `id` in the [stations](../stations/README.md) collection |
| `DATE` | string | `YYYYMMDD` |
| `DATA_VALUE` | int64 | The value in the element's unit (tenths of degrees C for TMAX and TMIN, tenths of mm for PRCP, mm for SNOW and SNWD) |
| `M_FLAG` | string | Measurement flag, such as `T` for a trace |
| `Q_FLAG` | string | Quality flag; null when the value passed every check |
| `S_FLAG` | string | Source of the value |
| `OBS_TIME` | string | Observation time `HHMM` where NOAA's station history has it |
| `YEAR`, `ELEMENT` | from the path | Hive partition keys |

The flag codes and the element codes are listed in [AGENTS.md](AGENTS.md).

## Known limitations

- `YEAR=1750` in NOAA's bucket holds rows dated 1750 for stations whose
  record starts much later, and NOAA last wrote it in January 2025, while
  every other year has been rewritten since. This collection has no item for
  it. The `YEAR=*` glob still reads it.
- The values are not homogenized. NCEI's metadata record says users "must
  consider whether the potential for changes in systematic bias might be
  important for their particular application."
- NOAA rewrites a year's files under new names. The item hrefs follow on the
  next daily sync, so for up to a day an href can return 404. The glob does
  not go stale.

## Source and license

Producer: NOAA NCEI ([product page](https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily)).
Parquet conversion and hosting: NOAA NODD on the
[Registry of Open Data on AWS](https://registry.opendata.aws/noaa-ghcn/),
whose field notes are [readme-by_year.txt](https://noaa-ghcn-pds.s3.amazonaws.com/readme-by_year.txt).
License: [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/legalcode),
per NOAA's statement on the registry page. Cite
[doi:10.7289/V5D21VHZ](https://doi.org/10.7289/V5D21VHZ). The items are
built from the bucket listing by the
[source repository](https://github.com/portolan-mirrors/noaa-ghcn-daily);
each file checksum is the object's MD5 ETag.
