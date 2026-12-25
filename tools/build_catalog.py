#!/usr/bin/env python3
"""Write every STAC object of the catalog from the upstream listing.

Reads:
  <work>/listing.parquet        tools/upstream.py
  <work>/heads.json             tools/upstream.py
  <work>/stations-stats.json    tools/build_stations.py
  <data>/stations/stations.parquet
  tools/upstream.json           sync state: fingerprints and sync times

Writes, under catalog/ (tracked in git):
  catalog.json and the three collection.json files
and, under catalog/ but git-ignored, because they change with every upstream
rewrite:
  daily-by-year/<decade>/catalog.json, README.md, AGENTS.md
  daily-by-year/<decade>/<year>/<year>.json      one item per year
  daily-by-station/network-<code>/network-<code>.json   one item per network
and, under <data> (uploaded by tools/upload_data.py):
  daily-by-year/items.parquet                    stac-geoparquet of the year items
  daily-by-station/index/network=<code>/items.parquet   one row per station
  sync/listing.parquet                           the listing this build used, with
                                                 heads.json, stations-stats.json
                                                 and spans.json in its metadata

Nothing reads a data byte of the daily records except, for the few stations
the inventory omits, the DATE column of their by_station files (to give those
index rows a time span).

The hand-written README.md and AGENTS.md files and the styles are inputs.
Run with --from-published to rebuild from the published listing and station
table instead of a fresh listing; CI does this to check the tracked JSON.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ghcn import (  # noqa: E402
    BY_YEAR, EXCLUDED_YEARS, HOSTING_PAGE, NETWORKS, PUBLIC_BASE, REPO, UPSTREAM_HTTPS,
    browser_url, element_description, md5_multihash,
)

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
STATE = ROOT / "tools" / "upstream.json"

STAC = "1.1.0"
PORTOLAN = "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json"
EXT = {
    "file": "https://stac-extensions.github.io/file/v2.1.0/schema.json",
    "table": "https://stac-extensions.github.io/table/v1.2.0/schema.json",
    "partition": "https://schemas.portolan-sdi.org/incubating/partition/v1.0.0/schema.json",
    "contacts": "https://stac-extensions.github.io/contacts/v1.0.0/schema.json",
    "web-map-links": "https://stac-extensions.github.io/web-map-links/v1.3.0/schema.json",
}
PARQUET = "application/vnd.apache.parquet"
JSON = "application/json"
HTML = "text/html"
MD = "text/markdown"

LICENSE = "CC0-1.0"
CC0 = "https://creativecommons.org/publicdomain/zero/1.0/legalcode"
NCEI_PAGE = "https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily"
AWS_REGISTRY = "https://registry.opendata.aws/noaa-ghcn/"
NODD_PREFIX_README = "https://github.com/NOAA-Big-Data-Program/nodd-data-docs/blob/main/GHCN-D/Readme.md"
DATASET_DOI = "https://doi.org/10.7289/V5D21VHZ"
PAPER_DOI = "https://doi.org/10.1175/JTECH-D-11-00103.1"
ISO_RECORD = ("https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso"
              "?id=gov.noaa.ncdc:C00861;view=xml")
ATTRIBUTION = ("Menne, M.J., et al. (2012): Global Historical Climatology Network - Daily "
               "(GHCN-Daily), Version 3. NOAA National Climatic Data Center. doi:10.7289/V5D21VHZ")

PROVIDERS = [
    {"name": "NOAA National Centers for Environmental Information (NCEI)",
     "roles": ["producer", "processor", "licensor"], "url": NCEI_PAGE,
     "description": "Compiles GHCN-Daily from its sources, runs the quality assurance checks, and "
                    "publishes the station files and the daily records."},
    {"name": "NOAA Open Data Dissemination (NODD) Program",
     "roles": ["processor"], "url": AWS_REGISTRY,
     "description": "Converts the records to the Hive-partitioned Parquet in "
                    "s3://noaa-ghcn-pds and keeps them in step with NCEI's updates."},
    {"name": "Portolan Mirrors", "roles": ["host"], "url": HOSTING_PAGE,
     "email": "nissim@radiant.earth",
     "description": "Maintains this catalog: the station table and tiles, the partition "
                    "indexes, the STAC metadata and the documentation. It hosts none of the "
                    "daily records."},
]
CONTACTS = [{
    "name": "Portolan Mirrors", "organization": "Portolan Mirrors",
    "emails": [{"value": "nissim@radiant.earth"}],
    "links": [{"rel": "about", "href": HOSTING_PAGE, "type": HTML}],
    "roles": ["host", "maintainer"],
}]
KEYWORDS = ["weather stations", "climate", "daily observations", "temperature", "precipitation",
            "snow", "GHCN-Daily", "NOAA", "NCEI"]

# The columns of every by_year file (readme-by_year.txt, and the files' own
# Parquet schema). Hive adds YEAR and ELEMENT from the path.
DAILY_COLUMNS = [
    {"name": "ID", "type": "string",
     "description": "11-character station id: FIPS country code (2), network code (1), station "
                    "number (8). Join key to `id` in the stations collection."},
    {"name": "DATE", "type": "string",
     "description": "Observation date as an 8-character `YYYYMMDD` string, not a DATE type."},
    {"name": "DATA_VALUE", "type": "int64",
     "description": "The value, in the element's unit. TMAX, TMIN and other temperatures are "
                    "tenths of degrees C, PRCP is tenths of mm, SNOW and SNWD are mm. Divide by "
                    "10 for degrees C or mm."},
    {"name": "M_FLAG", "type": "string",
     "description": "Measurement flag, null when blank. For example `T` is a trace of "
                    "precipitation, snowfall or snow depth (readme.txt section III)."},
    {"name": "Q_FLAG", "type": "string",
     "description": "Quality flag, null when the value passed every quality check. Any other "
                    "letter names the check it failed, such as `D` duplicate, `I` internal "
                    "consistency, `O` climatological outlier, `X` bounds (readme.txt section III)."},
    {"name": "S_FLAG", "type": "string",
     "description": "Source flag: the source of the value, such as `0` U.S. Cooperative Summary "
                    "of the Day or `S` Global Summary of the Day (readme.txt section III)."},
    {"name": "OBS_TIME", "type": "string",
     "description": "Observation time `HHMM` from NOAA's HOMR station history, mostly for U.S. "
                    "Cooperative observers. Null when unknown."},
]
BY_YEAR_COLUMNS = DAILY_COLUMNS + [
    {"name": "YEAR", "type": "int64", "description": "Hive partition key from the path `YEAR=<y>`."},
    {"name": "ELEMENT", "type": "string",
     "description": "Hive partition key from the path `ELEMENT=<code>`: the element code. See "
                    "AGENTS.md for every code and its unit."},
]
BY_STATION_COLUMNS = DAILY_COLUMNS + [
    {"name": "ELEMENT", "type": "string",
     "description": "The element code, stored in the file and repeated in the path "
                    "`ELEMENT=<code>`."},
    {"name": "STATION", "type": "string",
     "description": "The station id, stored in the file and repeated in the path "
                    "`STATION=<id>`. Equal to `ID`."},
]

STATION_COLUMNS = [
    ("id", "string", "11-character GHCN-Daily station id. Join key to `ID` in the daily records."),
    ("name", "string", "Station name as NOAA writes it in ghcnd-stations.txt, upper case."),
    ("country_code", "string", "FIPS 10-4 country code: the first two characters of `id`."),
    ("country", "string", "Country name from ghcnd-countries.txt."),
    ("state", "string", "U.S. state or Canadian province postal code, for those stations only."),
    ("state_name", "string", "State or province name from ghcnd-states.txt."),
    ("network_code", "string", "The third character of `id`: the numbering system the station id "
                               "comes from (readme.txt section IV), decoded in `network`."),
    ("network", "string", "Meaning of `network_code` per readme.txt section IV."),
    ("elevation_m", "double", "Elevation in metres. Null where NOAA writes the missing value -999.9."),
    ("gsn", "boolean", "True for a GCOS Surface Network (GSN) station, false otherwise."),
    ("hcn_crn", "string", "`HCN` for a U.S. Historical Climatology Network station, `CRN` for a "
                          "U.S. Climate Reference Network or Regional Climate Network station, "
                          "otherwise null."),
    ("wmo_id", "string", "WMO station number, null when the station has none or none is matched."),
    ("first_year", "int32", "First year of unflagged data for any element (ghcnd-inventory.txt). "
                            "Null for stations the inventory omits."),
    ("last_year", "int32", "Last year of unflagged data for any element (ghcnd-inventory.txt)."),
    ("record_years", "int32", "`last_year - first_year + 1`. A span, not a count of years with "
                              "data: gaps are not subtracted."),
    ("element_count", "int32", "Number of distinct elements the inventory lists for the station."),
    ("elements", "list<string>", "The element codes the inventory lists, sorted; empty for a station the inventory omits."),
    ("has_temperature", "boolean", "True when the inventory lists TMAX or TMIN."),
    ("prcp_first_year", "int32", "First year of unflagged PRCP (precipitation)."),
    ("prcp_last_year", "int32", "Last year of unflagged PRCP."),
    ("snow_first_year", "int32", "First year of unflagged SNOW (snowfall)."),
    ("snow_last_year", "int32", "Last year of unflagged SNOW."),
    ("snwd_first_year", "int32", "First year of unflagged SNWD (snow depth)."),
    ("snwd_last_year", "int32", "Last year of unflagged SNWD."),
    ("tmax_first_year", "int32", "First year of unflagged TMAX (maximum temperature)."),
    ("tmax_last_year", "int32", "Last year of unflagged TMAX."),
    ("tmin_first_year", "int32", "First year of unflagged TMIN (minimum temperature)."),
    ("tmin_last_year", "int32", "Last year of unflagged TMIN."),
    ("by_station_files", "int32", "Number of element files the station has under "
                                  "parquet/by_station/ upstream. 0 when it has none."),
    ("geometry", "geometry", "Station location, a point in OGC:CRS84 longitude and latitude."),
    ("bbox", "struct<xmin, ymin, xmax, ymax>", "Bounding box of `geometry`: the GeoParquet "
                                               "covering column, for row-group skipping."),
]

INDEX_COLUMNS = [
    ("type", "string", "STAC object type, `Feature` in every row."),
    ("stac_version", "string", "STAC version, `1.1.0`."),
    ("stac_extensions", "list<string>", "The file extension v2.1.0 schema URL."),
    ("id", "string", "Station id. Join key to `id` in the stations collection and `ID` in the "
                     "daily records."),
    ("geometry", "geometry", "Station location, a point in OGC:CRS84."),
    ("bbox", "struct<xmin, ymin, xmax, ymax>", "Bounding box of `geometry`."),
    ("collection", "string", "`daily-by-station` in every row."),
    ("links", "list<struct>", "Empty: a row has no item JSON of its own."),
    ("title", "string", "Station name."),
    ("datetime", "timestamp", "Null in every row: each row covers a span."),
    ("start_datetime", "timestamp", "1 January of the first year of unflagged data (inventory), or "
                                    "the first DATE in the files for stations the inventory omits."),
    ("end_datetime", "timestamp", "31 December of the last year of unflagged data, or the last DATE "
                                  "in the files."),
    ("assets", "struct", "One field per element the station has a file for, named by the element "
                         "code (for example `assets.TMAX`), each with `href` (the upstream HTTPS "
                         "URL of the file), `type`, `roles`, `file:size` and `file:checksum` (MD5 "
                         "multihash from the single-part ETag). Elements a station lacks are null."),
]


# ----------------------------------------------------------------- helpers

def write_json(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    if not path.exists() or path.read_text() != text:
        path.write_text(text)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_text() != text:
        path.write_text(text)


def sha256_multihash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return "1220" + h.hexdigest()


def file_fields(path: Path) -> dict:
    return {"file:size": path.stat().st_size, "file:checksum": sha256_multihash(path)}


def public_url(rel: str) -> str:
    return f"{PUBLIC_BASE}/{rel}"


def nav_links(rel_json: str, title: str) -> list[dict]:
    return [
        {"rel": "alternate", "href": browser_url(public_url(rel_json)), "type": HTML,
         "title": f"{title} in the Portolan data browser"},
        {"rel": "vcs", "href": REPO, "type": HTML, "title": "Source repository"},
        {"rel": "issues", "href": f"{REPO}/issues", "type": HTML, "title": "Issue tracker"},
        {"rel": "about", "href": HOSTING_PAGE, "type": HTML, "title": "Hosting page on Source Cooperative"},
    ]


def source_links() -> list[dict]:
    return [
        {"rel": "via", "href": NCEI_PAGE, "type": HTML,
         "title": "GHCN-Daily product page at NOAA NCEI"},
        {"rel": "license", "href": CC0, "type": HTML,
         "title": "Creative Commons CC0 1.0 Universal Public Domain Dedication"},
        {"rel": "cite-as", "href": DATASET_DOI, "type": HTML,
         "title": "GHCN-Daily, Version 3 (dataset DOI)"},
        {"rel": "related", "href": AWS_REGISTRY, "type": HTML,
         "title": "NOAA GHCN-Daily on the Registry of Open Data on AWS, with the CC0 statement"},
        {"rel": "related", "href": PAPER_DOI, "type": HTML,
         "title": "Menne et al. (2012), An Overview of the GHCN-Daily Database"},
        {"rel": "related", "href": NODD_PREFIX_README, "type": HTML,
         "title": "NODD notes on the by_year and by_station Parquet layout"},
        # Not an asset: NCEI serves it from a dynamic endpoint, so no stable
        # size or checksum exists to record.
        {"rel": "related", "href": ISO_RECORD, "type": "application/xml",
         "title": "NCEI ISO 19115-2 metadata record gov.noaa.ncdc:C00861"},
    ]


def upstream_txt_asset(name: str, head: dict, title: str, description: str, role: str) -> dict:
    asset = {"href": f"{UPSTREAM_HTTPS}/{name}", "type": "text/plain", "roles": [role],
             "title": title, "description": description, "file:size": head["size"]}
    checksum = md5_multihash(head["etag"])
    if checksum:
        asset["file:checksum"] = checksum
    return asset


def doc_links(title: str) -> list[dict]:
    return [
        {"rel": "describedby", "href": "./README.md", "type": MD, "title": f"{title} README"},
        {"rel": "agents", "href": "./AGENTS.md", "type": MD, "title": f"{title} agent guide"},
    ]


def style_assets(coll_dir: Path, styles: list[tuple[str, str, str, bool]]) -> dict:
    out = {}
    for name, title, description, default in styles:
        path = coll_dir / "styles" / f"{name}.json"
        out[f"style-{name}"] = {
            "href": f"./styles/{name}.json", "type": "application/vnd.mapbox.style+json",
            "roles": ["style", "default"] if default else ["style"],
            "title": title, "description": description, **file_fields(path)}
    return out


def thumbnail_asset(coll_dir: Path, title: str, description: str) -> dict:
    path = coll_dir / "thumbnail.png"
    return {"thumbnail": {"href": "./thumbnail.png", "type": "image/png", "roles": ["thumbnail"],
                          "title": title, "description": description, **file_fields(path)}}


def iso(year: int, end: bool = False) -> str:
    return f"{year}-12-31T23:59:59Z" if end else f"{year}-01-01T00:00:00Z"


def bbox_geometry(b: list[float]) -> dict:
    xmin, ymin, xmax, ymax = b
    if xmin == xmax and ymin == ymax:
        return {"type": "Point", "coordinates": [xmin, ymin]}
    return {"type": "Polygon", "coordinates": [[[xmin, ymin], [xmax, ymin], [xmax, ymax],
                                                 [xmin, ymax], [xmin, ymin]]]}


def write_stac_geoparquet(items: list[dict], path: Path) -> None:
    """Write items as stac-geoparquet (GeoParquet 1.1), atomically."""
    import pyarrow.parquet as pq
    from stac_geoparquet.arrow import parse_stac_items_to_arrow, to_parquet

    table = parse_stac_items_to_arrow(items, chunk_size=max(len(items), 1)).read_all()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part.parquet")
    to_parquet(table, tmp, compression="zstd")
    pq.read_metadata(tmp)  # fail here, not in a reader, if the write is broken
    tmp.replace(path)


# ------------------------------------------------------------------ inputs

def check_listing(con, listing: Path) -> None:
    """Refuse a listing taken while NODD was rewriting a partition.

    A rewrite writes a new batch id (the 32-hex prefix of the file names).
    Two batches in one year, or in one station, means old and new files sit
    side by side and a glob would read both. A by_station file with a part
    number above 0 would be dropped by the index, which keys assets by
    element alone.
    """
    bad = con.execute(f"""
        SELECT layout, coalesce(year::VARCHAR, station) AS part, count(DISTINCT batch) AS n
        FROM read_parquet('{listing}') GROUP BY ALL HAVING n > 1 LIMIT 5""").fetchall()
    if bad:
        raise SystemExit(f"partitions with more than one write batch (upstream mid-rewrite?): {bad}")
    multi = con.execute(f"""
        SELECT count(*) FROM read_parquet('{listing}')
        WHERE layout = 'by_station' AND part > 0""").fetchone()[0]
    if multi:
        raise SystemExit(f"{multi} by_station files have a part number above 0; the index "
                         "keys assets by element alone and would drop them")


class Inputs:
    def __init__(self, work: Path, data: Path):
        import duckdb

        self.work, self.data = work, data
        self.heads = json.loads((work / "heads.json").read_text())
        self.stats = json.loads((work / "stations-stats.json").read_text())
        self.state = json.loads(STATE.read_text())
        self.con = duckdb.connect()
        self.con.execute("INSTALL spatial; LOAD spatial; SET geometry_always_xy = true")
        self.listing = work / "listing.parquet"
        self.stations = data / "stations" / "stations.parquet"
        for p in (self.listing, self.stations):
            if not p.exists():
                raise SystemExit(f"missing input {p}")
        check_listing(self.con, self.listing)

    def year_rows(self) -> dict[int, list[tuple]]:
        rows = self.con.execute(f"""
            SELECT year, element, part, key, size, etag, last_modified
            FROM read_parquet('{self.listing}') WHERE layout = 'by_year'
            ORDER BY year, element, part""").fetchall()
        out = defaultdict(list)
        for r in rows:
            out[r[0]].append(r[1:])
        return out

    def year_bbox(self, year: int) -> list[float]:
        b = self.con.execute(f"""
            SELECT min(ST_X(geometry)), min(ST_Y(geometry)), max(ST_X(geometry)), max(ST_Y(geometry))
            FROM read_parquet('{self.stations}') WHERE first_year <= {year} AND last_year >= {year}
        """).fetchone()
        return list(b) if b[0] is not None else list(self.stats["bbox"])


# ------------------------------------------------------------ by_year items

def decade_of(year: int) -> str:
    return f"{year // 10 * 10}s"


def year_item(inp: Inputs, year: int, rows: list[tuple]) -> dict:
    parts = defaultdict(int)
    for element, *_ in rows:
        parts[element] += 1
    assets = {}
    for element, part, key, size, etag, _lm in rows:
        n = parts[element]
        label = f"{element}" if n == 1 else f"{element}, part {part + 1} of {n}"
        asset = {"href": f"{UPSTREAM_HTTPS}/{key}", "type": PARQUET, "roles": ["data"],
                 "title": f"{year} {label}", "description": element_description(element),
                 "file:size": size}
        checksum = md5_multihash(etag)
        if checksum:
            asset["file:checksum"] = checksum
        assets[f"{element}_{part}"] = asset
    bbox = inp.year_bbox(year)
    updated = max(r[5] for r in rows)
    return {
        "type": "Feature", "stac_version": STAC,
        "stac_extensions": [EXT["file"], EXT["table"]],
        "id": str(year), "collection": "daily-by-year",
        "geometry": bbox_geometry(bbox), "bbox": bbox,
        "properties": {
            "title": f"GHCN-Daily records for {year}",
            "description": (f"Every daily value NOAA holds for {year}: {len(parts)} elements in "
                            f"{len(rows)} Parquet files under `{BY_YEAR}YEAR={year}/` in "
                            "s3://noaa-ghcn-pds, linked in place. The geometry is the bounding box "
                            "of the stations whose inventory span covers the year."),
            "datetime": None, "start_datetime": iso(year), "end_datetime": iso(year, end=True),
            "updated": updated,
            "table:columns": DAILY_COLUMNS,
        },
        "links": [
            {"rel": "root", "href": "../../../catalog.json", "type": JSON},
            {"rel": "parent", "href": "../catalog.json", "type": JSON},
            {"rel": "collection", "href": "../../collection.json", "type": JSON},
        ],
        "assets": assets,
    }


def decade_catalog(decade: str, years: list[int], files: dict[int, int], updated: str) -> dict:
    title = f"GHCN-Daily records by year, {decade}"
    rel = f"daily-by-year/{decade}/catalog.json"
    return {
        "type": "Catalog", "stac_version": STAC, "stac_extensions": [PORTOLAN],
        "id": f"daily-by-year-{decade}", "title": title, "updated": updated,
        "description": (f"The year partitions of GHCN-Daily for the {decade}: one item per year, "
                        "each linking that year's Parquet files where NOAA publishes them. See "
                        "the [collection agent guide](../AGENTS.md) for queries."),
        "links": [
            {"rel": "root", "href": "../../catalog.json", "type": JSON},
            {"rel": "parent", "href": "../collection.json", "type": JSON},
            {"rel": "self", "href": public_url(rel), "type": JSON},
            *doc_links(title),
            *[{"rel": "item", "href": f"./{y}/{y}.json", "type": "application/geo+json",
               "title": f"{y} ({files[y]} files)"} for y in years],
            *nav_links(rel, title),
        ],
    }


def decade_docs(decade: str, years: list[int], files: dict[int, int], sizes: dict[int, int]) -> tuple[str, str]:
    title = f"GHCN-Daily records by year, {decade}"
    rel = f"daily-by-year/{decade}/catalog.json"
    rows = "\n".join(
        f"| [{y}]({browser_url(public_url(f'daily-by-year/{decade}/{y}/{y}.json'))}) "
        f"| {files[y]} | {sizes[y] / 1e6:.1f} MB |" for y in years)
    readme = f"""# {title}

