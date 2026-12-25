# GHCN-Daily records by station

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/noaa-ghcn-daily/daily-by-station/collection.json) · [Source repository](https://github.com/portolan-mirrors/noaa-ghcn-daily) · [Report a problem](https://github.com/portolan-mirrors/noaa-ghcn-daily/issues) · [Hosting repository](https://source.coop/portolan-mirrors/noaa-ghcn-daily)

The same GHCN-Daily records as the [by-year collection](../daily-by-year/README.md),
in NOAA's other Parquet layout: one file per station and element, holding
that station's whole record of that element. The record of a long-running
station, such as New York's Central Park since 1869, is one small file per
element. This is the layout to use for climate statistics at a place: a
monthly mean, a 30-year normal, a record high.

NOAA's Open Data Dissemination (NODD) program publishes these files in
`s3://noaa-ghcn-pds/parquet/by_station/` and this collection links them in
place. Because each file name starts with a write id that changes when NOAA
rewrites it, this collection adds a station index: one STAC-GeoParquet row per
station with the URL, size and MD5 of each of its element files, in one
partition per station network code (the third character of the station id).
Each partition is one STAC item; its row count is its `table:row_count`.

## Quickstart

The mean July maximum temperature at Central Park, 1991 to 2020. The first
statement finds the TMAX file in the index; the second reads it:

```sql
SET VARIABLE tmax_url = (
  SELECT assets.TMAX.href
  FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/daily-by-station/index/network=W/items.parquet')
  WHERE id = 'USW00094728');
SELECT round(avg(DATA_VALUE) / 10, 1) AS mean_july_tmax_c, count(*) AS days
FROM read_parquet(getvariable('tmax_url'))
WHERE DATE BETWEEN '19910101' AND '20201231' AND substr(DATE, 5, 2) = '07' AND Q_FLAG IS NULL;
```

It returned 29.5 °C over 930 days when tested: every July day of the 30
years has a value that passed NOAA's checks.
<!-- claim-check: the Central Park July mean is near 29.5 C over 930 days
SELECT m FROM (SELECT avg(DATA_VALUE) / 10 AS m, count(*) AS n
  FROM read_parquet('s3://noaa-ghcn-pds/parquet/by_station/STATION=USW00094728/ELEMENT=TMAX/*.parquet')
  WHERE DATE BETWEEN '19910101' AND '20201231' AND substr(DATE, 5, 2) = '07' AND Q_FLAG IS NULL)
WHERE m NOT BETWEEN 29.0 AND 30.0 OR n <> 930
-->

## Schema

Each data file has the by-year columns (`ID`, `DATE`, `DATA_VALUE`, `M_FLAG`,
`Q_FLAG`, `S_FLAG`, `OBS_TIME`) plus `ELEMENT` and `STATION`, which repeat the
path. Units and flags are in the [by-year agent guide](../daily-by-year/AGENTS.md).
Each index row has the station `id`, its point geometry, `title` (the station
name), the span of its record as `start_datetime` and `end_datetime`, and an
`assets` struct with one field per element, such as `assets.TMAX.href`.

## Known limitations

- Index rows exist only for stations in `ghcnd-stations.txt`. NOAA's bucket
  also holds by_station folders for a few ids that the station list no longer
  has. They have no coordinates, so they are left out; AGENTS.md has the
  query that lists them.
- Some listed stations have no by_station files. Their `by_station_files` is
  0 in the station table.
- NOAA rewrites the files under new names. The index follows at the next
  daily sync, so an index URL can return 404 for up to a day. The `s3://`
  prefix `STATION=<id>/ELEMENT=<code>/` never goes stale.
- For stations the inventory omits, the time span comes from the first and
  last `DATE` in their files.

## Source and license

Producer: NOAA NCEI ([product page](https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily)).
Parquet conversion and hosting: NOAA NODD on the
[Registry of Open Data on AWS](https://registry.opendata.aws/noaa-ghcn/);
field notes in [readme-by_station.txt](https://noaa-ghcn-pds.s3.amazonaws.com/readme-by_station.txt).
License: [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/legalcode),
per NOAA's statement on the registry page. Cite
[doi:10.7289/V5D21VHZ](https://doi.org/10.7289/V5D21VHZ). The index is built
from the bucket listing by the
[source repository](https://github.com/portolan-mirrors/noaa-ghcn-daily);
each checksum is the object's MD5 ETag.
