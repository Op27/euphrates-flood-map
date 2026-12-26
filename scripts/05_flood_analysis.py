"""Flooded land by date, and the cropland and residents on it, from two independent satellites.

Optical  Sentinel-2: a cell is open water when MNDWI = (green - swir16) / (green + swir16) > 0
Radar    Sentinel-1: the flood layer of the Copernicus Global Flood Monitoring service (GFM)

Usual water = permanent water in ESA WorldCover 2021 + water on the Sentinel-2 image of 13 May 2026, before the flood
(by MNDWI or by the image's own scene classification, which also catches the river where the sun glints on it).
Flooded land = open water outside usual water, within 3 km of the river. Patches under 0.2 ha are dropped.
Cloud shadows look like water, so on optical images a cell within 500 m of cloud or shadow counts only when another
image, optical or radar, also shows flood there.
Both sensors see open water only: water under standing crops, trees or between buildings is missed.

Input : data/interim/{grid,gfm_*}.npz, data/raw/s2/*.tif, data/raw/cod_ab_syr, data/raw/kontur_population_syr/*.gpkg.gz
Output: outputs/tables/flood_area_by_date.csv, flood_summary.csv, exposure_by_subdistrict.csv,
        exposure_summary.csv, open_water_by_date.csv,
        data/interim/flood_masks.npz (read by 06_vector_layers.py)

Usage:
    python scripts/05_flood_analysis.py
"""
from __future__ import annotations

import gzip
import pathlib
import shutil
import sys

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import rasterio
from rasterio.features import rasterize
from rasterio.transform import from_origin
from scipy import ndimage

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import grid as G  # noqa: E402

TAB = G.ROOT / "outputs" / "tables"
S2 = {"0513": "13 May", "0523": "23 May", "0530": "30–31 May", "0602": "2 June", "0607": "5–7 June", "0612": "12 June"}
GFM = {"0515": "13–15 May", "0521": "19–21 May", "0527": "25–27 May", "0602": "31 May–2 June", "0608": "6–8 June",
       "0615": "12–15 June", "0620": "19–20 June"}
THRESHOLDS = {"mid": 0.0, "low": 0.1, "high": -0.1}   # MNDWI; low and high give the sensitivity range
CLOUD_M = 500
MIN_CELLS = 5                                         # 0.2 ha
CROP, BUILT, WATER = 40, 50, 80                       # ESA WorldCover classes
RELEASES = ("20220630", "20231101", "20261201")


def clean(mask: np.ndarray) -> np.ndarray:
    lab, _ = ndimage.label(mask, np.ones((3, 3)))
    size = np.bincount(lab.ravel())
    size[0] = 0
    return (size >= MIN_CELLS)[lab]


