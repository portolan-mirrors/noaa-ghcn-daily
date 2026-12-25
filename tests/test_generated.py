#!/usr/bin/env python3
"""Every collection that has items publishes a stac-geoparquet index of them.

A collection with items needs either an items.parquet registered with the
collection-mirror role, holding one row per item, or, where each item is
itself a partition of a larger index, a stac-geoparquet data asset on every
item. A single-file collection carries its data at collection level and has
no items (PORTO-CORE-017, rashid PTL-COL-001), so it owes no index; the test
says so rather than skipping it silently.

Each index must have the stac-geoparquet columns stac_version, assets, bbox
and geometry. The files live in data_dir; in CI they come from
`tools/build_catalog.py --from-published`.

Run: python3 tests/test_generated.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from publish import load_config  # noqa: E402

config = load_config()
BASE = ROOT / config["publish_dir"]
DATA = (ROOT / config["data_dir"]).resolve()
REQUIRED = {"stac_version", "assets", "bbox", "geometry"}

try:
    import pyarrow.parquet as pq
except ImportError:
    print("error  pyarrow is not installed: pip install pyarrow")
    raise SystemExit(1)

errors: list[str] = []


def staged(doc_path: Path, href: str) -> Path:
    target = (doc_path.parent / href).resolve()
    return DATA / target.relative_to(BASE.resolve())


def check_index(path: Path, rows: int | None, where: str) -> None:
    if not path.exists():
        errors.append(f"{where}: {path} is missing")
        return
    schema = pq.read_schema(path)
    missing = REQUIRED - set(schema.names)
    if missing:
        errors.append(f"{where}: {path.name} lacks stac-geoparquet columns {sorted(missing)}")
    if b"geo" not in (schema.metadata or {}):
        errors.append(f"{where}: {path.name} has no GeoParquet metadata")
    if rows is not None and pq.read_metadata(path).num_rows != rows:
        errors.append(f"{where}: {path.name} has {pq.read_metadata(path).num_rows} rows, expected {rows}")


def items_under(coll_path: Path) -> list[Path]:
    """Item JSON reachable from a collection, through any subcatalogs."""
    out, queue = [], [coll_path]
    while queue:
        doc_path = queue.pop()
        doc = json.loads(doc_path.read_text())
        for link in doc.get("links", []):
            target = (doc_path.parent / link.get("href", "")).resolve()
            if link.get("rel") == "item":
                out.append(target)
            elif link.get("rel") == "child":
                queue.append(target)
    return out


collections = sorted(BASE.glob("*/collection.json"))
if not collections:
    errors.append("no collections under catalog/")
exempt = []
for coll_path in collections:
    coll = json.loads(coll_path.read_text())
    where = coll_path.relative_to(ROOT)
    items = items_under(coll_path)
    if not items:
        data_assets = [a for a in coll.get("assets", {}).values() if "data" in a.get("roles", [])]
        if not data_assets:
            errors.append(f"{where}: no items and no collection-level data asset")
        exempt.append(coll["id"])
        continue
    mirrors = [a for a in coll.get("assets", {}).values() if "collection-mirror" in a.get("roles", [])]
    if mirrors:
        for a in mirrors:
            check_index(staged(coll_path, a["href"]), len(items), str(where))
        continue
    for item_path in items:
        item = json.loads(item_path.read_text())
        parts = [a for a in item.get("assets", {}).values()
                 if "data" in a.get("roles", []) and a.get("href", "").endswith(".parquet")
                 and "://" not in a["href"]]
        if not parts:
            errors.append(f"{item_path.relative_to(ROOT)}: collection has no items.parquet and this "
                          "item has no stac-geoparquet partition")
        for a in parts:
            check_index(staged(item_path, a["href"]), item["properties"].get("table:row_count"),
                        str(item_path.relative_to(ROOT)))

if errors:
    print("\n".join(f"error  {e}" for e in errors))
    raise SystemExit(1)
print(f"OK: {len(collections) - len(exempt)} collection(s) with items have a stac-geoparquet index;"
      f" single-file and exempt: {', '.join(exempt) or 'none'}")
