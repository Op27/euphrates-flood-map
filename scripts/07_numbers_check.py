"""Every number used in the products, set against its source.

Input : outputs/tables/*.csv, data/processed/humanitarian_figures.csv,
        data/interim/reports/*.txt (text of the UNFPA and IFRC reports, when present)
Output: outputs/tables/numbers_check.csv  (figure, our_value, source_value, source_url, match, note)

match: yes = within 5%; approx = within 10%, or the same order with the difference explained; no = different, explained in note;
       n/a = our own measurement, or a figure quoted from the source only.
Quoted figures from the UNFPA and IFRC reports are looked up in the report text; the run stops if one is not there.

Usage:
    python scripts/07_numbers_check.py
"""
import pathlib
import sys

import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import report_lib as R  # noqa: E402

REPORTS = R.ROOT / "data" / "interim" / "reports"
# words that must be in the report text: (figure key, file, phrase)
PHRASES = [("affected_ocha", "unfpa_flash.txt", "27,084"), ("displaced_ocha", "unfpa_flash.txt", "9,625"),
           ("displaced_raqqa_ocha", "unfpa_flash.txt", "estimated 6,000 individuals"), ("displaced_dez_ocha", "unfpa_flash.txt", "over 3,600"),
           ("farm_ocha", "unfpa_flash.txt", "17,000 hectares"), ("water_ocha", "unfpa_flash.txt", "over 60 water stations"),
           ("rise_unfpa", "unfpa_flash.txt", "over four metres"), ("affected_ifrc", "ifrc_dref.txt", "20,000 person"),
           ("deaths_ifrc", "ifrc_dref.txt", "five fatalities"), ("water_ifrc", "ifrc_dref.txt", "74 water stations")]

