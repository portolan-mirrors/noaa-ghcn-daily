# Agent guide: NOAA GHCN-Daily station records

Every claim here is quoted from NOAA's documentation or measured from the
data, and every query below was run against the published files. The root is
`https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/catalog.json`.

## What is here

| Collection | Rows or files | Read it for |
|---|---|---|
| `stations` | One GeoParquet row per station in `ghcnd-stations.txt` | Where stations are, what they measure, and since when |
| `daily-by-year` | NOAA's files under `parquet/by_year/YEAR=<y>/ELEMENT=<code>/` | Many stations over a period |
| `daily-by-station` | NOAA's files under `parquet/by_station/STATION=<id>/ELEMENT=<code>/` | One station's whole record |

The daily records are NOAA's files in `s3://noaa-ghcn-pds` (us-east-1,
public, no credentials). This catalog hosts only the station table, its
tiles and the indexes. Each collection's [AGENTS.md](stations/AGENTS.md) has
its own recipes: [stations](stations/AGENTS.md),
[daily-by-year](daily-by-year/AGENTS.md),
[daily-by-station](daily-by-station/AGENTS.md).

## The join key

The 11-character station id joins everything. It is `id` in the station
table and in the station index rows, and `ID` (also `STATION` in by_station
files) in the daily records. It is unique in the station table. Its first two
characters are the FIPS country code and the third is the network code
(readme.txt section IV), so `substr(id, 3, 1)` names the index partition a
station is in.

## Values and units

`DATA_VALUE` is an integer in the element's unit, as NOAA stores it:

- TMAX, TMIN, TAVG and other temperatures are in tenths of degrees C. Divide by 10.
- PRCP is in tenths of mm. Divide by 10 for mm.
- SNOW (snowfall) and SNWD (snow depth) are in mm. Do not divide.

Every element code and unit is in
[daily-by-year/AGENTS.md](daily-by-year/AGENTS.md#element-codes), quoted from
[readme.txt](https://noaa-ghcn-pds.s3.amazonaws.com/readme.txt) section III.
`DATE` is a `YYYYMMDD` string, not a date. Missing days are absent rows: the
Parquet files hold no -9999 values.
<!-- claim-check: no -9999 missing-value markers in a sample year
SELECT count(*) FROM read_parquet('s3://noaa-ghcn-pds/parquet/by_year/YEAR=1763/ELEMENT=*/*.parquet')
WHERE DATA_VALUE = -9999 HAVING count(*) > 0
-->

`Q_FLAG` is null when a value passed every quality check. Filter
`Q_FLAG IS NULL` unless you want the values NOAA flagged.

## Quirks that give wrong answers

- **Values are tenths.** Forgetting `/ 10` gives a July maximum of 295 degrees.
- **The by_year files have no column statistics** and hold 500,000-row row
  groups, so a filter on `ID` cannot skip anything: reading one station from
  by_year scans every file of each year. Read one station from by_station.
- **File names change when NOAA rewrites a partition.** Each name starts
  with a write id. The indexes are rebuilt daily from the bucket listing, but
  between NOAA's rewrite and the next sync an indexed URL can return 404. The
  `s3://` globs never go stale.
- **`YEAR=1750` is junk.** It holds rows dated 1750 for stations whose
  record starts centuries later, and NOAA last wrote it in January 2025. This
  catalog leaves it out, but the glob `YEAR=*` reads it. Add `WHERE YEAR <> 1750`.
- **First and last year are of unflagged data** (readme.txt section VII), and
  `record_years` is a span, not a count of years with data.
- **S-flag `S` values** come from the Global Summary of the Day. NOAA's
  readme warns that they "may differ significantly from 'true' daily data,
  particularly for precipitation".
- **Not homogenized.** NCEI's metadata record states: "GHCNd data have not
  been homogenized to account for the potential artifacts associated with the
  various reporting practices at stations." Station moves and instrument
  changes are still in the series.

## Recipes

Tested with DuckDB 2.0.1 and its `httpfs` and `spatial` extensions. The
spatial recipe sets `geometry_always_xy`, which older releases do not have.
A query on `s3://noaa-ghcn-pds` needs `SET s3_region = 'us-east-1'` and no
credentials.

Stations near a point that recorded TMAX through the whole 1991 to 2020
normals period, nearest first:

```sql
INSTALL spatial; LOAD spatial;
SET geometry_always_xy = true;
SELECT id, name, tmax_first_year, tmax_last_year,
       round(ST_Distance_Sphere(geometry, ST_Point(-73.97, 40.78)) / 1000, 1) AS km
FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/stations/stations.parquet')
WHERE tmax_first_year <= 1991 AND tmax_last_year >= 2020
  AND ST_Distance_Sphere(geometry, ST_Point(-73.97, 40.78)) < 25000
ORDER BY km;
```

Then one station's record, from its by_station file. The index row gives the
URL:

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

Many stations at once: the hottest 2025 maximum at Australian stations,
joining a by_year partition (read through the `s3://` glob) to the station
table:

```sql
SET s3_region = 'us-east-1';
SELECT s.id, s.name, round(max(d.DATA_VALUE) / 10, 1) AS tmax_c
FROM read_parquet('s3://noaa-ghcn-pds/parquet/by_year/YEAR=2025/ELEMENT=TMAX/*.parquet') d
JOIN read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/stations/stations.parquet') s
  ON s.id = d.ID
WHERE s.country_code = 'AS' AND d.Q_FLAG IS NULL
GROUP BY s.id, s.name ORDER BY tmax_c DESC LIMIT 5;
```

## Structure

The root links three collections. `daily-by-year` groups its year items in
decade subcatalogs. `daily-by-station` has one item per station network
code, each pointing at a STAC-GeoParquet partition of station rows. All hrefs
inside the catalog are relative. The upstream data hrefs are absolute HTTPS
URLs on `noaa-ghcn-pds.s3.amazonaws.com`, which answers range requests and
sends CORS headers.

The listing every index was built from is published as
`https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/sync/listing.parquet`:
one row per Parquet object, with `key`, `size`, `etag` and `last_modified`.
