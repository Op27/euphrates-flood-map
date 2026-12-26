"""Combine the GFM scenes into seven three-day looks at the river, on the common grid.

Four Sentinel-1 passes cross the river within about 48 hours and the pattern repeats every six days, so each look
combines the same passes. A cell counts as flooded when at least one pass in the look shows flood.

Input : data/raw/gfm/{flood,water,exclusion}/*.tif, data/interim/grid.npz
Output: data/interim/gfm_<look>.npz   flood, water (uint8, number of passes), seen (passes with a usable reading)

GFM values: 1 = flood / water, 0 = none, 255 = no data. Exclusion mask: 1 = Sentinel-1 cannot tell (GFM's own mask).

Usage:
    python scripts/04_gfm_composites.py
"""
from __future__ import annotations

import pathlib
import re
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import grid as G  # noqa: E402

LOOKS = {"0515": ("20260513", "20260515"), "0521": ("20260519", "20260521"), "0527": ("20260525", "20260527"),
         "0602": ("20260531", "20260602"), "0608": ("20260606", "20260608"), "0615": ("20260612", "20260615"),
         "0620": ("20260619", "20260620")}


def files(layer: str, look: str) -> dict[str, pathlib.Path]:
    a, b = LOOKS[look]
    out = {}
    for f in sorted((G.RAW / "gfm" / layer).glob("*.tif")):
        m = re.search(r"_(\d{8})T(\d{6})_VV_AF020M_(E\d+N\d+)T3", f.name)
        if m and a <= m[1] <= b:
            out["_".join(m.groups())] = f
    return out


def warped(path: pathlib.Path, r: slice, c: slice) -> np.ndarray:
    with rasterio.open(path) as src, WarpedVRT(src, crs=G.UTM, transform=G.T, width=G.W, height=G.H,
                                               resampling=Resampling.nearest, src_nodata=255, nodata=255) as v:
        return v.read(1, window=((r.start, r.stop), (c.start, c.stop)))


def one(look: str) -> str:
    corr = G.load()["corridor"]
    rr, cc = np.where(corr.any(1))[0], np.where(corr.any(0))[0]
    r, c = slice(rr[0], rr[-1] + 1), slice(cc[0], cc[-1] + 1)
    corr = corr[r, c]
    layers = {n: np.zeros(corr.shape, "uint8") for n in ("flood", "water", "seen", "covered")}
    water, excl = files("water", look), files("exclusion", look)
    n = 0
    for sid, wf in water.items():
        ff = next((G.RAW / "gfm" / "flood").glob(f"ENSEMBLE_FLOOD_{sid.replace('_', 'T', 1).split('_')[0]}_VV_AF020M_{sid.split('_')[-1]}T3.tif"))
        fl, wa = warped(ff, r, c), warped(wf, r, c)
        ex = warped(excl[sid], r, c) if sid in excl else np.zeros(corr.shape, "uint8")
        n += 1
        layers["flood"] += (fl == 1) & corr
        layers["water"] += (wa == 1) & corr
        layers["covered"] += ((fl != 255) | (ex != 255)) & corr
        layers["seen"] += (fl != 255) & (ex != 1) & corr
    full = {k: np.zeros((G.H, G.W), "uint8") for k in layers}
    for k in layers:
        full[k][r, c] = layers[k]
    np.savez_compressed(G.INTERIM / f"gfm_{look}.npz", **full)
    a = corr.sum()
    return (f"{look}: {n} scenes; corridor covered {100 * (layers['covered'] > 0).sum() / a:.1f}%, "
            f"readable {100 * (layers['seen'] > 0).sum() / a:.1f}%; flood {(layers['flood'] > 0).sum() * G.HA / 100:.1f} km2")


if __name__ == "__main__":
    G.load()
    with ProcessPoolExecutor(4) as ex:
        for line in ex.map(one, LOOKS):
            print(line, flush=True)