def beside(cloud: np.ndarray, block: int = 5) -> np.ndarray:
    """Cells within CLOUD_M of a flagged cell, worked out on 100 m blocks."""
    h, w = cloud.shape
    pad = np.pad(cloud, ((0, -h % block), (0, -w % block)))
    coarse = pad.reshape(pad.shape[0] // block, block, -1, block).any((1, 3))
    dist = ndimage.distance_transform_edt(~coarse) * G.RES * block if coarse.any() else np.full(coarse.shape, 1e9)
    return np.kron(dist <= CLOUD_M, np.ones((block, block), bool))[:h, :w]


def main() -> None:
    TAB.mkdir(parents=True, exist_ok=True)
    g = G.load()
    rr, cc = np.where(g["corridor"].any(1))[0], np.where(g["corridor"].any(0))[0]
    r, c = slice(rr[0], rr[-1] + 1), slice(cc[0], cc[-1] + 1)
    corridor, gov, wc = (g[k][r, c] for k in ("corridor", "gov", "wc"))
    T = from_origin(G.X0 + c.start * G.RES, G.Y1 - r.start * G.RES, G.RES, G.RES)

    def band(epoch: str, name: str) -> np.ndarray:
        with rasterio.open(G.RAW / "s2" / f"{epoch}_{name}.tif") as src:
            return src.read(1, window=((r.start, r.stop), (c.start, c.stop))).astype("float32")

    mndwi, cloud, scl = {}, {}, {}
    for e in S2:
        a, b = band(e, "green") - 1000, band(e, "swir16") - 1000    # processing baseline 04.00+ offset
        mndwi[e] = (a - b) / np.maximum(a + b, 1)
        scl[e] = band(e, "scl")
        cloud[e] = np.isin(scl[e], (3, 8, 9, 10)) & corridor     # shadow, cloud, thin cloud

    radar = {k: clean(np.load(G.INTERIM / f"gfm_{k}.npz")["flood"][r, c] > 0) for k in GFM}
    near_cloud = {e: beside(cloud[e]) for e in S2}
    masks, rows, usual = {}, [], {}

    def row(sensor, look, label, m, th=""):
        for name, code in (("total", None), ("raqqa", 1), ("dez", 2)):
            s = m if code is None else m & (gov == code)
            rows.append({"sensor": sensor, "look": look, "dates": label, "threshold": th, "area": name,
                         "flooded_km2": round(s.sum() * G.HA / 100, 2), "cropland_ha": round((s & (wc == CROP)).sum() * G.HA, 1),
                         "built_up_ha": round((s & (wc == BUILT)).sum() * G.HA, 1),
                         "cloud_or_shadow_km2": round(cloud[look].sum() * G.HA / 100, 2) if sensor == "optical" else ""})

    for th, v in THRESHOLDS.items():
        usual[th] = ((wc == WATER) | (mndwi["0513"] > v) | (scl["0513"] == 6)) & corridor
        looks = S2 if th == "mid" else {"0530": S2["0530"]}      # the threshold range is worked out for the peak only
        if th == "mid":
            wet = {e: clean((mndwi[e] > v) & corridor & ~usual[th]) for e in S2}
        for e, label in looks.items():
            others = np.logical_or.reduce([wet[o] for o in S2 if o != e] + [radar[k] for k in ("0527", "0602", "0608")])
            m = clean((mndwi[e] > v) & corridor & ~usual[th] & (others | ~near_cloud[e]))
            row("optical", e, label, m, th)
            if th == "mid":
                masks[f"s2_{e}"] = m
    for k, label in GFM.items():
        masks[f"gfm_{k}"] = clean(radar[k] & corridor & ~usual["mid"])
        row("radar", k, label, masks[f"gfm_{k}"])
    masks["s2_any"] = np.logical_or.reduce([masks[f"s2_{e}"] for e in ("0530", "0602", "0607", "0612")])
    masks["gfm_any"] = np.logical_or.reduce([masks[f"gfm_{k}"] for k in ("0527", "0602", "0608", "0615")])
    masks["usual"] = usual["mid"]
    row_any = {"s2_any": "optical", "gfm_any": "radar"}
    cloud["any"] = np.zeros_like(corridor)
    for k, sensor in row_any.items():
        row(sensor, "any", "any date", masks[k], "mid" if sensor == "optical" else "")
    fa = pd.DataFrame(rows)
    fa.to_csv(TAB / "flood_area_by_date.csv", index=False, encoding="utf-8")
    np.savez_compressed(G.INTERIM / "flood_masks.npz", transform=np.array(T[:6]), **masks)

    # whole open-water surface (river + flood), to compare with figures that include the river
    wet = [{"dates": S2[e], "area": n, "open_water_km2": round(((mndwi[e] > 0) & corridor & (gov == q)).sum() * G.HA / 100, 1)}
           for e in S2 for n, q in G.GOV.items()]
    pd.DataFrame(wet).to_csv(TAB / "open_water_by_date.csv", index=False, encoding="utf-8")

    # residents: each Kontur hexagon spreads its people evenly over its land (usual water left out)
    adm3 = pyogrio.read_dataframe(G.COD, layer="syr_admin3").to_crs(G.UTM)
    adm3 = adm3[adm3["adm1_name"].isin(["Ar-Raqqa", "Deir-ez-Zor"])].reset_index(drop=True)
    sub = rasterize(((geom, i + 1) for i, geom in enumerate(adm3.geometry)), corridor.shape, transform=T, dtype="uint8")
    x0, y1 = T.c, T.f
    bounds = (x0, y1 - corridor.shape[0] * G.RES, x0 + corridor.shape[1] * G.RES, y1)
    people = {}
    for rel in RELEASES:
        path = G.INTERIM / f"kontur_population_SY_{rel}.gpkg"
        if not path.exists():
            with gzip.open(G.RAW / "kontur_population_syr" / f"{path.name}.gz") as src, path.open("wb") as dst:
                shutil.copyfileobj(src, dst)
        src_crs = pyogrio.read_info(path)["crs"]
        bb = gpd.GeoSeries.from_wkt([f"POLYGON(({bounds[0]} {bounds[1]},{bounds[2]} {bounds[1]},{bounds[2]} {bounds[3]},{bounds[0]} {bounds[3]},{bounds[0]} {bounds[1]}))"], crs=G.UTM)
        kx = pyogrio.read_dataframe(path, bbox=tuple(bb.to_crs(src_crs).total_bounds)).to_crs(G.UTM)
        hexid = rasterize(((geom, i + 1) for i, geom in enumerate(kx.geometry)), corridor.shape, transform=T, dtype="int32")
        land = np.bincount(hexid[~usual["mid"]], minlength=len(kx) + 1).astype(float)
        per_cell = np.where(land[1:] > 0, kx["population"].to_numpy(float) / np.maximum(land[1:], 1), 0)
        dens = np.concatenate([[0], per_cell])[hexid]
        for k in row_any:
            people[(rel, k)] = np.bincount(sub[masks[k]], weights=dens[masks[k]], minlength=len(adm3) + 1)[1:]
        near = np.bincount(sub[corridor & ~usual["mid"]], weights=dens[corridor & ~usual["mid"]], minlength=len(adm3) + 1)[1:]
        people[(rel, "corridor")] = near
    cnt = lambda m: np.bincount(sub[m], minlength=len(adm3) + 1)[1:] * G.HA  # noqa: E731
    ex = pd.DataFrame({"adm3_pcode": adm3["adm3_pcode"], "adm3_name": adm3["adm3_name"], "adm2_name": adm3["adm2_name"],
                       "governorate": adm3["adm1_name"].map({"Ar-Raqqa": "raqqa", "Deir-ez-Zor": "dez"}),
                       "flooded_km2_optical_peak": (cnt(masks["s2_0530"]) / 100).round(2),
                       "flooded_km2_radar_peak": (cnt(masks["gfm_0602"]) / 100).round(2),
                       "flooded_km2_optical_any": (cnt(masks["s2_any"]) / 100).round(2),
                       "flooded_km2_radar_any": (cnt(masks["gfm_any"]) / 100).round(2),
                       "cropland_ha_optical_any": cnt(masks["s2_any"] & (wc == CROP)).round(0),
                       "cropland_ha_radar_any": cnt(masks["gfm_any"] & (wc == CROP)).round(0)})
    for (rel, k), v in people.items():
        ex[f"people_{k.split('_')[0]}_{rel[:4]}"] = v.round(0)
    pc = [x for x in ex.columns if x.startswith("people_s2") or x.startswith("people_gfm")]
    ex["people_low"], ex["people_high"] = ex[pc].min(axis=1), ex[pc].max(axis=1)
    ex = ex[(ex["flooded_km2_optical_any"] > 0.05) | (ex["flooded_km2_radar_any"] > 0.05)].sort_values("flooded_km2_optical_peak", ascending=False)
    ex.to_csv(TAB / "exposure_by_subdistrict.csv", index=False, encoding="utf-8")

    tot = []
    for name, d in (("total", ex), ("raqqa", ex[ex.governorate == "raqqa"]), ("dez", ex[ex.governorate == "dez"])):
        s = d[pc].sum()
        tot.append({"area": name, "people_low": s.min(), "people_high": s.max(), **s.to_dict()})
    pd.DataFrame(tot).to_csv(TAB / "exposure_summary.csv", index=False, encoding="utf-8")

    pd.set_option("display.width", 250, "display.max_columns", 40)
    print(fa[(fa.threshold != "low") & (fa.threshold != "high")].to_string(index=False))
    print(fa[(fa.look == "0530") & (fa.sensor == "optical")].to_string(index=False))
    print(ex.drop(columns=["adm2_name"]).to_string(index=False))
    print(pd.DataFrame(tot).to_string(index=False))
    wet_near = masks["s2_0530"] | masks["s2_0607"]
    print("2 June: cloud or shadow over land flooded on 30-31 May or 5-7 June, km2:",
          round((cloud["0602"] & wet_near & ~masks["s2_0602"]).sum() * G.HA / 100, 2))
    print("overlap at the peak, km2:", (masks["s2_0530"] & masks["gfm_0602"]).sum() * G.HA / 100)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
