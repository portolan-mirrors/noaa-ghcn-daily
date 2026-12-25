# GHCN-Daily stations

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/noaa-ghcn-daily/stations/collection.json) · [Source repository](https://github.com/portolan-mirrors/noaa-ghcn-daily) · [Report a problem](https://github.com/portolan-mirrors/noaa-ghcn-daily/issues) · [Hosting repository](https://source.coop/portolan-mirrors/noaa-ghcn-daily)

The weather stations of GHCN-Daily, NOAA's archive of daily land-station
observations, as one GeoParquet table. A station is a place where someone, or
an instrument, recorded the weather once a day: an airport observing office,
a volunteer's rain gauge, a mountain snow sensor, the thermometer in New
York's Central Park that has reported since 1869. NOAA's National Centers
for Environmental Information (NCEI) list them in `ghcnd-stations.txt` and
record which elements each one measured, and in which years, in
`ghcnd-inventory.txt`. This table joins the two, so you can
find stations by place, by what they measure and by how long their record
runs, before you read any daily data.

The row count is `table:row_count` in the collection JSON: one row per line
of `ghcnd-stations.txt`. Stations sit on every continent. Their density
follows national networks, not climate: the United States holds the most, and
large parts of Africa and Asia hold few.
<!-- claim-check: the United States has the most stations
SELECT country_code FROM (SELECT country_code, count(*) AS n
  FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/stations/stations.parquet')
  GROUP BY 1 ORDER BY n DESC LIMIT 1) WHERE country_code <> 'US'
-->

## Quickstart

Countries by the number of stations that still report temperature:

```sql
SELECT country, count(*) AS stations
FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/stations/stations.parquet')
WHERE has_temperature AND last_year >= 2025
GROUP BY country ORDER BY stations DESC LIMIT 10;
```

The [AGENTS.md](AGENTS.md) guide has spatial queries and the join to the
daily records.

## Schema

| Column | Meaning |
|---|---|
| `id` | 11-character station id. First two characters: FIPS country code. Third: network code |
| `name`, `country`, `state`, `state_name` | Station name as NOAA writes it (upper case), country, and U.S. state or Canadian province |
| `network_code`, `network` | The numbering system of the id, decoded from readme.txt section IV |
| `elevation_m` | Metres; null where NOAA has none |
| `gsn`, `hcn_crn`, `wmo_id` | GCOS Surface Network member, U.S. HCN or CRN member, WMO number |
| `first_year`, `last_year`, `record_years` | Span of unflagged data over all elements |
| `element_count`, `elements` | The elements in the inventory |
| `has_temperature` | The inventory lists TMAX or TMIN |
| `prcp_*`, `snow_*`, `snwd_*`, `tmax_*`, `tmin_*` | First and last year of each core element |
| `by_station_files` | Element files NOAA publishes for the station under `parquet/by_station/` |
| `geometry` | Point, OGC:CRS84 |

Full descriptions are in `table:columns` on the data asset.

## Maps

Three styles over the point tiles: the default colours stations by the last
year of data, so active stations stand out from historic ones; one by length
of record; one by whether the station measures temperature.

## Known limitations

- First and last years are of unflagged data, per readme.txt section VII. A
  station's raw record can run past them.
- `record_years` is a span. A station with a 40-year gap still counts the gap.
- Stations that `ghcnd-inventory.txt` omits have null spans and an empty
  element list.
- Coordinates are as NOAA lists them now. NOAA does not publish a station's
  earlier locations in these files, so a long record can include moves.

## Source and license

Producer: NOAA NCEI. Source files:
[ghcnd-stations.txt](https://noaa-ghcn-pds.s3.amazonaws.com/ghcnd-stations.txt),
[ghcnd-inventory.txt](https://noaa-ghcn-pds.s3.amazonaws.com/ghcnd-inventory.txt),
[ghcnd-countries.txt](https://noaa-ghcn-pds.s3.amazonaws.com/ghcnd-countries.txt)
and [ghcnd-states.txt](https://noaa-ghcn-pds.s3.amazonaws.com/ghcnd-states.txt),
described in [readme.txt](https://noaa-ghcn-pds.s3.amazonaws.com/readme.txt).
License: [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/legalcode),
per NOAA's statement on the [Registry of Open Data on AWS](https://registry.opendata.aws/noaa-ghcn/).
Cite [doi:10.7289/V5D21VHZ](https://doi.org/10.7289/V5D21VHZ). Built by
`tools/build_stations.py` in the
[source repository](https://github.com/portolan-mirrors/noaa-ghcn-daily),
which rebuilds the table whenever NOAA changes these files.
