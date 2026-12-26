"""Common analysis grid: UTM zone 37N, 20 m cells, cut to the Euphrates between the Euphrates (Tabqa) Dam and the Iraqi border.

river()     the river's usual channel (ESA WorldCover 2021 water, joined over gaps up to 120 m), without Lake Assad
corridor()  land and water within CORRIDOR_M of that channel, inside Raqqa and Deir ez-Zor governorates
governorate() 1 = Ar-Raqqa, 2 = Deir-ez-Zor (OCHA COD-AB)

Everything is computed once and cached in data/interim/grid.npz.
"""
from __future__ import annotations

import pathlib

import geopandas as gpd
import numpy as np
import pyogrio
import rasterio
from rasterio.features import rasterize
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject
from scipy import ndimage

ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW, INTERIM, PROC = ROOT / "data" / "raw", ROOT / "data" / "interim", ROOT / "data" / "processed"
COD = f"/vsizip/{(RAW / 'cod_ab_syr' / 'syr_admin_boundaries.gdb.zip').as_posix()}"
WORLDCOVER = RAW / "worldcover_2021" / "worldcover_2021_v200_euphrates.tif"
UTM, WGS = "EPSG:32637", "EPSG:4326"
RES = 20
X0, Y1, X1, Y0 = 461000, 3984000, 684000, 3806000  # west, north, east, south edge in metres
W, H = (X1 - X0) // RES, (Y1 - Y0) // RES
T = from_origin(X0, Y1, RES, RES)
HA = RES * RES / 1e4                                # hectares per cell
CORRIDOR_M = 3000
DAM = (38.567, 35.872)                              # Euphrates (Tabqa) Dam, lon/lat (approximate)
GOV = {"raqqa": 1, "dez": 2}
CACHE = INTERIM / "grid.npz"


def _build() -> dict:
    wc = np.zeros((H, W), "uint8")
    with rasterio.open(WORLDCOVER) as src:
        reproject(rasterio.band(src, 1), wc, dst_transform=T, dst_crs=UTM, resampling=Resampling.mode)
    adm1 = pyogrio.read_dataframe(COD, layer="syr_admin1").to_crs(UTM)
    code = adm1["adm1_name"].map({"Ar-Raqqa": 1, "Deir-ez-Zor": 2})
    sel = adm1[code.notna()]
    gov = rasterize(zip(sel.geometry, code[code.notna()].astype(int)), (H, W), transform=T, dtype="uint8")
    dam_x = gpd.GeoSeries.from_xy([DAM[0]], [DAM[1]], crs=WGS).to_crs(UTM).iloc[0].x
    water = ndimage.binary_closing(wc == 80, iterations=3)
    water[:, : int((dam_x - X0) / RES) + 15] = False      # Lake Assad and the dam itself
    lab, _ = ndimage.label(water, np.ones((3, 3)))
    river = lab == np.argmax(np.bincount(lab.ravel())[1:]) + 1
    dist = ndimage.distance_transform_edt(~river) * RES
    corridor = (dist <= CORRIDOR_M) & (gov > 0)
    corridor[:, : int((dam_x - X0) / RES) + 15] = False
    return {"wc": wc, "gov": gov, "river": river, "corridor": corridor, "dist": dist.astype("float32")}


def load() -> dict:
    if not CACHE.exists():
        INTERIM.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(CACHE, **_build())
    with np.load(CACHE) as z:
        return {k: z[k] for k in z.files}


if __name__ == "__main__":
    g = load()
    for name, c in GOV.items():
        print(name, "river km2", round((g["river"] & (g["gov"] == c)).sum() * HA / 100, 1),
              "corridor km2", round((g["corridor"] & (g["gov"] == c)).sum() * HA / 100, 1))
    r, c = np.where(g["corridor"])
    print("corridor rows/cols", r.min(), r.max(), c.min(), c.max(), "of", H, W)
