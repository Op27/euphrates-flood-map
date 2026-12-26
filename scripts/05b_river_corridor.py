"""Share of residents, cropland and land close to the Euphrates below the Euphrates (Tabqa) Dam, by governorate.

Residents = Kontur hexagons, counted by the hexagon's centre. Land and cropland = area of ESA WorldCover 2021 cells.
"Close" = within 5 km of the river's usual channel (grid.py). Low and high = the three Kontur releases.

Input : data/interim/grid.npz, data/interim/kontur_population_SY_*.gpkg, data/raw/cod_ab_syr, data/raw/worldcover_2021
Output: outputs/tables/river_corridor.csv, data/interim/residents_dez.csv (cells drawn in the video)

Usage:
    python scripts/05b_river_corridor.py
"""
from __future__ import annotations

import pathlib
import sys

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import grid as G  # noqa: E402

RELEASES = ("20220630", "20231101", "20261201")
AREAS = {"raqqa": ["Ar-Raqqa"], "dez": ["Deir-ez-Zor"], "total": ["Ar-Raqqa", "Deir-ez-Zor"]}
KM = (3, 5)


def main() -> None:
    g = G.load()
    adm1 = pyogrio.read_dataframe(G.COD, layer="syr_admin1").to_crs(G.UTM).set_index("adm1_name").geometry
    rows = []
    hexes = {}
    for rel in RELEASES:
        kx = pyogrio.read_dataframe(G.INTERIM / f"kontur_population_SY_{rel}.gpkg").to_crs(G.UTM)
        c = kx.geometry.centroid
        i, j = ((G.Y1 - c.y) // G.RES).to_numpy(int), ((c.x - G.X0) // G.RES).to_numpy(int)
        inside = (i >= 0) & (i < G.H) & (j >= 0) & (j < G.W)
        dist = np.full(len(kx), 1e9)                          # outside the grid = far; the river leaves the grid only at the Iraqi border
        dist[inside] = g["dist"][i[inside], j[inside]]
        hexes[rel] = (gpd.GeoSeries(c), kx["population"].to_numpy(float), dist)
    for area, names in AREAS.items():
        shape = adm1.loc[names].union_all()
        for km in KM:
            row = {"area": area, "within_km": km}
            for rel, (c, pop, dist) in hexes.items():
                m = c.within(shape).to_numpy()
                row[f"residents_{rel[:4]}"] = round(pop[m].sum())
                row[f"residents_share_{rel[:4]}"] = round(100 * pop[m & (dist <= km * 1000)].sum() / pop[m].sum(), 1)
            s = [row[f"residents_share_{x[:4]}"] for x in RELEASES]
            near = (g["dist"] <= km * 1000) & np.isin(g["gov"], [G.GOV[a] for a in (("raqqa", "dez") if area == "total" else (area,))])
            row |= {"residents_share_low": min(s), "residents_share_high": max(s),
                    "land_share": round(100 * near.sum() * G.RES ** 2 / shape.area, 1)}
            rows.append(row)
    c, pop, dist = hexes[RELEASES[-1]]
    m = c.within(adm1.loc["Deir-ez-Zor"]).to_numpy() & (pop > 0)
    pd.DataFrame({"x": c.x[m].round(), "y": c.y[m].round(), "near": dist[m] <= 5000}).to_csv(G.INTERIM / "residents_dez.csv", index=False)
    for edge in (g["dist"][0], g["dist"][-1], g["dist"][:, 0], g["dist"][:, -1]):
        d = edge.min()
        print("nearest river cell to a grid edge, km:", round(float(d) / 1000, 1))
    d = pd.DataFrame(rows)
    d.to_csv(G.ROOT / "outputs" / "tables" / "river_corridor.csv", index=False, encoding="utf-8")
    print(d.to_string(index=False))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
