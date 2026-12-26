"""Read cloud-free Sentinel-2 images of the river corridor (20 m) as a second, independent look at the flood.

Source: Sentinel-2 L2A (Copernicus) as cloud-optimised GeoTIFF on the AWS Open Data programme, found through the public
        catalogue https://earth-search.aws.element84.com/v1 (collection sentinel-2-c1-l2a), no account needed.
        "Contains modified Copernicus Sentinel data 2026"

Input : data/interim/grid.npz (scripts/grid.py)
Output: data/raw/_stac/s2_items.json                         catalogue answer (cached)
        data/raw/s2/<epoch>_{green,swir16,scl}.tif           digital numbers on the common grid, corridor only
        data/raw/s2/images_used.csv

Only the windows that touch the corridor are read, one after the other. Any HTTP error stops the run (no retries).

Usage:
    python scripts/03_download_sentinel2.py
"""
from __future__ import annotations

import csv
import json
import pathlib
import sys

import numpy as np
import rasterio
from rasterio.windows import Window

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import grid as G  # noqa: E402

ITEMS = G.RAW / "_stac" / "s2_items.json"
OUT = G.RAW / "s2"
API = "https://earth-search.aws.element84.com/v1/search"
# epoch -> image dates. One orbit covers the west (Raqqa), the next the east (Deir ez-Zor), up to two days apart.
EPOCHS = {"0513": ["2026-05-13"], "0523": ["2026-05-23"], "0530": ["2026-05-30", "2026-05-31"], "0602": ["2026-06-02"],
          "0607": ["2026-06-05", "2026-06-07"], "0612": ["2026-06-12"]}
BANDS = ["green", "swir16", "scl"]
STEP = 1830  # cells per window (a third of a tile)


def items() -> list[dict]:
    if not ITEMS.exists():
        import requests

        r = requests.post(API, json={"collections": ["sentinel-2-c1-l2a"], "bbox": [38.55, 34.42, 41.0, 36.0], "limit": 250,
                                     "datetime": "2026-05-08T00:00:00Z/2026-06-14T23:59:59Z"},
                          headers={"User-Agent": "euphrates-flood-map/0.1 (personal non-commercial portfolio project)"}, timeout=90)
        if r.status_code in (403, 429):
            sys.exit(f"HTTP {r.status_code} from {r.url} - stopping.")
        r.raise_for_status()
        ITEMS.write_text(json.dumps(r.json()["features"]), encoding="utf-8")
    return json.loads(ITEMS.read_text(encoding="utf-8"))


def read_epoch(dates: list[str], corridor, log: list) -> dict[str, np.ndarray]:
    out = {b: np.zeros((G.H, G.W), "uint16") for b in BANDS}
    todo = [i for i in items() if i["properties"]["datetime"][:10] in dates]
    # fullest images first; later ones only fill gaps
    for it in sorted(todo, key=lambda i: i["properties"].get("s2:nodata_pixel_percentage", 0)):
        band = {k.get("scale"): k.get("offset") for k in it["assets"]["green"]["raster:bands"]}
        assert band == {0.0001: -0.1}, f"unexpected reflectance scaling in {it['id']}"
        t = it["assets"]["swir16"]["proj:transform"]
        c0, r0 = int((t[2] - G.X0) / G.RES), int((G.Y1 - t[5]) / G.RES)  # tile origin on the common grid
        n = 0
        for i in range(0, 5490, STEP):
            for j in range(0, 5490, STEP):
                rs, cs = max(r0 + i, 0), max(c0 + j, 0)
                re, ce = min(r0 + i + STEP, G.H), min(c0 + j + STEP, G.W)
                if re <= rs or ce <= cs:
                    continue
                box = np.s_[rs:re, cs:ce]
                need = corridor[box] & (out["swir16"][box] == 0)
                if need.sum() < 50:
                    continue
                rr, cc = np.where(need)  # shrink the window to the part that is still needed
                rs, re, cs, ce = rs + rr.min(), rs + rr.max() + 1, cs + cc.min(), cs + cc.max() + 1
                box = np.s_[rs:re, cs:ce]
                need = corridor[box] & (out["swir16"][box] == 0)
                got = {}
                for b in BANDS:
                    f = 2 if b == "green" else 1  # green is 10 m: read its 20 m overview
                    with rasterio.open("/vsicurl/" + it["assets"][b]["href"]) as src:
                        got[b] = src.read(1, window=Window((cs - c0) * f, (rs - r0) * f, (ce - cs) * f, (re - rs) * f),
                                          out_shape=(re - rs, ce - cs))
                ok = need & (got["swir16"] > 0) & (got["green"] > 0)
                for b in BANDS:
                    out[b][box][ok] = got[b][ok]
                n += int(ok.sum())
        if n:
            log.append([it["id"], it["properties"]["datetime"], it["properties"].get("eo:cloud_cover"), n])
            print(f"  {it['id']}: {n:,} cells", flush=True)
    return out


def main() -> None:
    corridor = G.load()["corridor"]
    OUT.mkdir(parents=True, exist_ok=True)
    prof = {"driver": "GTiff", "height": G.H, "width": G.W, "count": 1, "dtype": "uint16", "crs": G.UTM, "transform": G.T,
            "nodata": 0, "compress": "deflate", "tiled": True}
    used = OUT / "images_used.csv"
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY=0, GDAL_HTTP_MERGE_CONSECUTIVE_RANGES="YES",
                      CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif", VSI_CACHE=True):
        for epoch, dates in EPOCHS.items():
            if (OUT / f"{epoch}_scl.tif").exists():
                continue
            print(epoch, dates, flush=True)
            log: list = []
            data = read_epoch(dates, corridor, log)
            seen = (data["swir16"][corridor] > 0).mean()
            print(f"  corridor covered: {100 * seen:.1f}%", flush=True)
            for b in BANDS:
                with rasterio.open(OUT / f"{epoch}_{b}.tif", "w", **prof) as dst:
                    dst.write(data[b], 1)
            new = not used.exists()
            with open(used, "a", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["epoch", "image_id", "datetime", "cloud_cover_pct", "cells_used"])
                w.writerows([epoch, *r] for r in log)


if __name__ == "__main__":
    main()
