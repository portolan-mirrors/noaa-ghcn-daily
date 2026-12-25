# NOAA GHCN-Daily: git-backed Portolan catalog

The tools and the tracked metadata of a [Portolan](https://www.portolan-sdi.org/)
catalog of NOAA's [Global Historical Climatology Network - Daily](https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily)
(GHCN-Daily), published on Source Cooperative:

- Catalog: <https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/catalog.json>
- [Open in the data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/noaa-ghcn-daily/catalog.json) · [Hosting page](https://source.coop/portolan-mirrors/noaa-ghcn-daily) · [Issues](https://github.com/portolan-mirrors/noaa-ghcn-daily/issues)
- Tracking issue: [portolan-data#122](https://github.com/portolan-sdi/portolan-data/issues/122)
- Contact: nissim@radiant.earth

The daily records are never copied. They stay in NOAA's Parquet in
`s3://noaa-ghcn-pds` (NODD, us-east-1), and the catalog links them in place.
The bucket gets only what this repository builds:

| Collection | Built here | Linked in place |
|---|---|---|
| `stations` | `stations.parquet` (GeoParquet) and `stations.pmtiles`, from `ghcnd-stations.txt` and `ghcnd-inventory.txt` | NOAA's four station files, as `source` assets |
| `daily-by-year` | one item per year, decade subcatalogs, `items.parquet` | every file under `parquet/by_year/`, with ETag MD5 checksums |
| `daily-by-station` | one STAC-GeoParquet index partition per network code, one item per partition | every file under `parquet/by_station/`, with ETag MD5 checksums |

The upload is about 100 MB: the station table and tiles, the indexes, and
`sync/listing.parquet`, the bucket listing the indexes were built from.

## How this mirror stays current

NOAA updates GHCN-Daily daily, and NODD rewrites the Parquet partitions under
new file names. `.github/workflows/sync.yml` runs every day with no one in the
loop:

1. **Probe.** `tools/sync.py` lists `parquet/by_year/` and
   `parquet/by_station/` (about 820 LIST requests, no data bytes) and HEADs
   the station and readme files. It fingerprints each year, each station
   network and the station files, and compares them with
   `tools/upstream.json`, the state committed by the last sync. When nothing
   differs the run stops there.
2. **Rebuild.** Otherwise it rebuilds the station table (the tiles only when
   the station files changed), the year items, the index partitions and the
   collection JSON, and stamps `updated` on each collection whose inputs
   changed. It refuses a listing in which one year or station holds files
   from two write batches, which means NOAA was mid-rewrite; the next run
   retries.
3. **Publish.** With the org-wide OIDC role
   (`arn:aws:iam::939788573396:role/source-coop-portolan-mirrors`, no
   secrets), `tools/upload_data.py` uploads only the data files whose bytes
   changed, then `tools/publish.py` only the changed JSON.
4. **Commit.** A separate job with `contents: write` and no cloud credentials
   commits `tools/upstream.json` and the tracked collection JSON.
5. **Verify** and **report.** The documented queries run against the bucket;
   a failure opens or comments on one `sync-failure` issue.

`.github/workflows/publish.yml` publishes a merged metadata change, and
`.github/workflows/docs-check.yml` reruns every documented query against the
live files each day.

## Rebuild by hand

```bash
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -r requirements.txt
# also on PATH: tippecanoe 2.82.0 and gpio (geoparquet-io 1.8.0)
env -u AWS_PROFILE .venv/bin/python tools/sync.py            # list, rebuild what changed
.venv/bin/python tools/render_thumbnail.py ../noaa-ghcn-daily-work/publish --port 13601  # chiitiler running
.venv/bin/python tools/build_catalog.py                      # refresh thumbnail checksums
python3 tests/run_all.py
eval "$(~/.cargo/bin/source-coop creds --format env)"
env -u AWS_PROFILE .venv/bin/python tools/upload_data.py --confirm
env -u AWS_PROFILE .venv/bin/python tools/publish.py --confirm
```

`tools/build_catalog.py --from-published` rebuilds the git-ignored item tree
from the published listing and station table, with no NOAA listing. CI does
that to check the tracked JSON.

## Layout

| Path | What |
|---|---|
| `catalog/` | The published catalog. Item JSON and decade subcatalogs are generated and git-ignored |
| `tools/` | `upstream.py` (listing), `build_stations.py`, `build_catalog.py`, `sync.py`, `render_thumbnail.py`, `icon.py`, `publish.py`, `upload_data.py` |
| `tests/` | `run_all.py` runs every gate: links, publish contract, STAC schemas, rashid, the stac-geoparquet indexes, change detection, documented queries |
| `docs/conformance.md` | Accepted validator findings and why |

## License

The code is under the repository [LICENSE](LICENSE). The data is NOAA's,
under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/legalcode)
as NOAA states on the [Registry of Open Data on AWS](https://registry.opendata.aws/noaa-ghcn/).
This catalog is not affiliated with or endorsed by NOAA.
