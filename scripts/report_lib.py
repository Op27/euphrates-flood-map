"""Shared engine for every designed output (A3 snapshot, dashboard, video).

  numbers()    every figure used in the products, formatted once from outputs/tables and data/processed
  Maps         draws the maps as inline SVG (vector) from data/processed/base.gpkg
  render()     fills a Jinja2 template from templates/ with content/<name>.json + numbers + maps
  to_pdf()     prints the HTML to PDF with the locally installed Edge or Chrome (headless, no network)
  to_png()     renders PDF pages to PNG

Text lives in content/*.json and may use {{ n.<key> }}, so no figure is typed by hand.
Colours, type sizes and spacing live in templates/tokens.css only.
"""
from __future__ import annotations

import json
import math
import pathlib
import pickle
import subprocess
import tempfile

import geopandas as gpd
import jinja2
import pandas as pd
import pyogrio
from markupsafe import Markup
from pypdf import PdfReader, PdfWriter
from shapely import make_valid
from shapely.geometry import MultiPolygon, Polygon, box

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASE = ROOT / "data" / "processed" / "base.gpkg"
TAB = ROOT / "outputs" / "tables"
PROC = ROOT / "data" / "processed"
TEMPLATES = ROOT / "templates"
CONTENT = ROOT / "content"
UTM, WGS = "EPSG:32637", "EPSG:4326"
RIVER = (38.40, 34.36, 41.12, 36.10)      # Tabqa to the Iraqi border
REACH = (39.17, 35.60, 39.88, 35.90)      # Sabka to Tabni, where the flood was widest
BROWSERS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            "/usr/bin/google-chrome", "/usr/bin/chromium"]
GOVS = {"raqqa": "Raqqa", "dez": "Deir ez-Zor"}
NAMES = {"Ar-Raqqa": "Raqqa", "Deir-ez-Zor": "Deir ez-Zor", "Al-Thawrah": "Al-Thawrah (Tabqa)"}   # COD-AB spelling -> spelling used here
# image dates shown in the products: (product id, table look, label, sensor)
DATES = [("s2_0523", "0523", "23 May", "optical"), ("gfm_0527", "0527", "25–27 May", "radar"),
         ("s2_0530", "0530", "30–31 May", "optical"), ("s2_0602", "0602", "2 June", "optical"),
         ("s2_0607", "0607", "5–7 June", "optical"), ("s2_0612", "0612", "12 June", "optical")]
MAXIMUM = "s2_any"                        # flooded on at least one optical date
# label offsets in px from the dot: (dx, dy, anchor)
TOWNS = {"Raqqa": (0, -9, "middle"), "Tabqa": (-4, 18, "middle"), "Deir ez-Zor": (-9, 6, "end"),
         "Al Mayadin": (-9, 6, "end"), "Abu Kamal": (-9, 6, "end")}
MORE_TOWNS = {"Sabka": (0, 17, "middle"), "Maadan": (0, 17, "middle"), "Tabni": (-9, 6, "end"), "Hajin": (9, 2, "start"), "Ashara": (-9, 6, "end")}
REACH_TOWNS = {"Sabka": (0, 17, "middle"), "Maadan": (0, 17, "middle"), "Tabni": (-9, 1, "end")}   # Tabni lies close to the lower edge of this map


# ---------------------------------------------------------------- numbers
def r(v: float, step: float = 1) -> str:
    """Round half up (616.5 -> 617), the way the dashboard's JavaScript rounds; Python's round() would give 616."""
    return f"{math.floor(float(v) / step + 0.5) * step:,.0f}"


def k(v: float) -> str:
    """Nearest thousand: 67800 -> 68,000."""
    return r(v, 1000)


def h(v: float) -> str:
    """Nearest hundred: 25676 -> 25,700."""
    return r(v, 100)


def _span(low, high, fmt) -> str:
    a, b = fmt(low), fmt(high)
    return a if a == b else f"{a}–{b}"


