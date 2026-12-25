#!/usr/bin/env python3
"""The sync's change detection and the builder's pure helpers, offline.

Builds a tiny listing and heads file, and checks that:
- an unchanged listing reports nothing, so a run publishes nothing;
- a rewritten year, a rewritten station and a new station-file ETag each
  mark the collections they feed, and only those;
- the upstream key pattern takes station ids with hyphens and lower case;
- a multipart ETag gives no checksum and a single-part one a multihash;
- the sync reuses tiles only when they were built from today's station
  files, and never leaves a stale local tiles file to be uploaded;
- the build refuses a listing taken while NOAA was rewriting a partition,
  and the lister refuses a data key its pattern does not parse.

Run: python3 tests/test_sync.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import importlib.util  # noqa: E402

if not (importlib.util.find_spec("duckdb") and importlib.util.find_spec("pyarrow")):
    print("error  duckdb and pyarrow are required: pip install duckdb pyarrow")
    raise SystemExit(1)
import duckdb  # noqa: E402

import sync  # noqa: E402
import upstream  # noqa: E402
from build_catalog import bbox_geometry, check_listing, decade_of  # noqa: E402
from ghcn import element_description, md5_multihash  # noqa: E402

errors: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


def obj(key: str, etag: str = "0" * 32, size: int = 10) -> dict:
    import datetime as dt
    return {"Key": key, "Size": size, "ETag": f'"{etag}"',
            "LastModified": dt.datetime(2026, 12, 22, tzinfo=dt.timezone.utc)}


BATCH = "a" * 32
OBJS = [
    obj(f"parquet/by_year/YEAR=2020/ELEMENT=TMAX/{BATCH}_0.snappy.parquet"),
    obj(f"parquet/by_year/YEAR=2021/ELEMENT=PRCP/{BATCH}_0.snappy.parquet"),
    obj(f"parquet/by_station/STATION=USW00094728/ELEMENT=TMAX/{BATCH}_0.snappy.parquet"),
    obj(f"parquet/by_station/STATION=BR00A6-0010/ELEMENT=PRCP/{BATCH}_0.snappy.parquet"),
    obj(f"parquet/by_station/STATION=US10adam001/ELEMENT=PRCP/{BATCH}_0.snappy.parquet"),
]
HEADS = {n: {"etag": "1" * 32, "size": 1, "last_modified": "2026-12-11T00:00:00Z"}
         for n in (*upstream.STATION_FILES, *upstream.DOC_FILES)}


def snapshot(work: Path, objs: list[dict], heads: dict) -> dict:
    rows, odd = upstream.parse(objs)
    check(not odd, f"keys outside the layout: {odd}")
    upstream.write_listing(rows, work / "listing.parquet")
    (work / "heads.json").write_text(json.dumps(heads))
    return sync.fingerprints(work)


with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    base = snapshot(work, OBJS, HEADS)
    check(sync.changes(base, base) == {}, "an unchanged listing must report no change")
    check(set(sync.changes({}, base)) == set(sync.COLLECTIONS), "a first run changes everything")

    # NOAA rewrites 2021 under a new batch id: only daily-by-year changes.
    new_batch = "b" * 32
    rewritten = [o if "YEAR=2021" not in o["Key"] else
                 obj(o["Key"].replace(BATCH, new_batch), etag="2" * 32) for o in OBJS]
    fp = snapshot(work, rewritten, HEADS)
    diff = sync.changes(base, fp)
    check(set(diff) == {"daily-by-year"}, f"a rewritten year changes only daily-by-year, got {diff}")
    check("2021" in diff.get("daily-by-year", [""])[0], f"the changed year is named: {diff}")

    # A rewritten station file changes daily-by-station, and only network W.
    rewritten = [o if "USW00094728" not in o["Key"] else obj(o["Key"], etag="3" * 32) for o in OBJS]
    fp = snapshot(work, rewritten, HEADS)
    diff = sync.changes(base, fp)
    check(set(diff) == {"daily-by-station"}, f"a rewritten station changes daily-by-station, got {diff}")
    check(diff.get("daily-by-station", [""])[0] == "networks W", f"only network W: {diff}")

    # A new station list changes the station table, and through it both daily collections.
    heads = dict(HEADS, **{"ghcnd-stations.txt": dict(HEADS["ghcnd-stations.txt"], etag="4" * 32)})
    fp = snapshot(work, OBJS, heads)
    check(set(sync.changes(base, fp)) == set(sync.COLLECTIONS), "new station files change all three")
    check(fp["tiles"] != base["tiles"], "new station files rebuild the tiles")

    # A station gaining a by_station file changes the station table but not the tiles.
    extra = OBJS + [obj(f"parquet/by_station/STATION=USW00094728/ELEMENT=PRCP/{BATCH}_0.snappy.parquet")]
    fp = snapshot(work, extra, HEADS)
    check(fp["tiles"] == base["tiles"], "a by_station change must not rebuild the tiles")
    check("stations" in sync.changes(base, fp), "a by_station membership change updates the table")

    # The build's guard, called as the build calls it.
    con = duckdb.connect()

    def refused(objs: list[dict]) -> bool:
        rows, _ = upstream.parse(objs)
        upstream.write_listing(rows, work / "listing.parquet")
        try:
            check_listing(con, work / "listing.parquet")
        except SystemExit:
            return True
        return False

    check(not refused(OBJS), "the guard accepts a clean listing")
    check(refused(OBJS + [obj(f"parquet/by_year/YEAR=2020/ELEMENT=TMIN/{new_batch}_0.snappy.parquet")]),
          "the guard refuses a year with two write batches")
    check(refused(OBJS + [obj(f"parquet/by_station/STATION=USW00094728/ELEMENT=PRCP/{new_batch}_0.snappy.parquet")]),
          "the guard refuses a station with two write batches")
    check(refused(OBJS + [obj(f"parquet/by_station/STATION=USW00094728/ELEMENT=TMAX/{BATCH}_1.snappy.parquet")]),
          "the guard refuses a by_station file with part 1")

# Reusing the tiles: stale local stats give way to the published ones, the
# staging tree gets the published tiles, and a local tiles file that is not
# the published one never stays there to be uploaded.
with tempfile.TemporaryDirectory() as tmp:
    from build_stations import file_fields

    work, data = Path(tmp), Path(tmp) / "publish"
    (data / "stations").mkdir(parents=True)
    (work / "heads.json").write_text(json.dumps(HEADS))
    current = {n: HEADS[n]["etag"] for n in upstream.STATION_FILES}
    local = data / "stations" / "stations.pmtiles"
    local.write_bytes(b"old tiles")
    good = Path(tmp) / "published.pmtiles"
    good.write_bytes(b"published tiles")
    published = {"tiles_sources": current, "files": {"stations.pmtiles": file_fields(good)}}
    (work / "stations-stats.json").write_text(json.dumps({"tiles_sources": {}, "files": {}}))
    fetched = []

    def fake_stats(w: Path, stats=published) -> None:
        (w / "stations-stats.json").write_text(json.dumps(stats))

    def fake_tiles(dest: Path, body=b"published tiles") -> None:
        fetched.append(dest)
        dest.write_bytes(body)

    real = sync.fetch_published_stats, sync.fetch_published_tiles
    sync.fetch_published_stats, sync.fetch_published_tiles = fake_stats, fake_tiles
    try:
        check(sync.reusable_tiles(work, data), "published tiles built from today's files are reused")
        check(json.loads((work / "stations-stats.json").read_text()) == published,
              "stale local stats are replaced by the published ones")
        check(local.read_bytes() == b"published tiles", "the stale local tiles are replaced")
        fetched.clear()
        check(sync.reusable_tiles(work, data) and not fetched,
              "tiles already matching the stats are not downloaded again")
        local.unlink()
        sync.fetch_published_tiles = lambda d: fake_tiles(d, b"corrupt")
        check(not sync.reusable_tiles(work, data) and not local.exists(),
              "a download that fails its checksum is removed and the tiles rebuilt")
        sync.fetch_published_stats = lambda w: fake_stats(w, dict(published, tiles_sources={}))
        (work / "stations-stats.json").write_text("{}")
        check(not sync.reusable_tiles(work, data), "tiles from older station files are rebuilt")
    finally:
        sync.fetch_published_stats, sync.fetch_published_tiles = real

rows, odd = upstream.parse([obj("parquet/by_year/YEAR=2020/ELEMENT=TMAX/notahex_0.snappy.parquet")])
check(not rows and odd, "a key outside the layout is reported, not parsed")
check(upstream.unparsed_data(odd) == odd, "an unparsed key inside a partition is data, and fails the listing")
check(upstream.unparsed_data(["parquet/by_year/YEAR=2020/_SUCCESS", "parquet/by_year/YEAR=2020/",
                              "parquet/readme.txt"]) == [],
      "markers and files outside the partitions are not data")

check(md5_multihash("0123456789abcdef0123456789abcdef") == "d501100123456789abcdef0123456789abcdef",
      "a single-part ETag becomes an MD5 multihash")
check(md5_multihash('"0123456789abcdef0123456789abcdef-3"') is None, "a multipart ETag gives no checksum")
check(bbox_geometry([1, 2, 1, 2])["type"] == "Point", "a degenerate bbox is a point")
check(bbox_geometry([0, 0, 1, 1])["type"] == "Polygon", "a bbox is a polygon")
check(decade_of(1763) == "1760s" and decade_of(2026) == "2020s", "decades")
check("tenths of degrees C" in element_description("TMAX"), "TMAX unit")
check("5 cm" in element_description("SN31") and "bare ground" in element_description("SN31"), "soil codes")
check(element_description("ZZZZ") == "Element code not defined in readme.txt", "unknown codes stay unknown")

if errors:
    print("\n".join(f"error  {e}" for e in errors))
    raise SystemExit(1)
print("OK: change detection and builder helpers")
