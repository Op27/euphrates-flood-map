# Methods note: Euphrates River flood, Raqqa and Deir ez-Zor, May–June 2026

**Question.** How far did the Euphrates flood in late May 2026, when did the water leave, and how much cropland and how many residents were on the flooded land?

**Study area.** The river from the Euphrates (Tabqa) Dam to the Iraqi border, 3 km each side of its usual channel, in Raqqa and Deir ez-Zor governorates. Analysis on a 20 m grid in UTM 37N (EPSG:32637).

## Data

| Theme | Source | Licence | Note |
|---|---|---|---|
| Optical images | Sentinel-2 L2A, AWS Open Data | Copernicus free and open | 13, 23, 30–31 May; 2, 5–7, 12 June |
| Radar flood layer | Copernicus Global Flood Monitoring (GFM), Sentinel-1 | Copernicus free and open | seven three-day looks, 13 May–20 June |
| Land cover | ESA WorldCover 2021 v200 | CC BY 4.0 | cropland and permanent water |
| Boundaries | OCHA COD-AB Syria v01 | CC BY-IGO | governorates, sub-districts |
| Population | Kontur Population, releases of June 2022, November 2023 and December 2026 | CC BY | modelled residents; HDX gives no single reference year |
| Reported figures | OCHA (through UNFPA), IFRC, WFP and DG ECHO (through Copernicus EMS), FEWS NET, SANA, AFP, AP | see each source | kept with source and date in `humanitarian_figures.csv` |

## Steps (scripts 01–10, run in order)

1. Download the GFM layers, boundaries, population and land cover, and read the Sentinel-2 windows along the river.
2. Usual water = WorldCover permanent water plus water on the Sentinel-2 image of 13 May 2026.
3. Optical flood = open water (MNDWI above 0) outside usual water. Radar flood = the GFM flood layer outside usual water. Patches under 0.2 ha are dropped.
4. Cloud shadow looks like water. Within 500 m of cloud or shadow, an optical cell counts only when another image also shows flood there. This removed about 2 km² on 2 June.
5. Cropland = WorldCover cropland cells on flooded land.
6. Residents = Kontur population of each 400 m hexagon spread evenly over its land, summed over the flooded cells.
7. Every figure is given as a range: radar to optical and, for residents, three Kontur releases.
8. Residents near the river = Kontur hexagons whose centre is within 5 km of the river's usual channel below the dam, as a share of the governorate: 92% in Deir ez-Zor (on 10% of the land) and 57–61% in Raqqa (on 7%).
9. Every figure in the products is listed in `outputs/tables/numbers_check.csv`.

## How the two satellites compare

At the peak the optical images show 88 km² (30–31 May) and radar 61 km² (31 May–2 June). About 44 km² is common to both. Both rise after 23 May and are back near zero by mid-June. A stricter or looser optical threshold gives 77–97 km².

For Deir ez-Zor, the whole water surface (river and flood) grew about 2.4 times: it was 56 km² on 13 May against 61 km² in the WFP assessment, and 136 km² on 30–31 May against 189 km². The first pair agrees within 10%. The second does not: ours is 28% lower. WFP's method and area have not been seen, so the gap is not explained.

## Limits

- Both satellites see open water only. Water under standing crops, trees or between buildings is missed, so areas are minimums.
- GFM marks about a quarter of the study area as unreadable for radar.
- No radar pass on 28–30 May and no optical image between 23 and 30 May, so the exact day of the peak is not known.
- On 2 June, cloud or shadow covered about 91 km² of the study area.
- WorldCover describes 2021. Fields not mapped as cropland then are left out; a third (optical) to a half (radar) of the flooded land falls in the cropland class.
- Residents are modelled. The range is not a count of people present or affected.
- Reported figures differ in area, date and definition. They are shown side by side and never merged.

## Neutrality and safety

The cause is reported as each source describes it. This product takes no position on dam operations in Türkiye or Syria. Areas of control, military sites, evacuation routes and personal data are not shown.

Contains modified Copernicus Sentinel data 2026 and modified Copernicus Emergency Management Service information 2026. Independent product based on open data; not a United Nations publication. Created 25 December 2026.