def numbers() -> dict:
    fa = pd.read_csv(TAB / "flood_area_by_date.csv", dtype={"look": str})
    sens = fa[(fa["look"] == "0530") & (fa["area"] == "total") & (fa["sensor"] == "optical")].set_index("threshold")["flooded_km2"]
    fa = fa[~fa["threshold"].isin(["low", "high"])].set_index(["sensor", "look", "area"])
    ex = pd.read_csv(TAB / "exposure_summary.csv").set_index("area")
    sd = pd.read_csv(TAB / "exposure_by_subdistrict.csv")
    hf = pd.read_csv(PROC / "humanitarian_figures.csv").set_index("key")
    ow = pd.read_csv(TAB / "open_water_by_date.csv").set_index(["dates", "area"])["open_water_km2"]
    q = lambda key: float(hf.loc[key, "value"])  # noqa: E731
    rc = pd.read_csv(TAB / "river_corridor.csv").set_index(["area", "within_km"]).loc[(slice(None), 5), :].droplevel(1)
    areas = ("total", *GOVS)
    rng = {a: {"km2": sorted(float(fa.loc[(s, "any", a), "flooded_km2"]) for s in ("optical", "radar")),
               "ha": sorted(float(fa.loc[(s, "any", a), "cropland_ha"]) for s in ("optical", "radar")),
               "people": [float(ex.loc[a, "people_low"]), float(ex.loc[a, "people_high"])]} for a in areas}
    share = sorted(100 * fa.loc[(s, "any", "dez"), "flooded_km2"] / fa.loc[(s, "any", "total"), "flooded_km2"] for s in ("optical", "radar"))
    date = lambda sensor, look, col, a="total": float(fa.loc[(sensor, look, a), col])  # noqa: E731
    series = {s: [{"label": x["dates"], "look": look, "km2": float(x["flooded_km2"])} for (sen, look, a), x in fa.iterrows()
                  if sen == s and a == "total" and look != "any"] for s in ("optical", "radar")}
    n = {
        "peak_optical": r(date("optical", "0530", "flooded_km2")), "peak_radar": r(date("radar", "0602", "flooded_km2")),
        "peak_low": r(sens["low"]), "peak_high": r(sens["high"]),
        "km2_0523": f"{date('optical', '0523', 'flooded_km2'):.1f}", "km2_0612": r(date("optical", "0612", "flooded_km2")),
        "km2_radar_0615": r(date("radar", "0615", "flooded_km2")),
        "raqqa_0527": r(date("radar", "0527", "flooded_km2", "raqqa")), "dez_0527": r(date("radar", "0527", "flooded_km2", "dez")),
        "raqqa_0527_share": r(100 * date("radar", "0527", "flooded_km2", "raqqa") / date("radar", "0602", "flooded_km2", "raqqa")),
        "dez_0527_share": r(100 * date("radar", "0527", "flooded_km2", "dez") / date("radar", "0602", "flooded_km2", "dez")),
        "cloud_0602": r(fa.loc[("optical", "0602", "total"), "cloud_or_shadow_km2"]),
        "dez_share": _span(*share, r), "subdistricts": str(len(sd)),
        "wfp_peak": r(q("river_wfp_peak")), "wfp_before": r(q("river_wfp_before")),
        "open_dez_peak": r(ow[("30–31 May", "dez")]), "open_dez_before": r(ow[("13 May", "dez")]),
        "open_dez_times": f"{ow[('30–31 May', 'dez')] / ow[('13 May', 'dez')]:.1f}",
        "near_dez": _span(rc.loc["dez", "residents_share_low"], rc.loc["dez", "residents_share_high"], r), "near_dez_land": r(rc.loc["dez", "land_share"]),
        "near_raqqa": _span(rc.loc["raqqa", "residents_share_low"], rc.loc["raqqa", "residents_share_high"], r), "near_raqqa_land": r(rc.loc["raqqa", "land_share"]),
        "affected_ocha": k(q("affected_ocha")),
        "farm_low": r(q("farm_sana")), "farm_high": r(q("farm_ocha")),
        "q": {key: r(v) if v >= 10 or v == int(v) else f"{v:.1f}" for key, v in hf["value"].dropna().items()},   # quoted figures
        "raw": {
            "dates": [{"id": p, "label": lab, "sensor": s, **{a: date(s, look, "flooded_km2", a) for a in areas},
                       "ha": {a: date(s, look, "cropland_ha", a) for a in areas}} for p, look, lab, s in DATES],
            "range": rng, "series": series, "near": {a: [float(rc.loc[a, c]) for c in ("residents_share_low", "residents_share_high", "land_share")] for a in GOVS},
            "areas": [{"code": x.adm3_pcode, "name": NAMES.get(x.adm3_name, x.adm3_name), "gov": x.governorate,
                       "km2": sorted([x.flooded_km2_optical_any, x.flooded_km2_radar_any]),
                       "ha": sorted([x.cropland_ha_optical_any, x.cropland_ha_radar_any]),
                       "people": [x.people_low, x.people_high]} for x in sd.itertuples()],
            "quoted": hf.astype(object).where(hf.notna(), "").to_dict("index"),
        },
    }
    for a in areas:
        n[f"km2_{a}"], n[f"ha_{a}"], n[f"people_{a}"] = _span(*rng[a]["km2"], r), _span(*rng[a]["ha"], h), _span(*rng[a]["people"], k)
    return n


