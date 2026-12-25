#!/usr/bin/env python3
"""Bring the catalog in step with s3://noaa-ghcn-pds. Does nothing when nothing changed.

The probe is the bucket listing itself (tools/upstream.py: about 820 LIST
requests and a few HEADs, no data bytes). From it this script computes one
fingerprint per year partition, per station network and for the station
files, and compares them with tools/upstream.json, the state committed with
the last sync:

* nothing differs: print so and stop. The catalog stays as it is.
* something differs: rebuild the station table (the tiles only when the
  station files changed), every STAC object, the year items and the station
  index partitions; stamp `updated` on each collection whose inputs changed;
  write the new fingerprints. tools/upload_data.py then uploads only the data
  files whose bytes changed, and tools/publish.py only the changed JSON.

NODD rewrites whole partitions under new file names, so a changed year or
network is rebuilt whole; the build reads only the listing, so that costs
seconds.

    python3 tools/sync.py                 # probe, rebuild what changed
    python3 tools/sync.py --probe-only    # report what changed, write nothing
    python3 tools/sync.py --force         # rebuild and restamp everything

In GitHub Actions it writes `changed=true|false|probe` to $GITHUB_OUTPUT.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from ghcn import STATION_FILES  # noqa: E402

STATE = HERE / "upstream.json"
COLLECTIONS = ("stations", "daily-by-year", "daily-by-station")


def sha(lines) -> str:
    h = hashlib.sha256()
    for line in lines:
        h.update(line.encode())
        h.update(b"\n")
    return h.hexdigest()[:16]


def fingerprints(work: Path) -> dict:
    """Fingerprints of everything the build reads, from the listing and heads."""
    import duckdb

    heads = json.loads((work / "heads.json").read_text())
    con = duckdb.connect()
    listing = work / "listing.parquet"

    def rows(where: str, group: str) -> dict[str, str]:
        got = con.execute(f"""
            SELECT {group} AS g, list(key || ' ' || size || ' ' || etag ORDER BY key)
            FROM read_parquet('{listing}') WHERE {where} GROUP BY 1 ORDER BY 1""").fetchall()
        return {str(g): sha(lines) for g, lines in got}

    station_files = sha(f"{n} {heads[n]['etag']}" for n in STATION_FILES)
    # The station table also counts each station's by_station files.
    counts = con.execute(f"""
        SELECT list(station || ' ' || n ORDER BY station) FROM (
          SELECT station, count(*) AS n FROM read_parquet('{listing}')
          WHERE layout = 'by_station' GROUP BY 1)""").fetchone()[0] or []
    doc = {n: heads[n]["etag"] for n in ("readme.txt", "readme-by_year.txt", "readme-by_station.txt")}
    return {
        "tiles": station_files,
        "stations": sha([station_files, sha(counts), doc["readme.txt"]]),
        "years": rows("layout = 'by_year'", "year"),
        "networks": rows("layout = 'by_station'", "substr(station, 3, 1)"),
        "by_year_docs": doc["readme-by_year.txt"],
        "by_station_docs": doc["readme-by_station.txt"],
    }


def changes(old: dict, new: dict) -> dict[str, list[str]]:
    """What differs, per collection, in words a log reader can act on."""
    out = {c: [] for c in COLLECTIONS}
    if old.get("stations") != new["stations"]:
        out["stations"].append("station files or by_station membership")
    for key, coll in (("years", "daily-by-year"), ("networks", "daily-by-station")):
        o, n = old.get(key, {}), new[key]
        diff = sorted(k for k in set(o) | set(n) if o.get(k) != n.get(k))
        if diff:
            shown = ", ".join(diff[:12]) + (f" and {len(diff) - 12} more" if len(diff) > 12 else "")
            out[coll].append(f"{key} {shown}")
    if old.get("by_year_docs") != new["by_year_docs"]:
        out["daily-by-year"].append("readme-by_year.txt")
    if old.get("by_station_docs") != new["by_station_docs"]:
        out["daily-by-station"].append("readme-by_station.txt")
    # Year bboxes and the index geometry come from the station table.
    if out["stations"]:
        for coll in ("daily-by-year", "daily-by-station"):
            out[coll].append("station table")
    return {c: v for c, v in out.items() if v}


def github_output(**kv) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def run(*args: str) -> None:
    subprocess.run([sys.executable, *args], check=True)


def tile_sources(work: Path) -> dict:
    """The station-file ETags the current station files have."""
    heads = json.loads((work / "heads.json").read_text())
    return {name: heads[name]["etag"] for name in STATION_FILES}


def fetch_published_stats(work: Path) -> None:
    """Replace the local stats and cached spans with the published ones.

    The published listing carries them in its key-value metadata. The fresh
    listing and heads from this run are kept.
    """
    import shutil
    import urllib.request

    import pyarrow.parquet as pq
    from build_catalog import SIDECARS, public_url

    tmp = work / "published-listing.parquet"
    with urllib.request.urlopen(public_url("sync/listing.parquet"), timeout=120) as r, \
            open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    meta = pq.read_schema(tmp).metadata or {}
    for key, name in SIDECARS.items():
        if name != "heads.json" and key in meta:
            (work / name).write_bytes(meta[key])
    tmp.unlink()


def fetch_published_tiles(dest: Path) -> None:
    """Download the published tiles to dest."""
    import shutil
    import urllib.request

    from build_catalog import public_url

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".download")
    with urllib.request.urlopen(public_url("stations/stations.pmtiles"), timeout=300) as r, \
            open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    tmp.replace(dest)


def reusable_tiles(work: Path, data: Path) -> bool:
    """Whether the build can skip tippecanoe and keep the published tiles.

    Only when the stats on hand say the tiles were built from today's
    station files. Local stats from an older build (a maintainer's work
    directory behind main) are replaced with the published ones first. The
    staging tree then gets the published tiles, checked against the stats,
    so the gates see them and tools/upload_data.py finds nothing to send; a
    local tiles file that is not the published one is never left there.
    """
    from build_stations import file_fields

    want = tile_sources(work)
    stats_path = work / "stations-stats.json"
    stats = json.loads(stats_path.read_text()) if stats_path.exists() else {}
    if stats.get("tiles_sources") != want:
        fetch_published_stats(work)
        stats = json.loads(stats_path.read_text()) if stats_path.exists() else {}
    if stats.get("tiles_sources") != want:
        print("the published tiles were not built from the current station files; rebuilding them")
        return False
    local = data / "stations" / "stations.pmtiles"
    recorded = stats["files"]["stations.pmtiles"]
    if local.exists() and file_fields(local) == recorded:
        return True
    if local.exists():
        print(f"replacing {local}: it is not the published tiles")
        local.unlink()
    fetch_published_tiles(local)
    if file_fields(local) != recorded:
        local.unlink()
        print("the published tiles do not match their recorded checksum; rebuilding them")
        return False
    return True


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work", type=Path, default=ROOT.parent / "noaa-ghcn-daily-work")
    ap.add_argument("--data", type=Path, default=None, help="default: <work>/publish")
    ap.add_argument("--probe-only", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="report what changed and stop")
    ap.add_argument("--force", action="store_true", help="rebuild and restamp every collection")
    args = ap.parse_args()
    work = args.work.resolve()
    data = (args.data or work / "publish").resolve()
    work.mkdir(parents=True, exist_ok=True)

    state = json.loads(STATE.read_text()) if STATE.exists() else {"fingerprints": {}, "updated": {}}
    run(str(HERE / "upstream.py"), "--work", str(work))
    new = fingerprints(work)
    diff = changes(state["fingerprints"], new)
    if args.force:
        diff = {c: ["forced"] for c in COLLECTIONS}
    for coll, why in diff.items():
        print(f"changed  {coll}: {'; '.join(why)}")
    if not diff:
        print("nothing changed upstream since the last sync")
        github_output(changed="false")
        return
    if args.probe_only or args.dry_run:
        github_output(changed="probe")
        return

    # Tiles only when the station files changed. Skipped, the published
    # tiles stay, and the build reuses their recorded size and checksum.
    # A clean work directory (CI) starts from the published stats and the
    # cached spans, whether or not the tiles are rebuilt.
    if not (work / "stations-stats.json").exists() or not (work / "spans.json").exists():
        fetch_published_stats(work)
    rebuild_tiles = args.force or state["fingerprints"].get("tiles") != new["tiles"]
    if not rebuild_tiles:
        rebuild_tiles = not reusable_tiles(work, data)
    stations_parquet = data / "stations" / "stations.parquet"
    cmd = [str(HERE / "build_stations.py"), "--work", str(work), "--data", str(data)]
    if not rebuild_tiles:
        cmd.append("--skip-tiles")
    run(*cmd)
    if not stations_parquet.exists():
        raise SystemExit("build_stations.py wrote no station table")

    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for coll in diff:
        state["updated"][coll] = now
    for coll in COLLECTIONS:
        state["updated"].setdefault(coll, now)
    state["fingerprints"] = new
    # build_catalog.py reads the sync times from the state file. Restore the
    # old state if the build fails, so the next run sees the change again.
    previous = STATE.read_text() if STATE.exists() else None
    STATE.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
    try:
        run(str(HERE / "build_catalog.py"), "--work", str(work), "--data", str(data))
    except BaseException:
        if previous is None:
            STATE.unlink()
        else:
            STATE.write_text(previous)
        raise
    github_output(changed="true", tiles="true" if rebuild_tiles else "false")


if __name__ == "__main__":
    main()