[Open in data browser]({browser_url(public_url(rel))}) · [Source repository]({REPO}) · [Report a problem]({REPO}/issues) · [Hosting repository]({HOSTING_PAGE})

One STAC item per year. Each item links the year's Parquet files in NOAA's
bucket, one or more per element, with their sizes and MD5 checksums. The
files are not copied. This page is generated from the bucket listing by
`tools/build_catalog.py`.

| Year | Files | Size |
|---|---|---|
{rows}

The schema, units, flags and queries are in the collection's
[README](../README.md) and [AGENTS.md](../AGENTS.md). This subcatalog's own
[AGENTS.md](AGENTS.md) says how to find a file.

License: [CC0 1.0]({CC0}), per NOAA's statement on the
[Registry of Open Data on AWS]({AWS_REGISTRY}). Producer: NOAA NCEI.
"""
    agents = f"""# Agent guide: {title}

Each item here is one `YEAR=<y>` partition of
`s3://noaa-ghcn-pds/parquet/by_year/`. Asset keys are `<ELEMENT>_<part>`,
for example `TMAX_0`. Read the hrefs from the item, or from
`../items.parquet`, which holds every year item as one row.

Read the collection guide, [../AGENTS.md](../AGENTS.md), for the column
meanings, the units (tenths of degrees C, tenths of mm), the flags and
tested queries. Nothing in this subcatalog differs from it.
"""
    return readme, agents


# --------------------------------------------------------- by_station index

def station_spans_from_files(inp: Inputs) -> dict[str, tuple[str, str]]:
    """First and last DATE for indexed stations the inventory omits.

    Cached in <work>/spans.json, keyed by the station's file keys, and
    published with the listing: a rebuild from the published state then reads
    no NOAA file, and only a station whose files NOAA rewrote is read again.
    """
    rows = inp.con.execute(f"""
        SELECT l.station, list(l.key ORDER BY l.key) FROM read_parquet('{inp.listing}') l
        JOIN read_parquet('{inp.stations}') s ON s.id = l.station
        WHERE l.layout = 'by_station' AND s.first_year IS NULL GROUP BY 1 ORDER BY 1""").fetchall()
    cache_path = inp.work / "spans.json"
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    want = {sid: keys for sid, keys in rows}
    stale = [k for sid, keys in want.items() if cache.get(sid, {}).get("keys") != keys for k in keys]
    if stale:
        inp.con.execute("INSTALL httpfs; LOAD httpfs")
        got = inp.con.execute("""
            SELECT ID, min(DATE), max(DATE) FROM read_parquet($urls) GROUP BY ID""",
            {"urls": [f"{UPSTREAM_HTTPS}/{k}" for k in stale]}).fetchall()
        for sid, d0, d1 in got:
            cache[sid] = {"keys": want[sid], "span": [d0, d1]}
    cache = {sid: v for sid, v in cache.items() if sid in want}
    cache_path.write_text(json.dumps(cache, indent=1, sort_keys=True) + "\n")
    return {sid: tuple(v["span"]) for sid, v in cache.items()}


def build_index(inp: Inputs) -> dict[str, dict]:
    """Write one stac-geoparquet partition per network; return per-network stats."""
    spans = station_spans_from_files(inp)
    rows = inp.con.execute(f"""
        SELECT s.id, s.name, s.network_code, ST_X(s.geometry), ST_Y(s.geometry),
               s.first_year, s.last_year,
               list({{'element': l.element, 'key': l.key, 'size': l.size, 'etag': l.etag,
                     'lm': l.last_modified}} ORDER BY l.element)
        FROM read_parquet('{inp.stations}') s
        JOIN read_parquet('{inp.listing}') l ON l.station = s.id AND l.layout = 'by_station'
        GROUP BY ALL ORDER BY s.network_code, s.id""").fetchall()
    by_net = defaultdict(list)
    meta = defaultdict(lambda: {"rows": 0, "files": 0, "bytes": 0, "updated": "",
                                "start": None, "end": None, "bbox": [180, 90, -180, -90]})
    for sid, name, net, x, y, fy, ly, files in rows:
        if fy is not None:
            start, end = iso(fy), iso(ly, end=True)
        elif sid in spans:
            d0, d1 = spans[sid]
            start = f"{d0[:4]}-{d0[4:6]}-{d0[6:8]}T00:00:00Z"
            end = f"{d1[:4]}-{d1[4:6]}-{d1[6:8]}T23:59:59Z"
        else:
            raise SystemExit(f"{sid}: no inventory span and no DATE in its files")
        assets = {}
        for f in files:
            a = {"href": f"{UPSTREAM_HTTPS}/{f['key']}", "type": PARQUET, "roles": ["data"],
                 "file:size": f["size"]}
            checksum = md5_multihash(f["etag"])
            if checksum:
                a["file:checksum"] = checksum
            assets[f["element"]] = a
        by_net[net].append({
            "type": "Feature", "stac_version": STAC, "stac_extensions": [EXT["file"]],
            "id": sid, "collection": "daily-by-station",
            "geometry": {"type": "Point", "coordinates": [x, y]}, "bbox": [x, y, x, y],
            "properties": {"title": name, "datetime": None,
                           "start_datetime": start, "end_datetime": end},
            "links": [], "assets": assets,
        })
        m = meta[net]
        m["rows"] += 1
        m["files"] += len(files)
        m["bytes"] += sum(f["size"] for f in files)
        m["updated"] = max(m["updated"], max(f["lm"] for f in files))
        m["start"] = min(m["start"] or start, start)
        m["end"] = max(m["end"] or end, end)
        b = m["bbox"]
        m["bbox"] = [min(b[0], x), min(b[1], y), max(b[2], x), max(b[3], y)]
    expected = inp.con.execute(f"""
        SELECT count(*) FROM read_parquet('{inp.stations}') WHERE by_station_files > 0""").fetchone()[0]
    if sum(m["rows"] for m in meta.values()) != expected:
        raise SystemExit("index row count differs from the stations with by_station files")
    for net, items in by_net.items():
        write_stac_geoparquet(items, inp.data / "daily-by-station" / "index" / f"network={net}" / "items.parquet")
    return dict(meta)


def network_item(inp: Inputs, net: str, m: dict) -> dict:
    path = inp.data / "daily-by-station" / "index" / f"network={net}" / "items.parquet"
    label = NETWORKS[net]
    return {
        "type": "Feature", "stac_version": STAC,
        "stac_extensions": [EXT["file"], EXT["table"]],
        "id": f"network-{net.lower()}", "collection": "daily-by-station",
        "geometry": bbox_geometry(m["bbox"]), "bbox": m["bbox"],
        "properties": {
            "title": f"Station files, network code {net}: {label}",
            "description": (f"The index partition for stations whose id has network code `{net}` "
                            f"({label}, readme.txt section IV): {m['rows']} stations and "
                            f"{m['files']} element files ({m['bytes'] / 1e9:.2f} GB upstream). "
                            "One row per station, with the HTTPS URL, size and MD5 of each of "
                            "its element files under parquet/by_station/."),
            "datetime": None, "start_datetime": m["start"], "end_datetime": m["end"],
            "updated": m["updated"],
            "table:row_count": m["rows"], "table:primary_geometry": "geometry",
            "table:columns": [{"name": n, "type": t, "description": d} for n, t, d in INDEX_COLUMNS],
        },
        "links": [
            {"rel": "root", "href": "../../catalog.json", "type": JSON},
            {"rel": "parent", "href": "../collection.json", "type": JSON},
            {"rel": "collection", "href": "../collection.json", "type": JSON},
        ],
        "assets": {"data": {
            "href": f"../index/network={net}/items.parquet", "type": PARQUET, "roles": ["data"],
            "title": f"Station file index, network {net} (STAC-GeoParquet)",
            "description": "One row per station with the element files it has in "
                           "parquet/by_station/. Read `assets.<ELEMENT>.href` for a file URL.",
            **file_fields(path)}},
    }


# ------------------------------------------------------------- collections

def stations_collection(inp: Inputs) -> dict:
    d = CATALOG / "stations"
    st = inp.stats
    h = inp.heads
    assets = {
        "data": {"href": "./stations.parquet", "type": PARQUET, "roles": ["data"],
                 "title": "GHCN-Daily stations (GeoParquet)",
                 "description": "One row per station in ghcnd-stations.txt, with the element "
                                "coverage and first and last years from ghcnd-inventory.txt.",
                 "table:row_count": st["row_count"], "table:primary_geometry": "geometry",
                 "table:columns": [{"name": n, "type": t, "description": desc}
                                   for n, t, desc in STATION_COLUMNS],
                 **st["files"]["stations.parquet"]},
        "tiles": {"href": "./stations.pmtiles", "type": "application/vnd.pmtiles",
                  "roles": ["visual"], "title": "Station point tiles (PMTiles)",
                  "description": "Layer `stations`, zooms 0 to 8, with id, name, country, "
                                 "network_code, elevation_m, first_year, last_year, record_years, "
                                 "element_count and has_temperature.",
                  **st["files"]["stations.pmtiles"]},
        **thumbnail_asset(d, "GHCN-Daily stations by last year of data",
                          "The default style, stations coloured by the last year of unflagged "
                          "data, over a basemap at the full extent."),
        **style_assets(d, [
            ("last-year", "Last year of data",
             "Stations coloured by `last_year`: still reporting (2025 or later), recent, "
             "historic. Shows which stations are active.", True),
            ("record-length", "Length of record",
             "Stations coloured by `record_years`, the span from first to last year of data. "
             "Long records are what climate normals and trends need.", False),
            ("temperature", "Temperature or precipitation only",
             "Stations that record TMAX or TMIN against those that do not. About two thirds of "
             "GHCN-Daily stations measure precipitation only.", False),
        ]),
        "source-stations": upstream_txt_asset(
            "ghcnd-stations.txt", h["ghcnd-stations.txt"], "ghcnd-stations.txt (NOAA, fixed width)",
            "The station list this table is built from: id, coordinates, elevation, state, name, "
            "GSN, HCN/CRN and WMO fields (readme.txt section IV).", "source"),
        "source-inventory": upstream_txt_asset(
            "ghcnd-inventory.txt", h["ghcnd-inventory.txt"], "ghcnd-inventory.txt (NOAA, fixed width)",
            "First and last year of unflagged data per station and element (readme.txt section VII).",
            "source"),
        "source-countries": upstream_txt_asset(
            "ghcnd-countries.txt", h["ghcnd-countries.txt"], "ghcnd-countries.txt (NOAA)",
            "FIPS country codes and names.", "source"),
        "source-states": upstream_txt_asset(
            "ghcnd-states.txt", h["ghcnd-states.txt"], "ghcnd-states.txt (NOAA)",
            "U.S. state and Canadian province codes and names.", "source"),
        "readme": upstream_txt_asset(
            "readme.txt", h["readme.txt"], "GHCN-Daily readme.txt (NOAA)",
            "NOAA's format description: element codes, units, flags, the station and inventory "
            "layouts.", "metadata"),
    }
    rel = "stations/collection.json"
    title = "GHCN-Daily stations"
    return {
        "type": "Collection", "stac_version": STAC,
        "stac_extensions": [PORTOLAN, EXT["file"], EXT["table"], EXT["contacts"], EXT["web-map-links"]],
        "id": "stations", "title": title,
        "description": (
            "Every station in NOAA's Global Historical Climatology Network - Daily (GHCN-Daily) "
            "station list, as one GeoParquet table with point tiles. Each row carries the "
            "station's location, elevation, network flags, the elements it records and the first "
            "and last year of unflagged data, from NOAA's `ghcnd-stations.txt` and "
            "`ghcnd-inventory.txt`. The station id joins to the daily records in the "
            "[daily-by-year](../daily-by-year/collection.json) and "
            "[daily-by-station](../daily-by-station/collection.json) collections. Read "
            "[AGENTS.md](AGENTS.md) for the join and for working queries."),
        "license": LICENSE, "keywords": KEYWORDS + ["station metadata"],
        "providers": PROVIDERS, "contacts": CONTACTS, "attribution": ATTRIBUTION,
        "extent": {"spatial": {"bbox": [st["bbox"]]},
                   "temporal": {"interval": [[iso(st["first_year"]), iso(st["last_year"], end=True)]]}},
        "updated": inp.state["updated"]["stations"],
        "ghcnd:source_updated": max(h[n]["last_modified"] for n in ("ghcnd-stations.txt", "ghcnd-inventory.txt")),
        "table:row_count": st["row_count"], "table:primary_geometry": "geometry",
        "links": [
            {"rel": "root", "href": "../catalog.json", "type": JSON},
            {"rel": "parent", "href": "../catalog.json", "type": JSON},
            {"rel": "self", "href": public_url(rel), "type": JSON},
            *doc_links(title),
            *source_links(),
            {"rel": "pmtiles", "href": "./stations.pmtiles", "type": "application/vnd.pmtiles",
             "title": "Station point tiles", "pmtiles:layers": ["stations"]},
            *nav_links(rel, title),
        ],
        "assets": assets,
    }


def daily_by_year_collection(inp: Inputs, decades: dict[str, list[int]], year_items: dict, n_files: int) -> dict:
    d = CATALOG / "daily-by-year"
    rel = "daily-by-year/collection.json"
    title = "GHCN-Daily records by year"
    years = sorted(year_items)
    mirror = inp.data / "daily-by-year" / "items.parquet"
    st = inp.stats
    return {
        "type": "Collection", "stac_version": STAC,
        "stac_extensions": [PORTOLAN, EXT["file"], EXT["table"], EXT["partition"], EXT["contacts"],
                            EXT["web-map-links"]],
        "id": "daily-by-year", "title": title,
        "description": (
            "The GHCN-Daily daily records as NOAA publishes them in Parquet, one Hive partition "
            "per year and element, linked in place in s3://noaa-ghcn-pds. Each item is one year "
            "and links every file of that year with its size and MD5. Query all of it with the "
            "glob `s3://noaa-ghcn-pds/parquet/by_year/YEAR=*/ELEMENT=*/*.parquet`. Values are "
            "integers in the element's unit, such as tenths of degrees C for TMAX and tenths of "
            "mm for PRCP, with NOAA's measurement, quality and source flags. Join `ID` to the "
            "[stations](../stations/collection.json) collection for locations. Read "
            "[AGENTS.md](AGENTS.md) for the element codes and tested queries."),
        "license": LICENSE, "keywords": KEYWORDS,
        "providers": PROVIDERS, "contacts": CONTACTS, "attribution": ATTRIBUTION,
        "extent": {"spatial": {"bbox": [st["bbox"]]},
                   "temporal": {"interval": [[iso(years[0]), None]]}},
        "updated": inp.state["updated"]["daily-by-year"],
        "ghcnd:source_updated": max(i["properties"]["updated"] for i in year_items.values()),
        "partition:scheme": "hive", "partition:strategy": "temporal",
        "partition:keys": [
            {"name": "YEAR", "type": "int64", "description": "Calendar year of the observations."},
            {"name": "ELEMENT", "type": "string", "description": "Element code, such as TMAX or PRCP."},
        ],
        "partition:file_count": n_files,
        "partition:glob": "s3://noaa-ghcn-pds/parquet/by_year/YEAR=*/ELEMENT=*/*.parquet",
        "table:columns": BY_YEAR_COLUMNS,
        "links": [
            {"rel": "root", "href": "../catalog.json", "type": JSON},
            {"rel": "parent", "href": "../catalog.json", "type": JSON},
            {"rel": "self", "href": public_url(rel), "type": JSON},
            *doc_links(title),
            *source_links(),
            {"rel": "pmtiles", "href": "../stations/stations.pmtiles", "type": "application/vnd.pmtiles",
             "title": "Station point tiles (from the stations collection)", "pmtiles:layers": ["stations"]},
            *[{"rel": "child", "href": f"./{dec}/catalog.json", "type": JSON,
               "title": f"{dec} ({len(ys)} years)"} for dec, ys in sorted(decades.items())],
            *nav_links(rel, title),
        ],
        "assets": {
            "items": {"href": "./items.parquet", "type": PARQUET, "roles": ["collection-mirror"],
                      "title": "Year items (STAC-GeoParquet)",
                      "description": "Every year item of this collection as one row, with its "
                                     "assets: the quickest way to find the files of a year and "
                                     "element.",
                      "table:row_count": len(year_items), **file_fields(mirror)},
            **thumbnail_asset(d, "Stations by first year of data",
                              "The default style of this collection: every station coloured by "
                              "the first year of its record, over a basemap."),
            **style_assets(d, [
                ("first-year", "First year of data",
                 "Stations from the stations collection's tiles, coloured by `first_year`: where "
                 "the by-year partitions reach back to.", True),
                ("still-reporting", "Reporting in recent years",
                 "Stations coloured by `last_year`: which stations appear in the newest year "
                 "partitions, against those that stopped reporting decades ago.", False),
            ]),
            "readme-by-year": upstream_txt_asset(
                "readme-by_year.txt", inp.heads["readme-by_year.txt"], "readme-by_year.txt (NOAA)",
                "NOAA's field definitions for the by-year records.", "metadata"),
        },
    }


def daily_by_station_collection(inp: Inputs, meta: dict, n_files: int) -> dict:
    d = CATALOG / "daily-by-station"
    rel = "daily-by-station/collection.json"
    title = "GHCN-Daily records by station"
    st = inp.stats
    start = min(m["start"] for m in meta.values())
    return {
        "type": "Collection", "stac_version": STAC,
        "stac_extensions": [PORTOLAN, EXT["file"], EXT["table"], EXT["partition"], EXT["contacts"],
                            EXT["web-map-links"]],
        "id": "daily-by-station", "title": title,
        "description": (
            "The GHCN-Daily daily records as NOAA publishes them in Parquet, one Hive partition "
            "per station and element, linked in place in s3://noaa-ghcn-pds. One file holds a "
            "station's whole record for one element, which makes this the fast path for one "
            "station. The partition glob is "
            "`s3://noaa-ghcn-pds/parquet/by_station/STATION=*/ELEMENT=*/*.parquet`, but the "
            "file names carry a write id, so read the exact HTTPS URL from the station index: "
            "one STAC-GeoParquet partition per station network code, one row per station. Join "
            "`id` to the [stations](../stations/collection.json) collection. Read "
            "[AGENTS.md](AGENTS.md) for tested queries."),
        "license": LICENSE, "keywords": KEYWORDS,
        "providers": PROVIDERS, "contacts": CONTACTS, "attribution": ATTRIBUTION,
        "extent": {"spatial": {"bbox": [st["bbox"]]},
                   "temporal": {"interval": [[start, None]]}},
        "updated": inp.state["updated"]["daily-by-station"],
        "ghcnd:source_updated": max(m["updated"] for m in meta.values()),
        "partition:scheme": "hive", "partition:strategy": "attribute",
        "partition:keys": [
            {"name": "STATION", "type": "string", "description": "Station id."},
            {"name": "ELEMENT", "type": "string", "description": "Element code, such as TMAX or PRCP."},
        ],
        "partition:file_count": n_files,
        "partition:glob": "s3://noaa-ghcn-pds/parquet/by_station/STATION=*/ELEMENT=*/*.parquet",
        "table:columns": BY_STATION_COLUMNS,
        "links": [
            {"rel": "root", "href": "../catalog.json", "type": JSON},
            {"rel": "parent", "href": "../catalog.json", "type": JSON},
            {"rel": "self", "href": public_url(rel), "type": JSON},
            *doc_links(title),
            *source_links(),
            {"rel": "pmtiles", "href": "../stations/stations.pmtiles", "type": "application/vnd.pmtiles",
             "title": "Station point tiles (from the stations collection)", "pmtiles:layers": ["stations"]},
            *[{"rel": "item", "href": f"./network-{n.lower()}/network-{n.lower()}.json",
               "type": "application/geo+json", "title": f"Network {n}: {NETWORKS[n]}"}
              for n in sorted(meta)],
            *nav_links(rel, title),
        ],
        "assets": {
            **thumbnail_asset(d, "Stations by number of elements recorded",
                              "The default style of this collection: every station coloured by "
                              "how many elements its record holds, over a basemap."),
            **style_assets(d, [
                ("element-count", "Elements per station",
                 "Stations coloured by `element_count`: one to three elements (mostly "
                 "precipitation and snow) against the wide suite of a first-order station.", True),
                ("record-years", "Length of record",
                 "Stations coloured by `record_years`, the span from first to last year of "
                 "unflagged data in ghcnd-inventory.txt, from under a decade to more than a "
                 "century; gaps are not subtracted.", False),
            ]),
            "readme-by-station": upstream_txt_asset(
                "readme-by_station.txt", inp.heads["readme-by_station.txt"],
                "readme-by_station.txt (NOAA)",
                "NOAA's field definitions for the by-station records.", "metadata"),
        },
    }


def root_catalog(inp: Inputs) -> dict:
    title = "NOAA GHCN-Daily station records"
    return {
        "type": "Catalog", "stac_version": STAC, "stac_extensions": [PORTOLAN, EXT["contacts"]],
        "id": "noaa-ghcn-daily", "title": title,
        "description": (
            "A Portolan catalog of NOAA's [Global Historical Climatology Network - Daily]"
            f"({NCEI_PAGE}) (GHCN-Daily): daily temperature, precipitation, snow and other "
            "observations from land stations worldwide, from 1763 to the present. The daily "
            "records stay in NOAA's Parquet on the Registry of Open Data on AWS and are linked "
            "in place. This catalog adds a station table with element coverage, point tiles, "
            "and indexes of the Parquet files with checksums. Read [AGENTS.md](AGENTS.md) "
            "before you query."),
        "keywords": KEYWORDS, "contacts": CONTACTS,
        "updated": max(inp.state["updated"].values()),
        "links": [
            {"rel": "root", "href": "./catalog.json", "type": JSON, "title": title},
            {"rel": "self", "href": public_url("catalog.json"), "type": JSON, "title": title},
            {"rel": "describedby", "href": "./README.md", "type": MD, "title": "Catalog README"},
            {"rel": "agents", "href": "./AGENTS.md", "type": MD, "title": "Catalog agent guide"},
            {"rel": "icon", "href": "./_assets/icon.png", "type": "image/png",
             "title": "GHCN-Daily catalog icon"},
            *source_links(),
            *nav_links("catalog.json", title),
            {"rel": "child", "href": "./stations/collection.json", "type": JSON,
             "title": "GHCN-Daily stations"},
            {"rel": "child", "href": "./daily-by-year/collection.json", "type": JSON,
             "title": "GHCN-Daily records by year"},
            {"rel": "child", "href": "./daily-by-station/collection.json", "type": JSON,
             "title": "GHCN-Daily records by station"},
        ],
    }


# --------------------------------------------------------------------- main

def build(work: Path, data: Path) -> None:
    inp = Inputs(work, data)

    # by_year: one item per year, grouped by decade.
    year_rows = inp.year_rows()
    excluded = sorted(set(year_rows) & EXCLUDED_YEARS)
    for y in excluded:
        del year_rows[y]
    out = CATALOG / "daily-by-year"
    for old in out.glob("[0-9][0-9][0-9]0s"):
        shutil.rmtree(old)
    items, decades, files, sizes = {}, defaultdict(list), {}, {}
    for year, rows in sorted(year_rows.items()):
        item = year_item(inp, year, rows)
        dec = decade_of(year)
        write_json(out / dec / str(year) / f"{year}.json", item)
        items[year] = item
        decades[dec].append(year)
        files[year] = len(rows)
        sizes[year] = sum(r[3] for r in rows)
    for dec, years in decades.items():
        write_json(out / dec / "catalog.json", decade_catalog(dec, years, files,
                                                                inp.state["updated"]["daily-by-year"]))
        readme, agents = decade_docs(dec, years, files, sizes)
        write_text(out / dec / "README.md", readme)
        write_text(out / dec / "AGENTS.md", agents)
    write_stac_geoparquet([items[y] for y in sorted(items)], data / "daily-by-year" / "items.parquet")
    n_year_files = inp.con.execute(
        f"SELECT count(*) FROM read_parquet('{inp.listing}') WHERE layout = 'by_year'").fetchone()[0]

    # by_station: one index partition and one item per network code.
    meta = build_index(inp)
    out = CATALOG / "daily-by-station"
    for old in out.glob("network-*"):
        shutil.rmtree(old)
    for net, m in sorted(meta.items()):
        nid = f"network-{net.lower()}"
        write_json(out / nid / f"{nid}.json", network_item(inp, net, m))
    n_station_files = inp.con.execute(
        f"SELECT count(*) FROM read_parquet('{inp.listing}') WHERE layout = 'by_station'").fetchone()[0]

    write_json(CATALOG / "stations" / "collection.json", stations_collection(inp))
    write_json(CATALOG / "daily-by-year" / "collection.json",
               daily_by_year_collection(inp, decades, items, n_year_files))
    write_json(CATALOG / "daily-by-station" / "collection.json",
               daily_by_station_collection(inp, meta, n_station_files))
    write_json(CATALOG / "catalog.json", root_catalog(inp))

    # The listing goes to the bucket so a fresh clone can rebuild this exact
    # tree (--from-published) without listing NOAA's bucket again.
    # heads.json, stations-stats.json and spans.json ride in its key-value
    # metadata, so the one file is the whole build input besides the station
    # table.
    write_published_listing(inp.listing, work, data / "sync" / "listing.parquet")
    print(f"built {len(items)} year items in {len(decades)} decades"
          f" (excluded {excluded}), {len(meta)} network partitions,"
          f" {sum(m['rows'] for m in meta.values())} indexed stations")


SIDECARS = {b"ghcnd:heads": "heads.json", b"ghcnd:stations-stats": "stations-stats.json",
            b"ghcnd:spans": "spans.json"}


def write_published_listing(listing: Path, work: Path, dest: Path) -> None:
    import pyarrow.parquet as pq

    table = pq.read_table(listing)
    meta = dict(table.schema.metadata or {})
    for key, name in SIDECARS.items():
        meta[key] = (work / name).read_bytes()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part.parquet")
    pq.write_table(table.replace_schema_metadata(meta), tmp, compression="zstd")
    tmp.replace(dest)


def fetch_published(work: Path, data: Path) -> None:
    """Download the published listing (with its sidecars) and station table."""
    import pyarrow.parquet as pq

    work.mkdir(parents=True, exist_ok=True)
    (data / "stations").mkdir(parents=True, exist_ok=True)
    for rel, dest in [("sync/listing.parquet", work / "listing.parquet"),
                      ("stations/stations.parquet", data / "stations" / "stations.parquet")]:
        tmp = dest.with_name(dest.name + ".download")
        with urllib.request.urlopen(public_url(rel), timeout=120) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
        tmp.replace(dest)
    meta = pq.read_schema(work / "listing.parquet").metadata or {}
    for key, name in SIDECARS.items():
        if key not in meta:
            raise SystemExit(f"published listing carries no {key.decode()} metadata")
        (work / name).write_bytes(meta[key])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work", type=Path, default=ROOT.parent / "noaa-ghcn-daily-work")
    ap.add_argument("--data", type=Path, default=None,
                    help="data staging tree (default: <work>/publish)")
    ap.add_argument("--from-published", action="store_true",
                    help="rebuild from the published listing and station table")
    args = ap.parse_args()
    work = args.work.resolve()
    data = (args.data or work / "publish").resolve()
    if args.from_published:
        fetch_published(work, data)
    build(work, data)


if __name__ == "__main__":
    main()