# ---------------------------------------------------------------- maps
class Maps:
    """Inline-SVG maps. CSS classes (tokens.css) give every fill and line its colour."""

    CACHE = ROOT / "data" / "interim" / "maps_cache_v1.pkl"  # rebuilt when base.gpkg changes; raise the version if _load changes

    def __init__(self):
        if self.CACHE.exists() and self.CACHE.stat().st_mtime > BASE.stat().st_mtime:
            self.__dict__.update(pickle.loads(self.CACHE.read_bytes()))
            return
        L = lambda n: pyogrio.read_dataframe(BASE, layer=n).to_crs(UTM)  # noqa: E731
        area = box(*gpd.GeoSeries([box(37.6, 33.7, 42.0, 36.9)], crs=WGS).to_crs(UTM).total_bounds)
        self.flood = L("flood").set_index(["product", "governorate"]).geometry.map(make_valid).to_dict()
        self.adm3 = L("adm3").set_index("adm3_pcode")
        self.adm3["geometry"] = self.adm3.geometry.map(lambda g: make_valid(g.simplify(100)))
        self.adm1 = L("adm1").set_index("adm1_name")
        self.adm1["geometry"] = self.adm1.geometry.map(lambda g: make_valid(g.simplify(60)).intersection(area))
        whole = L("adm0").geometry.iloc[0]
        self.adm0 = make_valid(whole.simplify(1000))
        self.water = make_valid(L("usual_water").geometry.iloc[0])
        self.dam = L("dam").geometry.iloc[0]
        self.towns = L("towns").set_index("name").geometry
        self.CACHE.write_bytes(pickle.dumps(self.__dict__))

    @staticmethod
    def _polys(geom):
        for p in ([geom] if isinstance(geom, Polygon) else getattr(geom, "geoms", [])):
            if isinstance(p, MultiPolygon):
                yield from p.geoms
            elif isinstance(p, Polygon):
                yield p

    @classmethod
    def _path(cls, geom, view, tol: float, min_m2: float, tf, q: float) -> str:
        """Relative integer path in steps of q px (the caller scales the group by q)."""
        geom = make_valid(geom.simplify(tol)) if tol else geom
        if not view.contains(box(*geom.bounds)):
            geom = geom.intersection(view)
        out = []
        for poly in cls._polys(geom):
            if poly.area < min_m2:
                continue
            for ring in [poly.exterior, *[i for i in poly.interiors if Polygon(i).area >= min_m2]]:
                pts = [(round(a / q), round(b / q)) for a, b in (tf(x, y) for x, y in ring.coords[:-1])]
                keep = [pts[0]] + [b for a, b in zip(pts, pts[1:]) if a != b]
                if len(keep) > 2:
                    out.append(f"M{keep[0][0]} {keep[0][1]}l" + " ".join(f"{b[0] - a[0]} {b[1] - a[1]}" for a, b in zip(keep, keep[1:])) + "z")
        return "".join(out)

    @staticmethod
    def _lines(geom, view, tol: float, tf) -> str:
        """Outline of a polygon, clipped to the view without drawing the view's own edge."""
        g = geom.simplify(tol).boundary.intersection(view)
        parts = [g] if g.geom_type == "LineString" else list(getattr(g, "geoms", []))
        return "".join("M" + "L".join("{:.1f},{:.1f}".format(*tf(x, y)) for x, y in p.coords) for p in parts if p.geom_type == "LineString")

    @staticmethod
    def frame(w, h_, bbox):
        x0, y0, x1, y1 = gpd.GeoSeries([box(*bbox)], crs=WGS).to_crs(UTM).total_bounds
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        s = max((x1 - x0) / w, (y1 - y0) / h_)  # metres per px; the box is widened to fill w x h_
        return cx - s * w / 2, cy + s * h_ / 2, s

    def draw(self, w: int, h_: int, bbox=RIVER, product=MAXIMUM, towns=TOWNS, more_towns=None, gov_labels=True, furniture=True,
             adm3=False, dam=True, inset=False, unit=1.0, hits=None, km=20, detail=0.12, boxes=None, scale_x=0, centre=None) -> Markup:
        """w x h_ px viewBox; `unit` scales text and symbols; `product=None` draws no flood; a list of products draws switchable groups;
        `detail` = simplification in px; `hits` = sub-district codes that react to the pointer; `more_towns` show only when zoomed in; `centre` = (x, y, metres per px) replaces `bbox`."""
        x0, y1, s = (centre[0] - centre[2] * w / 2, centre[1] + centre[2] * h_ / 2, centre[2]) if centre else self.frame(w, h_, bbox)
        tf = lambda x, y: ((x - x0) / s, (y1 - y) / s)  # noqa: E731
        view = box(x0, y1 - s * h_, x0 + s * w, y1)
        q = min(0.1, max(0.01, detail / 2))
        tiny = (s * detail * 3) ** 2
        G = lambda body: f'<g transform="scale({q:g})">{body}</g>'  # noqa: E731
        P = lambda g, cls, t=detail, attrs="": f'<path class="{cls}" fill-rule="evenodd" {attrs} d="{self._path(g, view, s * t, tiny, tf, q)}"/>'  # noqa: E731
        T = lambda txt, cls, anchor="start", size=11, dx=0.0, dy=0.0: (  # noqa: E731
            f'<text x="{dx:.1f}" y="{dy:.1f}" class="{cls}" text-anchor="{anchor}" font-size="{size * unit:.1f}">{txt}</text>')
        at = lambda x, y, body, cls="": f'<g transform="translate({x:.1f} {y:.1f})"{f" class={chr(34)}{cls}{chr(34)}" if cls else ""}><g class="fix">{body}</g></g>'  # noqa: E731
        o = [f'<svg class="map" viewBox="0 0 {w} {h_}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Map of the Euphrates in Raqqa and Deir ez-Zor governorates">',
             f'<rect class="m-out" width="{w}" height="{h_}"/>']
        for name, g in self.adm1.geometry.items():
            if g.intersects(view):
                o.append(G(P(g, "m-land" + (" in" if name in ("Ar-Raqqa", "Deir-ez-Zor") else ""), 0.4)))
        if adm3:
            for g in self.adm3.geometry:
                if g.intersects(view):
                    o.append(f'<path class="m-adm3" d="{self._lines(g, view, s * 0.4, tf)}"/>')
        o.append(G(P(self.water, "m-water")))
        for pid in (product if isinstance(product, (list, tuple)) else [product] if product else []):
            body = G("".join(P(self.flood[(pid, b)], f"m-flood {b}") for b in GOVS))
            o.append(f'<g class="layer" data-product="{pid}">{body}</g>' if isinstance(product, (list, tuple)) else body)
        for g in self.adm1.geometry:
            if g.intersects(view):
                o.append(f'<path class="m-adm1" d="{self._lines(g, view, s * 0.4, tf)}"/>')
        for code in hits or []:  # invisible hover targets
            o.append(G(P(self.adm3.loc[code, "geometry"], "m-hit", 0.4, f'data-code="{code}"')))
        for b in boxes or []:
            (ax, ay), (bx, by) = [tf(*self._pt(*p)) for p in ((b[0], b[3]), (b[2], b[1]))]
            o.append(f'<rect class="m-frame" x="{ax:.1f}" y="{ay:.1f}" width="{bx - ax:.1f}" height="{by - ay:.1f}"/>')
        for group, cls in ((towns, ""), (more_towns, "near")):
            for name, (dx, dy, anc) in (group or {}).items():
                x, y = tf(self.towns[name].x, self.towns[name].y)
                if 0 < x < w and 0 < y < h_:
                    o.append(at(x, y, f'<circle class="m-town" r="{2.8 * unit:.1f}"/>' + T(name, "t-town", anc, 11, dx * unit, dy * unit), (cls + " town-" + name.replace(" ", "-")).strip()))
        if dam:
            x, y = tf(self.dam.x, self.dam.y)
            a = 5 * unit
            o.append(at(x, y, f'<rect class="m-dam" x="{-a / 2:.1f}" y="{-a:.1f}" width="{a:.1f}" height="{2 * a:.1f}"/>'
                        + T("Euphrates (Tabqa) Dam", "t-dam", "start", 11, -50 * unit, -12 * unit)))
        if gov_labels:
            for b, lon, lat in [("raqqa", 39.42, 36.0), ("dez", 40.42, 35.52)]:
                x, y = tf(*self._pt(lon, lat))
                o.append(at(x, y, T(GOVS[b].upper(), f"t-gov {b}", "middle", 13)))
            for txt, lon, lat in [("IRAQ", 41.06, 34.66)]:
                x, y = tf(*self._pt(lon, lat))
                if 0 < x < w and 0 < y < h_:
                    o.append(at(x, y, T(txt, "t-adm", "middle", 10)))
        if furniture:
            L_ = km * 1000 / s
            bx, by = scale_x + 12 * unit, h_ - 12 * unit
            o.append(f'<path class="m-scale" d="M{bx:.1f},{by - 4 * unit:.1f}V{by:.1f}H{bx + L_:.1f}V{by - 4 * unit:.1f}"/>')
            o.append(at(bx + L_ / 2, by - 5 * unit, T(f"{km} km", "t-note", "middle", 9.5)))
            nx, ny = w - 16 * unit, 12 * unit
            o.append(f'<path class="m-dam" d="M{nx:.1f},{ny:.1f}l{4.5 * unit:.1f},{13 * unit:.1f}l{-4.5 * unit:.1f},{-3 * unit:.1f}l{-4.5 * unit:.1f},{3 * unit:.1f}Z"/>')
            o.append(at(nx, ny + 24 * unit, T("N", "t-note", "middle", 9.5)))
        if inset:
            iw, ih = 112 * unit, 96 * unit
            px, py = w - iw - 10 * unit, 44 * unit
            a, b_, c, d = self.adm0.bounds
            si = max((c - a) / (iw - 12 * unit), (d - b_) / (ih - 12 * unit))
            ox, oy = px + (iw - (c - a) / si) / 2, py + (ih - (d - b_) / si) / 2
            ti = lambda x, y: (ox + (x - a) / si, oy + (d - y) / si)  # noqa: E731
            o.append(f'<rect class="m-inset" x="{px:.1f}" y="{py:.1f}" width="{iw:.1f}" height="{ih:.1f}"/>')
            o.append(f'<g transform="scale(.1)"><path class="m-ukr" d="{self._path(self.adm0, box(*self.adm0.bounds).buffer(10), si * 0.5, (si * 2) ** 2, ti, 0.1)}"/></g>')
            (rx0, ry0), (rx1, ry1) = ti(view.bounds[0], view.bounds[3]), ti(view.bounds[2], view.bounds[1])
            o.append(f'<rect class="m-frame" x="{rx0:.1f}" y="{ry0:.1f}" width="{min(rx1, px + iw) - rx0:.1f}" height="{ry1 - ry0:.1f}"/>')
            o.append(at(px + iw / 2 - 14 * unit, py + ih - 22 * unit, T("SYRIA", "t-adm", "middle", 9)))
        o.append("</svg>")
        return Markup("".join(o))

    @staticmethod
    def _pt(lon, lat):
        p = gpd.GeoSeries.from_xy([lon], [lat], crs=WGS).to_crs(UTM).iloc[0]
        return p.x, p.y

    def viewbox(self, w, h_, target, bbox=RIVER) -> list[float]:
        """The part of a w x h_ map of `bbox` that shows `target`, in the same shape, as an SVG viewBox."""
        x0, y1, s = self.frame(w, h_, bbox)
        (ax, ay), (bx, by) = [((X - x0) / s, (y1 - Y) / s) for X, Y in (self._pt(target[0], target[3]), self._pt(target[2], target[1]))]
        f = max((bx - ax) / w, (by - ay) / h_)
        left, top = (ax + bx) / 2 - f * w / 2, (ay + by) / 2 - f * h_ / 2
        return [round(v, 1) for v in (min(max(left, 0), w - f * w), min(max(top, 0), h_ - f * h_), f * w, f * h_)]   # never past the edge


