"""Narrated video of the flood (1080 x 1350, MP4) for LinkedIn, with a female and a male voice.

Input : content/common.json, content/video.json (words on screen and spoken), templates/video.html.j2,
        outputs/dashboard/index.html, data/interim/residents_dez.csv, tables and base.gpkg (see report_lib)
Output: outputs/linkedin/euphrates_flood_voice_female.mp4, ..._male.mp4, subtitles (.srt) for each, video_cover.png

The length of each scene follows the narration. The speech model runs on this computer (see video_lib).

Usage:
    python scripts/10_video.py [--draft]        --draft writes data/interim/video_sheet.png only, without speech
"""
import json
import math
import pathlib
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
from markupsafe import Markup
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import report_lib as R  # noqa: E402
import video_lib as V  # noqa: E402

OUT = R.ROOT / "outputs" / "linkedin"
VOICES = {"female": "af_heart", "male": "am_michael"}
CLOSE = (39.77, 35.44, 40.07, 35.62)            # Tabni and downstream, the widest flooding in Deir ez-Zor
PART = (39.845, 35.50, 39.945, 35.60)           # half of that, for the two maps side by side
DEZ = (39.35, 34.33, 41.35, 36.12)
ZOOM_STEPS = 2 if "--draft" in sys.argv else 45  # frames of camera movement
WHOLE = (38.22, 34.25, 41.32, 36.25)            # the river with room for the labels
MAP_H = {"cover": 860, "zoom": 1060, "dates": 800, "water": 690, "people": 850}
PAGES = {"cover": 1, "zoom": ZOOM_STEPS + 1, "dates": 6, "water": 2, "near": 1, "impact": 3, "end": 1}
# figures spoken in content/video.json; the run stops when the data no longer supports the words
SPOKEN = {"about twenty-seven thousand people": lambda n: n["affected_ocha"] == "27,000", "about two point four times": lambda n: n["open_dez_times"] == "2.4",
          "More than nine in ten residents": lambda n: n["raw"]["near"]["dez"][0] > 90, "within five kilometres": lambda n: True,
          "more than nine thousand six hundred people displaced": lambda n: 9600 < n["raw"]["quoted"]["displaced_ocha"]["value"] < 9700,
          "over sixty water stations": lambda n: n["q"]["water_ocha"] == "60",
          "mostly gone by the twelfth of June": lambda n: n["raw"]["dates"][-1]["total"] < .1 * max(d["total"] for d in n["raw"]["dates"])}
LEAST = {"cover": 5, "zoom": 6, "dates": 9, "water": 6, "near": 6, "impact": 7, "end": 5}


def camera(m, w, h, a, b, u):
    """Bounding box between a and b: the scale changes evenly (in ratio), the centre follows it."""
    (ax, ay, as_), (bx, by, bs) = [(f[0] + f[2] * w / 2, f[1] - f[2] * h / 2, f[2]) for f in (m.frame(w, h, a), m.frame(w, h, b))]
    s = as_ * (bs / as_) ** u
    k = (as_ - s) / (as_ - bs)
    x, y = ax + (bx - ax) * k, ay + (by - ay) * k
    return x, y, s


def people_map(m, w, h):
    """Kontur cells of Deir ez-Zor as dots over the river."""
    svg = str(m.draw(w, h, bbox=DEZ, product=None, towns={k: R.TOWNS[k] for k in ("Deir ez-Zor", "Al Mayadin", "Abu Kamal")}, gov_labels=False, dam=False, unit=2.0))
    x0, y1, s = m.frame(w, h, DEZ)
    d = pd.read_csv(R.ROOT / "data" / "interim" / "residents_dez.csv")
    size = max(400 / s, 2.9)
    dots = "".join(f'<path class="{cls}" d="' + "".join(f"M{(x - x0) / s - size / 2:.1f} {(y1 - y) / s - size / 2:.1f}h{size:.1f}v{size:.1f}h-{size:.1f}z" for x, y in g[["x", "y"]].to_numpy()) + '"/>'
                   for cls, g in (("m-far", d[~d.near]), ("m-near", d[d.near])))
    at = svg.index('<g transform="translate(')            # below the town names
    return Markup(svg[:at] + dots + svg[at:])


