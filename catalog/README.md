# NOAA GHCN-Daily station records

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/noaa-ghcn-daily/catalog.json) · [Source repository](https://github.com/portolan-mirrors/noaa-ghcn-daily) · [Report a problem](https://github.com/portolan-mirrors/noaa-ghcn-daily/issues) · [Hosting repository](https://source.coop/portolan-mirrors/noaa-ghcn-daily)

The [Global Historical Climatology Network - Daily](https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily)
(GHCN-Daily) is NOAA's archive of daily weather observations from land
stations. NOAA's National Centers for Environmental Information (NCEI) merge
records from national weather services, volunteer networks and historical
archives, run one suite of quality checks over them, and update the archive
as new reports arrive. The record starts in 1763. According to the [AWS registry entry](https://registry.opendata.aws/noaa-ghcn/),
about two thirds of the stations measure precipitation only.
<!-- claim-check: precipitation-only share is near two thirds
SELECT share FROM (SELECT avg(CASE WHEN has_temperature THEN 0 ELSE 1 END) AS share
  FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/stations/stations.parquet'))
WHERE share NOT BETWEEN 0.6 AND 0.75
-->

This catalog mirrors GHCN-Daily without copying it. The daily records stay
in the Parquet files that NOAA's Open Data Dissemination (NODD) program
publishes in `s3://noaa-ghcn-pds` on the Registry of Open Data on AWS. The
catalog adds what that bucket lacks: a station table you can map and filter,
and indexes that give the exact URL, size and MD5 of every Parquet file.

| Collection | What it holds | Docs |
|---|---|---|
| [GHCN-Daily stations](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/noaa-ghcn-daily/stations/collection.json) | One GeoParquet row per station: location, elevation, networks, the elements it records, and first and last year of data. Point tiles and three styles. | [README](stations/README.md) · [AGENTS](stations/AGENTS.md) |
| [GHCN-Daily records by year](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/noaa-ghcn-daily/daily-by-year/collection.json) | NOAA's year-and-element Parquet partitions, one STAC item per year, grouped by decade. Use it for many stations over a period. | [README](daily-by-year/README.md) · [AGENTS](daily-by-year/AGENTS.md) |
| [GHCN-Daily records by station](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/noaa-ghcn-daily/daily-by-station/collection.json) | NOAA's station-and-element Parquet partitions, indexed by station. Use it for one station's whole record. | [README](daily-by-station/README.md) · [AGENTS](daily-by-station/AGENTS.md) |

Agents and scripts should start at [AGENTS.md](AGENTS.md), which has the join
key, the units and the tested queries.

## Quickstart

The mean July maximum temperature at New York's Central Park (station
`USW00094728`) over the 1991 to 2020 normals period, read from NOAA's file
over HTTPS. The first statement looks up the file URL in this catalog's
station index:

```sql
SET VARIABLE tmax_url = (
  SELECT assets.TMAX.href
  FROM read_parquet('https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/daily-by-station/index/network=W/items.parquet')
  WHERE id = 'USW00094728');
SELECT round(avg(DATA_VALUE) / 10, 1) AS mean_july_tmax_c, count(*) AS days
FROM read_parquet(getvariable('tmax_url'))
WHERE DATE BETWEEN '19910101' AND '20201231'
  AND substr(DATE, 5, 2) = '07'
  AND Q_FLAG IS NULL;
```

This returned 29.5 °C over 930 days when it was tested: every July day of
the 30 years has a value that passed NOAA's checks. TMAX is stored in tenths
of degrees C, so the query divides by 10.
<!-- claim-check: the Central Park July mean is near 29.5 C over 930 days
SELECT m FROM (SELECT avg(DATA_VALUE) / 10 AS m, count(*) AS n
  FROM read_parquet('s3://noaa-ghcn-pds/parquet/by_station/STATION=USW00094728/ELEMENT=TMAX/*.parquet')
  WHERE DATE BETWEEN '19910101' AND '20201231' AND substr(DATE, 5, 2) = '07' AND Q_FLAG IS NULL)
WHERE m NOT BETWEEN 29.0 AND 30.0 OR n <> 930
-->

## What it is for, and what it is not

NCEI's [metadata record](https://www.ncei.noaa.gov/metadata/geoportal/rest/metadata/item/gov.noaa.ncdc:C00861/xml) says GHCN-Daily "was developed to
meet the needs of climate analysis and monitoring studies that require data
at a sub-monthly time resolution (e.g., assessments of the frequency of heavy
rainfall, heat wave duration, etc.)".

The same record sets the limit: "GHCNd data have not been homogenized to
account for the potential artifacts associated with the various reporting
practices at stations", and the stations "were not managed to meet the
desired standards for climate monitoring". A station move, a new instrument
or a change of observing time can shift a series without any flag. Do not
read a trend straight off one station's raw record: check it against
neighbouring stations, or use a homogenized product. The quality flags catch
bad values, not such shifts.

Coverage follows national networks, not climate. The station table shows
where the stations are and how long each record runs; check it before you
treat an area as well observed.

## License and citation

NOAA states on the [Registry of Open Data on AWS](https://registry.opendata.aws/noaa-ghcn/)
that NOAA data disseminated through NODD is available under the
[CC0 1.0 Universal Public Domain Dedication](https://creativecommons.org/publicdomain/zero/1.0/legalcode).
NOAA requests attribution for unaltered data and does not permit anyone to
state or imply endorsement by or affiliation with NOAA. This catalog is not
affiliated with NOAA. NCEI asks users to cite the dataset as Menne, M.J., et
al. (2012): Global Historical Climatology Network - Daily (GHCN-Daily),
Version 3, [doi:10.7289/V5D21VHZ](https://doi.org/10.7289/V5D21VHZ), with the
version used and the access date, and the overview article
[Menne et al. (2012)](https://doi.org/10.1175/JTECH-D-11-00103.1).

## Provenance

Producer: NOAA NCEI. Parquet conversion and hosting of the records: NOAA
NODD on AWS (`s3://noaa-ghcn-pds`, us-east-1). Catalog host: Portolan
Mirrors on Source Cooperative (contact nissim@radiant.earth). The station
table is built from NOAA's `ghcnd-stations.txt` and `ghcnd-inventory.txt`.
The indexes are built from the bucket listing, and each file checksum is the
object's MD5 ETag. A scheduled job in the
[source repository](https://github.com/portolan-mirrors/noaa-ghcn-daily)
lists the bucket every day and republishes only what changed. Each
collection's `updated` field records the last sync that changed it.