def satellite_chart(series, w=560, h_=250, unit=1.0) -> Markup:
    """Flooded land seen by the two satellites; each look is placed at the middle of its dates."""
    mid = {"optical": {"0513": 13, "0523": 23, "0530": 30.5, "0602": 33, "0607": 37, "0612": 43},
           "radar": {"0515": 14, "0521": 20, "0527": 26, "0602": 32, "0608": 38, "0615": 44.5, "0620": 50.5}}   # days from 0 May
    ml, mr, mt, mb = 30 * unit, 10 * unit, 12 * unit, 24 * unit
    top = 100
    X = lambda d: ml + (d - 12) / (52 - 12) * (w - ml - mr)  # noqa: E731
    Y = lambda v: mt + (top - v) / top * (h_ - mt - mb)  # noqa: E731
    o = [f'<svg class="chart" viewBox="0 0 {w} {h_}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Flooded land by date, two satellites">']
    for g in range(0, top + 1, 25):
        o.append(f'<path class="{"axis" if g == 0 else "grid"}" d="M{ml:.0f},{Y(g):.1f}H{w - mr:.0f}"/><text class="t-axis" x="{ml - 6 * unit:.0f}" y="{Y(g) + 4 * unit:.1f}" text-anchor="end" font-size="{11 * unit}">{g}</text>')
    for d, lab in [(15, "15 May"), (25, "25 May"), (32, "1 June"), (41, "10 June"), (51, "20 June")]:
        o.append(f'<path class="axis" d="M{X(d):.1f},{Y(0):.1f}v{4 * unit}"/><text class="t-axis" x="{X(d):.1f}" y="{Y(0) + 17 * unit:.1f}" font-size="{11 * unit}" text-anchor="middle">{lab}</text>')
    for s in ("radar", "optical"):
        pts = [(X(mid[s][p["look"]]), Y(p["km2"])) for p in series[s]]
        o.append(f'<path class="line {s}" d="M' + "L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + f'" stroke-width="{2.2 * unit}"/>')
        o += [f'<circle class="dot {s}" cx="{x:.1f}" cy="{y:.1f}" r="{3.8 * unit}"><title>{p["label"]}: {p["km2"]:.0f} km²</title></circle>' for (x, y), p in zip(pts, series[s])]
    a, b = max(series["optical"], key=lambda p: p["km2"]), max(series["radar"], key=lambda p: p["km2"])
    xa = X(mid["optical"][a["look"]])
    o.append(f'<text class="t-val optical" x="{xa + 9 * unit:.1f}" y="{Y(a["km2"]) + 3 * unit:.1f}" font-size="{12.5 * unit}">Optical {r(a["km2"])} km²</text>')
    o.append(f'<text class="t-val radar" x="{X(27.6):.1f}" y="{Y(b["km2"]) + 4 * unit:.1f}" text-anchor="end" font-size="{12.5 * unit}">Radar {r(b["km2"])} km²</text></svg>')
    return Markup("".join(o))


# ---------------------------------------------------------------- templates
def render(template: str, content: str, **ctx) -> str:
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(TEMPLATES), autoescape=True, trim_blocks=True,
                             lstrip_blocks=True, undefined=jinja2.StrictUndefined)
    n = ctx.setdefault("n", numbers())

    def fill(o):
        if isinstance(o, str):
            return env.from_string(o).render(n=n)
        if isinstance(o, list):
            return [fill(x) for x in o]
        return {a: fill(b) for a, b in o.items()} if isinstance(o, dict) else o

    c = {**json.loads((CONTENT / "common.json").read_text(encoding="utf-8")),
         **json.loads((CONTENT / f"{content}.json").read_text(encoding="utf-8"))}
    env.filters.update(r0=r, r100=h, r1000=k)
    env.globals["css"] = lambda name: Markup((TEMPLATES / name).read_text(encoding="utf-8"))
    env.globals["span"] = lambda pair, f: _span(pair[0], pair[1], {"r0": r, "r100": h, "r1000": k}[f])
    return env.get_template(template).render(c=fill(c), **ctx)


