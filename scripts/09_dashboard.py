"""Interactive dashboard as one self-contained HTML file (no server, no external requests).

Input : content/common.json, content/dashboard.json, templates/dashboard.html.j2, tables and base.gpkg (see report_lib)
Output: outputs/dashboard/index.html, docs/index.html (the copy GitHub Pages would serve)

The page carries a Content-Security-Policy that blocks every network request, form and foreign script;
only the one inline script, identified by its SHA-256, may run.

Usage:
    python scripts/09_dashboard.py
"""
import base64
import hashlib
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import report_lib as R  # noqa: E402

OUT = R.ROOT / "outputs" / "dashboard" / "index.html"
PAGES = R.ROOT / "docs"
CSP = ("default-src 'none'; script-src 'sha256-{}'; style-src 'unsafe-inline'; img-src data:; "
       "base-uri 'none'; form-action 'none'")
W, H = 780, 590
ZOOMS = [("Whole river", None), ("Raqqa to Maadan", (38.93, 35.68, 39.75, 35.98)), ("Tabni to Deir ez-Zor", (39.62, 35.30, 40.22, 35.80)),
         ("Al Mayadin", (40.15, 34.88, 40.72, 35.33)), ("Abu Kamal", (40.55, 34.40, 41.10, 34.92))]

if __name__ == "__main__":
    n = R.numbers()
    raw = n["raw"]
    dates = [{**d, "label": d["label"] + ("*" if d["sensor"] == "radar" else "")} for d in raw["dates"]]
    m = R.Maps()
    zooms = [{"label": lab, "box": m.viewbox(W, H, b) if b else [0, 0, W, H]} for lab, b in ZOOMS]
    # one drawing serves every zoom level, so it is drawn four times finer than the whole-river view needs
    map_ = m.draw(W, H, product=[d["id"] for d in dates], hits=[a["code"] for a in raw["areas"]], more_towns=R.MORE_TOWNS, furniture=False, detail=0.05)
    q = n["q"]
    away, water = "people displaced (OCHA, 31 May)", "water stations out of service, Deir ez-Zor (OCHA, 31 May)"
    reported = {"total": [[q["displaced_ocha"], away], [f"over {q['water_ocha']}", water]], "raqqa": [[f"~{q['displaced_raqqa_ocha']}", away]],
                "dez": [[f"over {q['displaced_dez_ocha']}", away], [f"over {q['water_ocha']}", water]]}
    data = {"reported": reported, "dates": dates, "range": raw["range"], "areas": raw["areas"], "zooms": zooms, "m_per_unit": round(m.frame(W, H, R.RIVER)[2], 2)}
    html = R.render("dashboard.html.j2", "dashboard", n=n, dates=dates, zooms=zooms, map=map_, data=data,
                    chart=R.satellite_chart(raw["series"], 460, 190, 1.05), csp="CSP-PLACEHOLDER")
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert len(scripts) == 1, "the policy covers exactly one inline script"
    digest = base64.b64encode(hashlib.sha256(scripts[0].encode("utf-8")).digest()).decode()
    html = html.replace("CSP-PLACEHOLDER", CSP.format(digest))
    # links the reader can click are fine; anything the page would load by itself is not
    loads = re.findall(r'(?:src\s*=\s*["\']?|url\(["\']?|@import\s+["\']?|<link[^>]+href\s*=\s*["\']?)https?://[^"\')\s]+', html)
    assert not loads, f"the page loads external files: {loads}"
    for path in (OUT, PAGES / "index.html"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html, encoding="utf-8", newline="\n")
    (PAGES / ".nojekyll").touch()
    print(f"dashboard written, {len(html) / 1e6:.1f} MB")
