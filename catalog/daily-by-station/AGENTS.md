# Agent guide: GHCN-Daily records by station

NOAA's `parquet/by_station/STATION=<id>/ELEMENT=<code>/` files in
`s3://noaa-ghcn-pds` (us-east-1, anonymous), linked in place, plus a station
index under `index/network=<code>/items.parquet` in this collection. Each
station has at most one file per element, holding its whole record.
<!-- claim-check: one file per station and element
SELECT key FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/sync/listing.parquet')
WHERE layout = 'by_station' AND part > 0 LIMIT 1
-->

## Find a station's files

The network code is `substr(id, 3, 1)`, so one station's row is in one
known partition. To search every partition at once, glob them through the
bucket behind Source Cooperative (HTTPS cannot list), and DuckDB adds the
`network` column from the path:

```sql
SET s3_region = 'us-west-2';
SELECT network, id, title, start_datetime, end_datetime, assets.PRCP.href AS prcp_url
FROM read_parquet('s3://us-west-2.opendata.source.coop/portolan-mirrors/noaa-ghcn-daily/daily-by-station/index/network=*/items.parquet')
WHERE id IN ('USW00094728', 'GME00127786', 'ASN00066062');
```

## Read a record

Over HTTPS with the URL from the index (the TMAX file of Central Park, the
hottest day of each recent year):

```sql
SET VARIABLE tmax_url = (
  SELECT assets.TMAX.href
  FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/daily-by-station/index/network=W/items.parquet')
  WHERE id = 'USW00094728');
SELECT substr(DATE, 1, 4) AS year, round(max(DATA_VALUE) / 10, 1) AS hottest_day_c
FROM read_parquet(getvariable('tmax_url'))
WHERE Q_FLAG IS NULL AND DATE >= '20150101'
GROUP BY year ORDER BY year;
```

Or through S3 with a prefix glob, which needs no index and never goes stale.
Several elements of one station at once:

```sql
SET s3_region = 'us-east-1';
SELECT ELEMENT, count(*) AS days, min(DATE) AS first_day, max(DATE) AS last_day
FROM read_parquet('s3://noaa-ghcn-pds/parquet/by_station/STATION=USW00094728/ELEMENT=*/*.parquet',
                  union_by_name = true)
WHERE ELEMENT IN ('TMAX', 'TMIN', 'PRCP', 'SNOW', 'SNWD')
GROUP BY ELEMENT ORDER BY ELEMENT;
```

Do not glob `STATION=*`: that lists hundreds of thousands of objects before
reading a byte. Use the by-year collection for many stations.

## Quirks

- Each file stores `ELEMENT` and `STATION` as columns as well as in its path.
  DuckDB reads them without a conflict.
- Units are the element's: TMAX in tenths of degrees C, PRCP in tenths of
  mm, SNOW and SNWD in mm. The full code list is in the
  [by-year guide](../daily-by-year/AGENTS.md#element-codes).
- An index row's span is the inventory's span of unflagged data, which can be
  shorter than the file.
- Some by_station files are older than the rest, because NOAA did not rewrite
  those stations in its latest pass. `last_modified` in the published listing
  shows them:

```sql
SELECT station, max(last_modified) AS written
FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/sync/listing.parquet')
WHERE layout = 'by_station'
GROUP BY station ORDER BY written LIMIT 10;
```

- by_station folders whose id is not in the station table have no index row:

```sql
SELECT DISTINCT l.station
FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/sync/listing.parquet') l
ANTI JOIN read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/stations/stations.parquet') s
  ON s.id = l.station
WHERE l.layout = 'by_station'
ORDER BY 1;
```

## Related collections

- [stations](../stations/AGENTS.md): find stations by place and record length; join `id`.
- [daily-by-year](../daily-by-year/AGENTS.md): the flags, the element codes, and many stations at once.
