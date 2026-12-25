#!/usr/bin/env python3
"""Build the station GeoParquet and its PMTiles from NOAA's station files.

Inputs (fetched anonymously from s3://noaa-ghcn-pds when absent or stale):
  ghcnd-stations.txt   coordinates, elevation, name, network flags
  ghcnd-inventory.txt  first and last year of unflagged data per element
  ghcnd-countries.txt  FIPS country names
  ghcnd-states.txt     U.S. state and Canadian province names
and <work>/listing.parquet from tools/upstream.py, for the by_station file
count of each station.

Outputs, under <data>/stations/:
  stations.parquet     GeoParquet 1.1, one row per station, Hilbert-ordered
  stations.pmtiles     point tiles, layer "stations"
and <work>/stations-stats.json, which tools/build_catalog.py reads.

The fixed-width layouts are readme.txt sections IV to VII. The build fails
when a count guard does not hold, so a malformed upstream file never ships.

    python3 tools/build_stations.py --work ../noaa-ghcn-daily-work --data ../noaa-ghcn-daily-work/publish
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ghcn import BUCKET, CORE_ELEMENTS, NETWORKS, STATION_FILES  # noqa: E402

# Attributes carried into the tiles: what the styles and a click popup need.
# All come from the station files alone, so the tiles change only when those
# do (tippecanoe output is not byte-identical across runs).
TILE_COLUMNS = ("id", "name", "country", "network_code", "elevation_m", "first_year",
                "last_year", "record_years", "element_count", "has_temperature")


def fetch_sources(work: Path, heads: dict) -> Path:
    """Download each station file whose local copy is missing or stale."""
    src = work / "sources"
    src.mkdir(parents=True, exist_ok=True)
    stamp_path = src / "etags.json"
    stamps = json.loads(stamp_path.read_text()) if stamp_path.exists() else {}
    s3 = None
    for name in STATION_FILES:
        want = heads[name]["etag"]
        if (src / name).exists() and stamps.get(name) == want:
            continue
        if s3 is None:
            from upstream import client
            s3 = client()
        tmp = src / (name + ".part")
        s3.download_file(BUCKET, name, str(tmp))
        with open(tmp, "rb") as f:
            got = hashlib.file_digest(f, "md5").hexdigest()
        if "-" not in want and got != want:
            raise SystemExit(f"{name}: md5 {got} does not match ETag {want}")
        tmp.replace(src / name)
        stamps[name] = want
    stamp_path.write_text(json.dumps(stamps, indent=1, sort_keys=True) + "\n")
    return src


def fixed_width(con, path: Path, table: str, fields: str) -> None:
    con.execute(f"""
        CREATE OR REPLACE TABLE {table} AS
        SELECT {fields} FROM read_csv('{path}', columns={{'l': 'VARCHAR'}}, header=false,
             delim='\\x01', quote='', escape='', auto_detect=false)
    """)


def build(work: Path, data: Path, skip_tiles: bool = False) -> dict:
    import duckdb

    heads = json.loads((work / "heads.json").read_text())
    src = fetch_sources(work, heads)
    con = duckdb.connect()
    con.execute("INSTALL spatial; LOAD spatial")
    con.execute("SET threads = 8")
    con.execute("SET geometry_always_xy = true")
    fixed_width(con, src / "ghcnd-stations.txt", "s", """
        rtrim(substr(l, 1, 11)) AS id, substr(l, 13, 8)::DOUBLE AS lat,
        substr(l, 22, 9)::DOUBLE AS lon, substr(l, 32, 6)::DOUBLE AS elev,
        nullif(trim(substr(l, 39, 2)), '') AS state, trim(substr(l, 42, 30)) AS name,
        nullif(trim(substr(l, 73, 3)), '') AS gsn, nullif(trim(substr(l, 77, 3)), '') AS hcn_crn,
        nullif(trim(substr(l, 81, 5)), '') AS wmo_id""")
    fixed_width(con, src / "ghcnd-inventory.txt", "inv", """
        rtrim(substr(l, 1, 11)) AS id, substr(l, 32, 4) AS element,
        substr(l, 37, 4)::INT AS first_year, substr(l, 42, 4)::INT AS last_year""")
    fixed_width(con, src / "ghcnd-countries.txt", "countries",
                "substr(l, 1, 2) AS code, trim(substr(l, 4)) AS country_name")
    fixed_width(con, src / "ghcnd-states.txt", "states",
                "substr(l, 1, 2) AS code, trim(substr(l, 4)) AS state_name")
    con.execute("CREATE TABLE networks (code VARCHAR, network VARCHAR)")
    con.executemany("INSERT INTO networks VALUES (?, ?)", list(NETWORKS.items()))
    con.execute(f"""
        CREATE TABLE files AS SELECT station AS id, count(*) AS n
        FROM read_parquet('{work / "listing.parquet"}') WHERE layout = 'by_station' GROUP BY 1""")

    n_lines = sum(1 for _ in open(src / "ghcnd-stations.txt", "rb"))
    n_stations, n_ids = con.execute("SELECT count(*), count(DISTINCT id) FROM s").fetchone()
    if not (n_stations == n_ids == n_lines):
        raise SystemExit(f"stations: {n_lines} lines, {n_stations} rows, {n_ids} distinct ids")
    unknown = con.execute("SELECT count(*) FROM inv ANTI JOIN s USING (id)").fetchone()[0]
    if unknown:
        raise SystemExit(f"inventory names {unknown} rows for stations missing from the station list")
    bad_net = con.execute(
        "SELECT list(DISTINCT substr(id, 3, 1)) FROM s ANTI JOIN networks ON substr(id, 3, 1) = code"
    ).fetchone()[0]
    if bad_net:
        raise SystemExit(f"network codes not in readme.txt: {bad_net}")

    core = ",\n".join(
        f"min(first_year) FILTER (element = '{e}') AS {e.lower()}_first_year, "
        f"max(last_year) FILTER (element = '{e}') AS {e.lower()}_last_year"
        for e in CORE_ELEMENTS)
    con.execute(f"""
        CREATE TABLE span AS SELECT id, min(first_year) AS first_year, max(last_year) AS last_year,
               count(DISTINCT element)::INT AS element_count, list(DISTINCT element ORDER BY element) AS elements,
               {core}
        FROM inv GROUP BY id""")
    con.execute("""
        CREATE TABLE st AS
        SELECT s.id, s.name, substr(s.id, 1, 2) AS country_code, c.country_name AS country,
               s.state, st.state_name, substr(s.id, 3, 1) AS network_code, n.network,
               CASE WHEN s.elev = -999.9 THEN NULL ELSE s.elev END AS elevation_m,
               coalesce(s.gsn = 'GSN', false) AS gsn, s.hcn_crn, s.wmo_id,
               sp.first_year, sp.last_year, (sp.last_year - sp.first_year + 1) AS record_years,
               coalesce(sp.element_count, 0) AS element_count, coalesce(sp.elements, []::VARCHAR[]) AS elements,
               coalesce(sp.tmax_first_year IS NOT NULL OR sp.tmin_first_year IS NOT NULL, false)
                   AS has_temperature,
               sp.prcp_first_year, sp.prcp_last_year, sp.snow_first_year, sp.snow_last_year,
               sp.snwd_first_year, sp.snwd_last_year, sp.tmax_first_year, sp.tmax_last_year,
               sp.tmin_first_year, sp.tmin_last_year,
               coalesce(f.n, 0)::INT AS by_station_files,
               ST_Point(s.lon, s.lat) AS geometry
        FROM s
        LEFT JOIN countries c ON c.code = substr(s.id, 1, 2)
        LEFT JOIN states st ON st.code = s.state
        LEFT JOIN networks n ON n.code = substr(s.id, 3, 1)
        LEFT JOIN span sp USING (id)
        LEFT JOIN files f USING (id)""")
    if con.execute("SELECT count(*) FROM st").fetchone()[0] != n_stations:
        raise SystemExit("join changed the station count")

    out = data / "stations"
    out.mkdir(parents=True, exist_ok=True)
    raw = work / "stations.raw.parquet"
    # Hilbert order over the data extent, with the id as tiebreak so that a
    # rebuild from the same inputs writes the same bytes.
    con.execute(f"""
        COPY (
          SELECT *, {{'xmin': ST_XMin(geometry), 'ymin': ST_YMin(geometry),
                     'xmax': ST_XMax(geometry), 'ymax': ST_YMax(geometry)}} AS bbox
          FROM st
          ORDER BY ST_Hilbert(geometry, ST_Extent(ST_MakeEnvelope(-180, -90, 180, 90))), id
        ) TO '{raw}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 20000)""")
    final = out / "stations.parquet"
    tmp = work / "stations.gpio.parquet"
    tmp.unlink(missing_ok=True)
    subprocess.run(["gpio", "convert", "geoparquet", str(raw), str(tmp),
                    "--geoparquet-version", "1.1", "--compression", "zstd"], check=True,
                   stdout=subprocess.DEVNULL)
    tmp.replace(final)

    stats = con.execute(f"""
        SELECT count(*), min(first_year), max(last_year),
               min(ST_X(geometry)), min(ST_Y(geometry)), max(ST_X(geometry)), max(ST_Y(geometry)),
               count(*) FILTER (by_station_files = 0), count(*) FILTER (element_count = 0)
        FROM read_parquet('{final}')""").fetchone()
    orphans = con.execute("SELECT list(id ORDER BY id) FROM files ANTI JOIN s USING (id)").fetchone()[0]
    result = {
        "row_count": stats[0], "first_year": stats[1], "last_year": stats[2],
        "bbox": [stats[3], stats[4], stats[5], stats[6]],
        "without_by_station": stats[7], "without_inventory": stats[8],
        "by_station_orphans": orphans or [],
        "sources": {name: heads[name] for name in STATION_FILES},
    }
    if result["row_count"] != n_stations:
        raise SystemExit("GeoParquet row count differs from the station list")
    result["files"] = {final.name: file_fields(final)}
    tiles = out / "stations.pmtiles"
    if skip_tiles:
        # Keep the published tiles: the station files have not changed since
        # they were built. Their size, checksum and the station-file ETags
        # they were built from come from the last stats; tools/sync.py checks
        # those ETags before it asks for a skip.
        previous = json.loads((work / "stations-stats.json").read_text())
        result["files"][tiles.name] = previous["files"][tiles.name]
        result["tiles_sources"] = previous["tiles_sources"]
    else:
        build_tiles(con, final, tiles, work)
        result["files"][tiles.name] = file_fields(tiles)
        result["tiles_sources"] = {name: heads[name]["etag"] for name in STATION_FILES}
    (work / "stations-stats.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    return result


def file_fields(path: Path) -> dict:
    """file:size and a sha256 multihash file:checksum."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return {"file:size": path.stat().st_size, "file:checksum": "1220" + h.hexdigest()}


def build_tiles(con, parquet: Path, pmtiles: Path, work: Path) -> None:
    if not shutil.which("tippecanoe"):
        raise SystemExit("tippecanoe is not on PATH")
    seq = work / "stations.geojsonl"
    cols = ", ".join(TILE_COLUMNS)
    con.execute(f"""
        COPY (SELECT {cols}, geometry FROM read_parquet('{parquet}') ORDER BY last_year NULLS FIRST, id)
        TO '{seq}' (FORMAT gdal, DRIVER 'GeoJSONSeq')""")
    tmp = work / "stations.pmtiles"
    tmp.unlink(missing_ok=True)
    # Below zoom 5 the densest areas are thinned so a world view stays small;
    # from zoom 5 every station north of 85.05 S (the Web Mercator limit) is
    # kept. Measured with tippecanoe-decode. Zoom 8 (about 600 m per pixel) separates
    # neighbouring stations; clients overzoom past it. Input sorted by
    # last year draws the stations that still report on top.
    subprocess.run(["tippecanoe", "-q", "-o", str(tmp), "-l", "stations", "-Z0", "-z8",
                    "-B4", "-r2", "--drop-densest-as-needed",
                    "--preserve-input-order", "--force", str(seq)], check=True)
    tmp.replace(pmtiles)
    seq.unlink()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work", required=True, type=Path)
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--skip-tiles", action="store_true",
                    help="reuse the tiles recorded in <work>/stations-stats.json")
    args = ap.parse_args()
    r = build(args.work.resolve(), args.data.resolve(), skip_tiles=args.skip_tiles)
    print(f"stations: {r['row_count']} rows, years {r['first_year']}-{r['last_year']},"
          f" {r['without_by_station']} without by_station files,"
          f" {len(r['by_station_orphans'])} by_station prefixes not in the station list")


if __name__ == "__main__":
    main()
