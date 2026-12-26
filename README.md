# Euphrates River flood, Raqqa and Deir ez-Zor, May–June 2026

What can open data show about a flood when the published figures disagree? This project maps the Euphrates River flood in north-east Syria in late May 2026 from two independent satellites, estimates the cropland and residents on the flooded land, and sets the result next to what each organisation reported.

**[Open the dashboard](https://op27.github.io/euphrates-flood-map/)**

![Situation snapshot](outputs/maps/snapshot_a3_preview.png)

## Key results

| | Value | Source |
|---|---|---|
| Land flooded on at least one date | 63–96 km² | this analysis, radar to optical |
| Share in Deir ez-Zor | about three quarters | this analysis |
| Still flooded, 12 June | ~8 km² | this analysis, optical |
| Cropland under water | 3,200–3,400 ha | this analysis, ESA WorldCover 2021 |
| Residents on flooded land | 10,000–16,000 (estimate) | this analysis, Kontur Population |
| Residents of Deir ez-Zor within 5 km of the river | 92% (estimate), on 10% of the land | this analysis, Kontur Population |
| Published farmland figures | 500 to 17,000 ha | SANA, Ministry of Agriculture, WFP, OCHA |

Figures are listed with their sources in [`numbers_check.csv`](outputs/tables/numbers_check.csv). Method and limits: [`methods_note.md`](outputs/methods_note.md).

Residents are modelled, not counted. Both satellites see open water only, so areas are minimums.

## What is here

- `docs/index.html`: the dashboard, one self-contained file that makes no network requests
- `outputs/maps/`: A3 snapshot (PDF and PNG)
- `outputs/tables/`: flooded area by date, exposure by sub-district, numbers check
- `scripts/`: the processing steps, numbered in order
- `templates/` and `content/`: design and text, kept apart from the numbers so the set can be reused
- `data/manifest.csv`: every source, with licence and link (raw data is not included)

## Reproduce

```
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Then run scripts `01` to `10` in order. No account is needed. Scripts `01` to `03` download the data and keep it, so a second run downloads nothing. The PDFs are printed with an installed Edge or Chrome.

The narrated video (script `10`) also needs a speech model that runs on your own computer: [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) (MIT; model Apache 2.0). Set `KOKORO_HOME` to a folder that holds its Python environment (`.venv`) and the two model files (`model/`). Everything else works without it.

To change the wording, edit `content/*.json`. To change colours, type or spacing, edit `templates/tokens.css`. Numbers come from `outputs/tables/` and are never typed by hand.

## Responsible use

- Public data only.
- The cause of the flood is reported as each source describes it. This project takes no position.
- No areas of control, military sites, evacuation routes or personal data.
- The boundaries and names shown do not imply official endorsement or acceptance.

This is a personal project. It is not a United Nations publication. It was built with an AI coding assistant (Claude Code).

## Licences

Code: [MIT](LICENSE). Data and maps: see [LICENSE-DATA.md](LICENSE-DATA.md).