def to_pdf(html: str, pdf: pathlib.Path) -> None:
    exe = next((b for b in BROWSERS if pathlib.Path(b).exists()), None)
    if exe is None:
        raise SystemExit("Edge or Chrome is needed to print the PDF (open the HTML and print to PDF by hand instead).")
    pdf.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        src, out = pathlib.Path(tmp) / "page.html", pathlib.Path(tmp) / "page.pdf"
        src.write_text(html, encoding="utf-8")
        subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-first-run", "--no-pdf-header-footer",
                        f"--user-data-dir={tmp}/profile", f"--print-to-pdf={out}", src.as_uri()],
                       check=True, capture_output=True, timeout=180)
        # keep the title only: the browser also writes its version and the operating system into the file
        reader, writer = PdfReader(out), PdfWriter()
        writer.append(reader)
        writer.metadata = {"/Title": (reader.metadata or {}).get("/Title", "")}
        writer.write(pdf)


def to_png(pdf: pathlib.Path, pattern: str, dpi: int) -> int:
    """Render pages to `pattern` ('{i}' = page number); returns the page count."""
    import pypdfium2

    doc = pypdfium2.PdfDocument(pdf)
    for i in range(len(doc)):
        doc[i].render(scale=dpi / 72).to_pil().save(pattern.format(i=i + 1), dpi=(dpi, dpi))
    count = len(doc)
    doc.close()
    return count
