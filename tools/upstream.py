#!/usr/bin/env python3
"""List the upstream parquet partitions and the station files, cheaply.

Reads only object metadata from s3://noaa-ghcn-pds (anonymous): a
ListObjectsV2 walk of parquet/by_year/ (about 15 pages) and of
parquet/by_station/ (about 800 pages, split by station-id prefix and run on
16 threads), plus one HEAD per station metadata file. No data bytes are read.

Writes:
  <work>/listing.parquet   one row per parquet object
  <work>/heads.json        ETag, size and Last-Modified of each station file

    python3 tools/upstream.py --work ../noaa-ghcn-daily-work
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ghcn import BUCKET, BY_STATION, BY_YEAR, STATION_FILES  # noqa: E402

KEY = re.compile(
    r"parquet/(?P<layout>by_year|by_station)/"
    r"(?:YEAR=(?P<year>\d{4})|STATION=(?P<station>[^/=]{11}))/"
    r"ELEMENT=(?P<element>[A-Z0-9]{4})/"
    r"(?P<batch>[0-9a-f]{32})_(?P<part>\d+)\.snappy\.parquet"
)
WORKERS = 16
# NOAA's documentation files, carried as metadata assets.
DOC_FILES = ("ghcnd-version.txt", "readme.txt", "readme-by_year.txt", "readme-by_station.txt")


def client():
    import boto3
    from botocore import UNSIGNED
    from botocore.config import Config

    return boto3.session.Session().client(
        "s3", region_name="us-east-1",
        config=Config(signature_version=UNSIGNED, retries={"max_attempts": 10, "mode": "standard"},
                      max_pool_connections=WORKERS))


def list_prefix(s3, prefix: str, delimiter: str | None = None):
    """(objects, common prefixes) under prefix."""
    objs, prefixes = [], []
    kwargs = {"Bucket": BUCKET, "Prefix": prefix}
    if delimiter:
        kwargs["Delimiter"] = delimiter
    for page in s3.get_paginator("list_objects_v2").paginate(**kwargs):
        objs.extend(page.get("Contents", []))
        prefixes.extend(p["Prefix"] for p in page.get("CommonPrefixes", []))
    return objs, prefixes


def parse(objs: list[dict]) -> tuple[list[dict], list[str]]:
    """Rows for keys that follow the partition layout; other keys returned apart."""
    rows, odd = [], []
    for o in objs:
        m = KEY.fullmatch(o["Key"])
        if not m:
            odd.append(o["Key"])
            continue
        rows.append({
            "layout": m["layout"], "key": o["Key"],
            "year": int(m["year"]) if m["year"] else None,
            "station": m["station"], "element": m["element"],
            "batch": m["batch"], "part": int(m["part"]),
            "size": int(o["Size"]), "etag": o["ETag"].strip('"'),
            "last_modified": o["LastModified"].strftime("%Y-%m-%dT%H:%M:%SZ"),
        })
    return rows, odd


def unparsed_data(odd: list[str]) -> list[str]:
    """Keys inside a YEAR= or STATION= partition that look like data but do
    not follow the layout. Directory markers and job markers such as
    _SUCCESS are not data. A data file the pattern misses would drop out of
    the listing, and with it out of the published index, so it is an error.
    """
    out = []
    for key in odd:
        name = key.rsplit("/", 1)[-1]
        if not name or name.startswith(("_", ".")):
            continue
        if "/YEAR=" in key or "/STATION=" in key:
            out.append(key)
    return out


def list_all(s3) -> tuple[list[dict], list[str]]:
    year_objs, _ = list_prefix(s3, BY_YEAR)
    # Split by_station by the first three characters of the station id
    # (country code and network code), which keeps every page full.
    _, stations = list_prefix(s3, BY_STATION, delimiter="/")
    groups = sorted({p[len(BY_STATION):len(BY_STATION) + len("STATION=") + 3] for p in stations})
    with ThreadPoolExecutor(WORKERS) as pool:
        parts = list(pool.map(lambda g: list_prefix(s3, BY_STATION + g)[0], groups))
    station_objs = [o for part in parts for o in part]
    rows, odd = parse(year_objs + station_objs)
    bad = unparsed_data(odd)
    if bad:
        raise SystemExit(f"{len(bad)} data keys do not follow the partition layout,"
                         f" e.g. {bad[:3]}; update KEY in tools/upstream.py")
    listed = {r["station"] for r in rows if r["layout"] == "by_station"}
    expected = {p[len(BY_STATION) + len("STATION="):-1] for p in stations}
    if listed != expected:
        missing = sorted(expected - listed)[:5]
        raise SystemExit(f"by_station listing incomplete: {len(expected - listed)} station prefixes"
                         f" have no parsed objects, e.g. {missing}")
    return rows, odd


def heads(s3) -> dict:
    out = {}
    for name in STATION_FILES + DOC_FILES:
        h = s3.head_object(Bucket=BUCKET, Key=name)
        out[name] = {"etag": h["ETag"].strip('"'), "size": h["ContentLength"],
                     "last_modified": h["LastModified"].strftime("%Y-%m-%dT%H:%M:%SZ")}
    out["ghcnd-version.txt"]["text"] = s3.get_object(
        Bucket=BUCKET, Key="ghcnd-version.txt")["Body"].read().decode("utf-8", "replace").strip()
    return out


def write_listing(rows: list[dict], path: Path) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    rows = sorted(rows, key=lambda r: r["key"])
    schema = pa.schema([
        ("layout", pa.string()), ("key", pa.string()), ("year", pa.int32()),
        ("station", pa.string()), ("element", pa.string()), ("batch", pa.string()),
        ("part", pa.int32()), ("size", pa.int64()), ("etag", pa.string()),
        ("last_modified", pa.string()),
    ])
    table = pa.Table.from_pylist(rows, schema=schema)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part.parquet")
    pq.write_table(table, tmp, compression="zstd")
    tmp.replace(path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work", required=True, type=Path)
    args = ap.parse_args()
    s3 = client()
    rows, odd = list_all(s3)
    write_listing(rows, args.work / "listing.parquet")
    h = heads(s3)
    h["unparsed_keys"] = odd
    (args.work / "heads.json").write_text(json.dumps(h, indent=1, sort_keys=True) + "\n")
    n_year = sum(r["layout"] == "by_year" for r in rows)
    print(f"listed {n_year} by_year and {len(rows) - n_year} by_station objects;"
          f" {len(odd)} keys outside the layout")


if __name__ == "__main__":
    main()
