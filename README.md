# Closed AI Water Calculation (CAIWC)

Companion to the [CLEER Technical Report](https://reports.sustainableaigroup.com/CLEER-Tech-Report/) and the [Closed AI Emissions Calculation](https://reports.sustainableaigroup.com/ai-emissions/) (CAIEC). It converts the energy of closed AI model use into freshwater consumption for corporate inventories: on-site cooling water, electricity generation water and hardware manufacturing water, with a scarcity-weighted result (AWARE 2.0) next to every volume.

**Status: draft.** The first version, CAIWC-1226, has not been released. The repository is private until then.

## Key Numbers

| Factor | GPU-served | TPU-served | Applied to |
|---|---:|---:|---|
| On-site water, WUE | 0.54 L/kWh | 0.54 L/kWh | IT energy |
| Generation water, EWIF | 1.27 L/kWh | 1.27 L/kWh | Facility energy |
| Embodied water, volume | 0.15 L/kWh | 0.24 L/kWh | Accelerator energy |
| Embodied water, scarcity-weighted | 13.0 L world-eq/kWh | 20.9 L world-eq/kWh | Accelerator energy |
| AWARE 2.0 factor, US non-agricultural | 11.3 | 11.3 | On-site and generation litres |

| Result (defaults) | Water consumption | Scarcity-weighted |
|---|---:|---:|
| Typical GPT-4o chat session, inference | 2.77 mL | 38.9 mL world-eq |
| Worked example (80.3 MWh serving accelerator energy), inventory | 805.8 m³ | 11,466 m³ world-eq |
| Reference inventory (100 MWh GPU + 100 MWh TPU), inventory | 1,985 m³ | 30,103 m³ world-eq |

Every value is stored once in [`data/`](data/README.md). `python scripts/caiwc.py` recalculates the results and checks them against the report text.

## Repository

| Path | What it holds |
|---|---|
| `index.qmd` | The report (Quarto); `_changelog.qmd` is Annex D |
| `data/` | Every value the calculation uses, and the generated `results.csv` |
| `scripts/caiwc.py` | Calculation and checks (standard library only) |
| `VERSIONING.md` | Versioning, change records and release checklist |

Render locally with `quarto render`. The site, versioning and workflows follow [ai-emissions](https://github.com/sustainableaigroup/ai-emissions).

## License

Except where otherwise noted, the report text and original figures in this repository are licensed under the [Creative Commons Attribution 4.0 International License](https://creativecommons.org/licenses/by/4.0/).

© 2026 Sustainable AI Group.
