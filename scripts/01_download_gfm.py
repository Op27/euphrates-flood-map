"""Download Copernicus Global Flood Monitoring (GFM) rasters for the Syrian Euphrates from the public STAC catalogue.

Source: https://stac.eodc.eu/api/v1, collection GFM (Sentinel-1, 20 m, no account needed).
Terms : https://global-flood.emergency.copernicus.eu/terms-of-service/ (free reuse; adapted data must carry
        "Contains modified Copernicus Emergency Management Service information 2026")

Output: data/raw/_stac/items.json            merged STAC search result (cached; --refresh to renew)
        data/raw/gfm/<layer>/<file>.tif      one file per scene, tile and layer
        data/raw/gfm_log.csv                 what was downloaded, from where

One request at a time with a pause; files on disk are never fetched again; the run stops at the first HTTP 403 or 429.

Usage:
    python scripts/01_download_gfm.py --dry-run
    python scripts/01_download_gfm.py
"""
from __future__ import annotations

import argparse
import csv
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
ITEMS = RAW / "_stac" / "items.json"
STAC = "https://stac.eodc.eu/api/v1/search"
USER_AGENT = "euphrates-flood-map/0.1 (personal non-commercial portfolio project)"
BBOX = "38.4,34.35,41.1,36.1"
TILES = {"AF020M_E072N090T3", "AF020M_E072N087T3"}  # Equi7 tiles that hold the river from Tabqa to Abu Kamal
START, END = "2026-05-13", "2026-07-03"
# The four Sentinel-1 passes that see the river between Tabqa and Abu Kamal, by relative orbit and UTC time window.
# Each repeats every 6 days or so; the other passes in the catalogue miss the river.
PASSES = {"D050": ("03:16", "03:20"), "D123": ("03:24", "03:28"), "A043": ("15:14", "15:18"), "A116": ("15:22", "15:26")}
RIVER = [(38.55, 35.87), (39.0, 35.93), (39.35, 35.93), (39.7, 35.80), (39.83, 35.68), (40.0, 35.45), (40.14, 35.34),
         (40.3, 35.2), (40.43, 35.02), (40.55, 34.87), (40.75, 34.68), (40.92, 34.45)]  # rough course, lon/lat
LAYERS = {"ensemble_flood_extent": "flood", "ensemble_water_extent": "water", "exclusion_mask": "exclusion",
          "reference_water_mask": "reference"}
PAUSE_S = 1.0


def check(resp) -> None:
    if resp.status_code in (403, 429):
        sys.exit(f"HTTP {resp.status_code} from {resp.url} - stopping. Check the cause before running again.")
    resp.raise_for_status()


def search(session, refresh: bool) -> list[dict]:
    if ITEMS.exists() and not refresh:
        return json.loads(ITEMS.read_text(encoding="utf-8"))
    out: dict[str, dict] = {}
    months = [("2026-05-01", "2026-05-20"), ("2026-05-20", "2026-06-05"), ("2026-06-05", "2026-06-20"),
              ("2026-06-20", "2026-07-10")]  # short windows, so every answer fits in one page
    for a, b in months:
        r = session.get(STAC, params={"collections": "GFM", "bbox": BBOX, "limit": 500,
                                      "datetime": f"{a}T00:00:00Z/{b}T23:59:59Z"}, timeout=120)
        check(r)
        d = r.json()
        assert len(d["features"]) == d.get("numberMatched", len(d["features"])), "more than one page: shorten the window"
        out.update({f["id"]: f for f in d["features"]})
        time.sleep(PAUSE_S)
    items = sorted(out.values(), key=lambda f: f["id"])
    ITEMS.parent.mkdir(parents=True, exist_ok=True)
    ITEMS.write_text(json.dumps(items), encoding="utf-8")
    return items


def on_river(path: pathlib.Path) -> bool:
    """True when the scene has valid pixels within about 6 km of the river (other scenes are not needed)."""
    import numpy as np
    import rasterio
    from rasterio.warp import transform
    from rasterio.windows import from_bounds

    with rasterio.open(path) as src:
        xs, ys = transform("EPSG:4326", src.crs, *zip(*RIVER))
        for (xa, ya), (xb, yb) in zip(zip(xs, ys), list(zip(xs, ys))[1:]):
            for f in np.linspace(0, 1, 6):
                x, y = xa + f * (xb - xa), ya + f * (yb - ya)
                a = src.read(1, window=from_bounds(x - 6000, y - 6000, x + 6000, y + 6000, src.transform),
                             boundless=True, fill_value=255)
                if (a != 255).any():
                    return True
    return False


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--refresh", action="store_true", help="repeat the catalogue search")
    a = p.parse_args()
    import requests

    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    scenes = []
    for it in search(s, a.refresh):
        pr = it["properties"]
        day, clock = pr["datetime"][:10], pr["datetime"][11:16]
        if pr["Equi7Tile"] in TILES and START <= day <= END and any(u <= clock <= v for u, v in PASSES.values()):
            scenes.append(it)
    # the flood layer first (small files); it shows which scenes hold the river, and only those get the other layers
    fetch(s, scenes, "ensemble_flood_extent", a.dry_run)
    if a.dry_run:
        return
    used = [it for it in scenes if on_river(target(it, "ensemble_flood_extent"))]
    print(f"{len(used)} of {len(scenes)} scenes hold the river")
    (RAW / "gfm" / "scenes_used.json").write_text(json.dumps(sorted(it["id"] for it in used), indent=0), encoding="utf-8")
    for asset in list(LAYERS)[1:]:
        fetch(s, used, asset, False)


def target(item: dict, asset: str) -> pathlib.Path:
    return RAW / "gfm" / LAYERS[asset] / item["assets"][asset]["href"].rsplit("/", 1)[1]


def fetch(session, items: list[dict], asset: str, dry: bool) -> None:
    want = {target(it, asset): (it["id"], it["assets"][asset]["href"]) for it in items if asset in it["assets"]}
    lacking = [it["id"] for it in items if asset not in it["assets"]]
    new = {d: v for d, v in want.items() if not d.exists()}
    print(f"{LAYERS[asset]}: {len(want)} files, {len(new)} to download" + (f"; {len(lacking)} scenes without this layer: {lacking}" if lacking else ""), flush=True)
    if dry:
        return
    log = RAW / "gfm_log.csv"
    for dest, (sid, url) in new.items():
        dest.parent.mkdir(parents=True, exist_ok=True)
        r = session.get(url, timeout=180)
        check(r)
        part = dest.with_suffix(".part")
        part.write_bytes(r.content)
        part.replace(dest)
        with open(log, "a", encoding="utf-8", newline="") as f:
            csv.writer(f).writerow([sid, LAYERS[asset], url, dest.name, dest.stat().st_size])
        time.sleep(PAUSE_S)


if __name__ == "__main__":
    main()