if __name__ == "__main__":
    n = R.numbers()
    raw, q = n["raw"], n["raw"]["quoted"]
    ow = pd.read_csv(R.TAB / "open_water_by_date.csv").set_index(["dates", "area"])["open_water_km2"]
    fa = pd.read_csv(R.TAB / "flood_area_by_date.csv", dtype={"look": str})
    rows = []

    def add(fig, ours, src="", url="", match="n/a", note=""):
        rows.append({"figure": fig, "our_value": ours, "source_value": src, "source_url": url, "match": match, "note": note})

    def cite(key):
        x = q[key]
        return f"{(x['qualifier'] + ' ') if x['qualifier'] else ''}{x['value']:g} {x['unit']}", x["source_url"]

    def verdict(a, b):
        d = abs(a - b) / b * 100
        return "yes" if d <= 5 else "approx" if d <= 10 else "no"

    # river surface: the one measurement that can be set directly against another satellite assessment
    for when, key in (("13 May", "river_wfp_before"), ("30–31 May", "river_wfp_peak")):
        a, b = ow[(when, "dez")], q[key]["value"]
        add(f"River and flood water in Deir ez-Zor, {when}, km²", a, *cite(key), verdict(a, b),
            f"{(a - b) / b * 100:+.0f}% against WFP (Sentinel-2, {q[key]['as_of']}). WFP's method and area have not been seen; "
            "ours counts open water within 3 km of the river only")
    add("Growth of the water surface in Deir ez-Zor, 13 May to 30–31 May, times", n["open_dez_times"], f"{q['river_wfp_peak']['value'] / q['river_wfp_before']['value']:.1f}",
        q["river_wfp_peak"]["source_url"], "no", "136 / 56 km² against WFP's 188.7 / 60.87 km²; the gap at the peak is not explained")
    for a, name in (("dez", "Deir ez-Zor"), ("raqqa", "Raqqa")):
        lo, hi, land = raw["near"][a]
        add(f"Residents within 5 km of the river, {name}, % (estimate)", f"{lo:g}-{hi:g}", note=f"three Kontur releases; that strip is {land:g}% of the governorate's land. Below the Euphrates (Tabqa) Dam only")
    # flooded land
    for s in ("optical", "radar"):
        for p in raw["series"][s]:
            add(f"Flooded land, {p['label']} ({s}), km²", p["km2"], note="our measurement; usual water removed")
    for a, name in (("total", "both governorates"), ("dez", "Deir ez-Zor"), ("raqqa", "Raqqa")):
        lo, hi = raw["range"][a]["km2"]
        add(f"Land flooded on at least one date, {name}, km²", f"{lo}-{hi}", note=f"radar to optical; shown as {n['km2_' + a]}")
    add("Share of the flooded land in Deir ez-Zor, %", n["dez_share"], note="lower and higher of the two satellites; shown as 'about three quarters'")
    add("Peak with a stricter or looser water threshold, km²", f"{n['peak_low']}-{n['peak_high']}", note="MNDWI above 0.1 or above -0.1 instead of 0")
    # cropland
    lo, hi = raw["range"]["total"]["ha"]
    dlo, dhi = raw["range"]["dez"]["ha"]
    add("Cropland under water, both governorates, ha", f"{lo:.0f}-{hi:.0f}", *cite("farm_sana"), "no", "local officials via SANA: farmland affected; method not stated")
    for key, why in (("farm_moa", "initial assessment by the Ministry of Agriculture; method not stated"),
                     ("farm_wfp", "satellite assessment; WFP's cropland map not seen. Our cropland is the 2021 WorldCover class only, and only a third to a half of our flooded land falls in it"),
                     ("farm_ocha", "no method given; FEWS NET applies 'up to 17,000 ha' to both governorates")):
        add("Cropland under water, Deir ez-Zor, ha", f"{dlo:.0f}-{dhi:.0f}", *cite(key), "no", why)
    # people
    lo, hi = raw["range"]["total"]["people"]
    for key in ("affected_ocha", "affected_ifrc"):
        add("Residents on flooded land, both governorates (estimate)", f"{lo:.0f}-{hi:.0f}", *cite(key), "no",
            "different concept: people affected includes those cut off, displaced or without water; ours is residents on land under open water. Shown separately, never merged")
    for a, name in (("dez", "Deir ez-Zor"), ("raqqa", "Raqqa")):
        lo, hi = raw["range"][a]["people"]
        add(f"Residents on flooded land, {name} (estimate)", f"{lo:.0f}-{hi:.0f}", note=f"shown as {n['people_' + a]}")
    for x in raw["areas"]:
        add(f"{x['name']} sub-district: flooded km² / cropland ha / residents", " / ".join(f"{v[0]:g}-{v[1]:g}" for v in (x["km2"], x["ha"], x["people"])),
            note="radar and optical, three Kontur releases")
    # quoted only
    for key, x in q.items():
        if x["value"] != "" and key not in ("river_wfp_before", "river_wfp_peak", "farm_sana", "farm_moa", "farm_wfp", "farm_ocha", "affected_ocha", "affected_ifrc"):
            add(f"{x['figure']}, {x['geography']}, {x['as_of']} ({x['attributed_to']})", "", *cite(key), "n/a", x["note"])

    found = []
    for key, name, phrase in PHRASES:
        if (REPORTS / name).exists():
            text = " ".join((REPORTS / name).read_text(encoding="utf-8").split())
            assert phrase in text, f"{key}: '{phrase}' is not in {name}"
            found.append(key)
    # within each satellite and date the two governorates must add up to the total
    fa["threshold"] = fa["threshold"].fillna("")
    wide = fa.pivot(index=["sensor", "look", "threshold"], columns="area", values=["flooded_km2", "cropland_ha"])
    for col, tol in (("flooded_km2", 0.03), ("cropland_ha", 0.3)):
        gap = (wide[(col, "total")] - wide[(col, "raqqa")] - wide[(col, "dez")]).abs().max()
        assert gap < tol, f"{col}: the governorates do not add up ({gap})"
    sd = pd.read_csv(R.TAB / "exposure_by_subdistrict.csv")
    for s in ("optical", "radar"):
        gap = abs(sd[f"flooded_km2_{s}_any"].sum() - fa[(fa.sensor == s) & (fa.look == "any") & (fa.area == "total")]["flooded_km2"].iloc[0])
        assert gap < 0.3, f"sub-districts and total differ by {gap:.2f} km2 ({s})"
    out = pd.DataFrame(rows)
    out.to_csv(R.TAB / "numbers_check.csv", index=False, encoding="utf-8")
    print(out[out["source_value"] != ""][["figure", "our_value", "source_value", "match"]].to_string(index=False, max_colwidth=75))
    print(f"{len(out)} rows; {len(found)} of {len(PHRASES)} quoted figures found in the report text; totals add up")
