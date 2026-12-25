# Agent guide: GHCN-Daily stations

`stations.parquet` is GeoParquet 1.1 with a `bbox` covering column, sorted
on a Hilbert curve, in OGC:CRS84 (longitude, latitude in degrees). Distances
need a spherical function such as `ST_Distance_Sphere`, which returns metres.

## Join to the daily records

`id` is unique here and equals `ID` in every daily record file. Join on it.
`substr(id, 3, 1)` is the network code, which names the station's partition
of the by-station index (`index/network=<code>/items.parquet`).

## Recipes

Long temperature records in one country, for normals or trend work:

```sql
SELECT id, name, tmax_first_year, tmax_last_year, elevation_m
FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/stations/stations.parquet')
WHERE country_code = 'SW' AND tmax_first_year <= 1900 AND tmax_last_year >= 2025
ORDER BY tmax_first_year;
```

Stations inside a bounding box, read with row-group skipping on `bbox`:

```sql
SELECT id, name, network, last_year
FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/stations/stations.parquet')
WHERE bbox.xmin BETWEEN 2.2 AND 2.5 AND bbox.ymin BETWEEN 48.8 AND 48.95
ORDER BY last_year DESC;
```

Which elements each network records most, from the `elements` list:

```sql
SELECT network_code, element, count(*) AS stations
FROM (SELECT network_code, unnest(elements) AS element
      FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/stations/stations.parquet'))
GROUP BY network_code, element
QUALIFY row_number() OVER (PARTITION BY network_code ORDER BY stations DESC) <= 3
ORDER BY network_code, stations DESC;
```

## Quirks

- `name` is upper case and abbreviated as NOAA writes it (`NY CITY CNTRL PARK`).
  Match names with `ILIKE`, and prefer `id`.
- `country_code` is FIPS 10-4, not ISO 3166: `AS` is Australia, `SW` is
  Sweden, `GM` is Germany, `UK` is the United Kingdom.
- `elevation_m` is null, not -999.9, where NOAA has no elevation.
- `first_year` and the core-element years count unflagged data only.
- `has_temperature` is false for most stations: about two thirds of GHCN-Daily
  stations measure precipitation only, as NOAA's AWS registry entry says.
- `by_station_files` is 0 for listed stations that have no by_station files;
  their records are only in by_year, if anywhere.
<!-- claim-check: elevation never carries the -999.9 missing value
SELECT id FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/stations/stations.parquet')
WHERE elevation_m = -999.9 LIMIT 1
-->
<!-- claim-check: id is unique
SELECT id FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/stations/stations.parquet')
GROUP BY id HAVING count(*) > 1
-->

## Tiles and styles

`stations.pmtiles` has one layer, `stations`, at zooms 0 to 8, with every
station from zoom 4 and the densest thinned below. The tiles carry `id`,
`name`, `country`, `network_code`, `elevation_m`, `first_year`, `last_year`,
`record_years`, `element_count` and `has_temperature`. The three styles in
`styles/` read `last_year`, `record_years` and `has_temperature`.

## Provenance

Built by `tools/build_stations.py` from the four NOAA files linked as
`source` assets. The build fails unless the row count equals the line count
of `ghcnd-stations.txt`, every id is unique, every inventory id is in the
station list and every network code is one readme.txt defines.
