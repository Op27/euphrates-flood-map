"""Turn the flood masks into the vector layers every map is drawn from.

Input : data/interim/{grid,flood_masks}.npz, data/raw/cod_ab_syr
Output: data/processed/base.gpkg
        flood (product, governorate), usual_water, governorates, adm3, adm1, adm0, towns, dam

Products: s2_<date> optical, gfm_<date> radar, s2_any and gfm_any = flooded on at least one date.
Outlines are simplified by 15 m (less than one 20 m cell); areas in the tables come from the cells, not from here.

Usage:
    python scripts/06_vector_layers.py
"""
from __future__ import annotations

import pathlib
import sys
from concurrent.futures import ThreadPoolExecutor

import geopandas as gpd
import numpy as np
import pyogrio
from affine import Affine
from rasterio.features import shapes, sieve
from shapely import make_valid
from shapely.geometry import shape
from shapely.ops import unary_union

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import grid as G  # noqa: E402

BASE = G.PROC / "base.gpkg"
PRODUCTS = ["s2_0523", "gfm_0527", "s2_0530", "gfm_0602", "s2_0602", "s2_0607", "gfm_0608", "s2_0612", "s2_any", "gfm_any"]
TOWNS = {"Ar-Raqqa": "Raqqa", "Al-Thawrah": "Tabqa", "Maadan": "Maadan", "Tabni": "Tabni", "Deir-ez-Zor": "Deir ez-Zor",
         "Al Mayadin": "Al Mayadin", "Hajin": "Hajin", "Abu Kamal": "Abu Kamal", "Sabka": "Sabka", "Ashara": "Ashara"}


def polygons(mask: np.ndarray, transform: Affine, tol: float):
    geoms = [shape(s) for s, v in shapes(mask.astype("uint8"), mask=mask, transform=transform) if v]
    return unary_union([make_valid(g.simplify(tol)) for g in geoms])


if __name__ == "__main__":
    g = G.load()
    z = np.load(G.INTERIM / "flood_masks.npz")
    T = Affine(*z["transform"])
    r0, c0 = round((G.Y1 - T.f) / G.RES), round((T.c - G.X0) / G.RES)
    h, w = z["usual"].shape
    gov = g["gov"][r0:r0 + h, c0:c0 + w]
    masks = {p: z[p] for p in PRODUCTS}
    jobs = [(p, n, masks[p] & (gov == c)) for p in PRODUCTS for n, c in G.GOV.items()]
    with ThreadPoolExecutor(4) as ex:
        geo = list(ex.map(lambda j: polygons(j[2], T, 15), jobs))
    flood = gpd.GeoDataFrame({"product": [j[0] for j in jobs], "governorate": [j[1] for j in jobs]}, geometry=geo, crs=G.UTM)

    water = g["wc"] == 80
    water[r0:r0 + h, c0:c0 + w] |= z["usual"]
    water = sieve(water.astype("uint8"), 25, connectivity=8).astype(bool)      # patches under 1 ha
    usual = gpd.GeoDataFrame({"name": ["usual water"]}, geometry=[polygons(water, G.T, 20)], crs=G.UTM)

    rd = lambda n: pyogrio.read_dataframe(G.COD, layer=n).to_crs(G.UTM)  # noqa: E731
    adm3, adm1, adm0, caps = rd("syr_admin3"), rd("syr_admin1"), rd("syr_admin0"), rd("syr_admincapitals")
    adm3 = adm3[adm3["adm1_name"].isin(["Ar-Raqqa", "Deir-ez-Zor"])][["adm3_pcode", "adm3_name", "adm2_name", "adm1_name", "geometry"]]
    pts = {name: caps[(caps["name"] == cod) & caps["adm1_name"].isin(["Ar-Raqqa", "Deir-ez-Zor"])].geometry.iloc[0] for cod, name in TOWNS.items()}
    towns = gpd.GeoDataFrame({"name": list(pts)}, geometry=list(pts.values()), crs=G.UTM)
    dam = gpd.GeoDataFrame({"name": ["Euphrates (Tabqa) Dam"]}, geometry=gpd.points_from_xy([G.DAM[0]], [G.DAM[1]]), crs=G.WGS).to_crs(G.UTM)
    BASE.unlink(missing_ok=True)
    for name, d in {"flood": flood, "usual_water": usual, "adm3": adm3, "adm1": adm1[["adm1_name", "geometry"]],
                    "adm0": adm0[["geometry"]], "towns": towns, "dam": dam}.items():
        d.to_crs(G.WGS).to_file(BASE, layer=name, driver="GPKG")
    flood["km2"] = (flood.area / 1e6).round(1)
    print(flood.drop(columns="geometry").pivot(index="product", columns="governorate", values="km2"))
    print(towns.to_crs(G.WGS).assign(x=lambda d: d.geometry.x.round(3), y=lambda d: d.geometry.y.round(3)).drop(columns="geometry"))
    print(f"base.gpkg {BASE.stat().st_size / 1e6:.1f} MB")