def draw(tmp) -> list[np.ndarray]:
    n, m = R.numbers(), R.Maps()
    dates = [{**d, "label": d["label"] + ("*" if d["sensor"] == "radar" else "")} for d in n["raw"]["dates"]]
    towns = {"Raqqa": (0, -9, "middle"), "Deir ez-Zor": (9, -6, "start"), "Al Mayadin": (9, -4, "start"), "Abu Kamal": (-9, 6, "end")}
    near = {"Tabni": (-9, 6, "end")}
    nice = lambda s: next(k for k in (50, 20, 10, 5, 2) if k * 1000 / s <= 240)  # noqa: E731
    zoom = []
    for i in range(ZOOM_STEPS + 1):
        u = i / ZOOM_STEPS
        x, y, s = camera(m, 1080, MAP_H["zoom"], WHOLE, CLOSE, u * u * (3 - 2 * u))
        zoom.append(m.draw(1080, MAP_H["zoom"], centre=(x, y, s), product="s2_0530", unit=2.0, towns={**towns, **(near if s < 60 else {})}, gov_labels=s > 150, dam=False, km=nice(s)))
    maps = {"cover": m.draw(1080, MAP_H["cover"], bbox=WHOLE, product="s2_0530", dam=False, unit=2.0, furniture=False, towns=towns), "zoom": zoom,
            "dates": [m.draw(1080, MAP_H["dates"], bbox=CLOSE, product=d["id"], unit=2.0, towns=near, gov_labels=False, dam=False, km=5, scale_x=336) for d in dates],
            "locator": m.draw(330, 252, product=None, unit=1.0, towns=None, gov_labels=False, dam=False, furniture=False, boxes=[CLOSE]),
            "before": m.draw(478, MAP_H["water"], bbox=PART, product=None, towns=None, gov_labels=False, dam=False, furniture=False),
            "after": m.draw(478, MAP_H["water"], bbox=PART, product="s2_0530", towns=None, gov_labels=False, dam=False, furniture=False),
            "people": people_map(m, 1080, MAP_H["people"])}
    pdf = pathlib.Path(tmp) / "frames.pdf"
    R.to_pdf(R.render("video.html.j2", "video", n=n, dates=dates, maps=maps, top=max(d["total"] for d in dates), shot=V.screenshot(R.ROOT / "outputs" / "dashboard" / "index.html", R.BROWSERS, (1000, 960))), pdf)
    pages = R.to_png(pdf, f"{tmp}/f{{i}}.png", 96)
    assert pages == sum(PAGES.values()), f"{pages} pages instead of {sum(PAGES.values())}: a scene runs over its page"
    return [np.asarray(Image.open(f"{tmp}/f{i + 1}.png").convert("RGB").resize((V.W, V.H))) for i in range(pages)]


def timeline(sec: dict[str, float]) -> list[tuple[int, float, float]]:
    """Which page is shown for how long: (page, seconds, change from the page before)."""
    first = dict(zip(PAGES, np.cumsum([0, *PAGES.values()])))
    move = ZOOM_STEPS / V.FPS
    hold = sec["zoom"] - move
    t = [(first["cover"], sec["cover"], 0), (first["zoom"], hold * .52, V.SCENE)]
    t += [(first["zoom"] + i, 1 / V.FPS, 0) for i in range(1, ZOOM_STEPS)] + [(first["zoom"] + ZOOM_STEPS, hold * .48 + 1 / V.FPS, 0)]
    share = [.13, .14, .24, .14, .14, .21]
    t += [(first["dates"] + i, sec["dates"] * x, V.STEP if i else V.SCENE) for i, x in enumerate(share)]
    t += [(first["water"], sec["water"] * .35, V.SCENE), (first["water"] + 1, sec["water"] * .65, V.STEP), (first["near"], sec["near"], V.SCENE)]
    t += [(first["impact"] + i, sec["impact"] * x, V.STEP if i else V.SCENE) for i, x in enumerate((.45, .33, .22))]
    return [*t, (first["end"], sec["end"], V.SCENE)]


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    words = json.loads((R.CONTENT / "video.json").read_text(encoding="utf-8"))
    assert list(words["scenes"]) == list(PAGES), "content/video.json and PAGES list different scenes"
    said, n = " ".join(x["say"] for x in words["scenes"].values()), R.numbers()
    for phrase, holds in SPOKEN.items():
        assert phrase in said and holds(n), f"spoken figure to check: '{phrase}'"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        pages = draw(tmp)
    keep = [i for i in range(len(pages)) if not 1 < i < ZOOM_STEPS + 1]
    keep.insert(2, 1 + ZOOM_STEPS // 2)
    cols = math.ceil(len(keep) / 2)
    sheet = Image.new("RGB", (cols * 440, 2 * 550), "#888")
    for j, i in enumerate(keep):
        sheet.paste(Image.fromarray(pages[i]).resize((432, 540), Image.LANCZOS), (j % cols * 440 + 4, j // cols * 550 + 5))
    sheet.save(R.ROOT / "data" / "interim" / "video_sheet.png")
    if "--draft" in sys.argv:
        raise SystemExit
    texts = [x["say"] for x in words["scenes"].values()]

    def make(kind):
        speech = V.speak(texts, VOICES[kind], words["say"])
        seconds = V.scene_seconds(speech, list(LEAST.values()))
        name = OUT / f"euphrates_flood_voice_{kind}.mp4"
        V.encode(name, pages, timeline(dict(zip(PAGES, seconds))), speech, seconds)
        V.srt(name.with_suffix(".srt"), texts, speech, seconds)
        return f"{name.name}: " + " + ".join(f"{s:.1f}" for s in seconds) + f" = {sum(seconds):.1f} s"

    with ThreadPoolExecutor() as pool:
        print(*pool.map(make, VOICES), sep="\n")
    Image.fromarray(pages[0]).save(OUT / "video_cover.png")
