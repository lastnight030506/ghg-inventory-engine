# GHG Inventory & Dispersion Engine

[![ci](https://github.com/lastnight030506/ghg-inventory-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/lastnight030506/ghg-inventory-engine/actions/workflows/ci.yml)
![tests](https://img.shields.io/badge/tests-130%20passing-brightgreen)
![coverage](https://img.shields.io/badge/coverage-96%25-brightgreen)
![mypy](https://img.shields.io/badge/mypy-clean-blue)
![python](https://img.shields.io/badge/python-3.12-blue)

A GHG inventory tool for an exporting manufacturer that has to answer **two
regulators with one stack**: the carbon it reports (EU CBAM, ISO 14064-1) and the
air quality it causes downwind (local permitting). Most tools do one or the
other; the emissions leaving a stack and the concentration arriving at a
neighbour's fence are the same physical event.

```bash
git clone <this-repo> && cd ghg-inventory-engine
docker build -t ghg-engine .
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD/out:/app/out" ghg-engine
```

Two commands and a clone. The first run prints the inventory to stdout and
writes the report to `out/` as Markdown and PDF, plus the chart PNGs the report
embeds. No spreadsheet, no API key, no network.

`--user` matters: the container runs unprivileged and a bind-mounted directory
does not inherit the image's permissions, so without it the report is written as
uid 10001 and your own user cannot overwrite it on the next run.

---

## What the output looks like

Committed in [`out/`](out/) so you can read the deliverable without building it:

- [`emissions_report.md`](out/emissions_report.md) / [`emissions_report.pdf`](out/emissions_report.pdf) — the full report
- [`scenario_comparison.md`](out/scenario_comparison.md) — year-over-year decomposition and the Scope 2 dual figure
- [`emissions_ledger.csv`](out/emissions_ledger.csv) — line-level ledger: every factor, its citation and GWP, and the tCO₂e it produced
- [`run_manifest.json`](out/run_manifest.json) — run timestamp, input SHA-256 hashes, scope totals, schema versions
- [`plume_footprint.png`](out/plume_footprint.png) — the downwind concentration map
- [`scope_breakdown.png`](out/scope_breakdown.png) — scope totals
- [`monthly_trend.png`](out/monthly_trend.png) — monthly series

![Downwind ground-level concentration footprint](out/plume_footprint.png)

The headline: **3,737 tCO₂e** for the year — 36.4% Scope 1, 57.2% Scope 2, 6.4%
Scope 3 — and a peak ground-level concentration of **340 µg/m³ at 811 m**
downwind, from a 25 g/s release at a 30 m stack in neutral air.

## What it does

| Stage | What happens | Why it is built this way |
|---|---|---|
| **Ingest** | Monthly activity CSV: kWh, litres, tonnes, tonne-km | Every row validated at the boundary; a unit typo fails loudly instead of landing in a total |
| **Factor join** | Activity × cited emission factor → one line per gas | Factors live in a CSV with citation + year; a factor with no citation cannot load |
| **Scope totals** | Scope 1 (combustion), Scope 2 (grid), Scope 3 (freight) | Same arithmetic as the ledger, so the headline is checkable by hand |
| **Dispersion** | Gaussian plume, Pasquill–Gifford stability, Briggs σ | Ground reflection + mixing-lid reflection; the standard screening model |
| **Footprint** | Contoured downwind concentration zone (µg/m³) | A single receptor answers "are we over the limit"; the map answers "who is" |
| **Scenario** | Year-over-year split into activity vs factor effects; Scope 2 location vs market | A falling total caused by a factor update is not a reduction |
| **Report** | Markdown + PDF, charts, provenance table | One authored source, rendered twice — the two can't disagree |

## The numbers, and where they come from

Every emission factor is in [`data/factors/emission_factors.csv`](data/factors/emission_factors.csv)
with its citation and publication year. The register is data, not code, so an
auditor reads it next to the report. Current contents:

| Source | Factor basis | Scope |
|---|---|---|
| `grid_electricity` | Vietnam grid EF 0.6187 tCO₂/MWh (data year 2024, DCC/MAE) | 2 |
| `diesel_furnace` | IPCC 2006 Table 1.4 CO₂ + Table 2.3 CH₄/N₂O, × NCV, × 0.84 kg/L | 1 |
| `coal_boiler` | IPCC 2006 Table 1.4 CO₂ + Table 2.3 CH₄/N₂O, × NCV (other bituminous) | 1 |
| `inbound_freight_road` | GLEC / UK DESNZ 2024, road HGV tonne-km | 3 |
| `inbound_freight_sea` | GLEC / UK DESNZ 2024, container ship tonne-km | 3 |

### Three factor choices that are easy to get wrong

These are the ones a reviewer checks, and where this tool deliberately differs
from a naive spreadsheet:

1. **Table 2.3, not Table 2.2.** IPCC's Table 2.2 gives CH₄/N₂O for *energy
   industries* (power and heat generation). A factory's furnace and boiler belong
   to Table 2.3, *manufacturing and construction*, where diesel CH₄ is 10 kg/TJ
   rather than 3 and coal CH₄ is 10 kg/TJ rather than 1. Using the power-sector
   table on an industrial stack understates methane by 3–10×.
2. **Non-fossil methane for combustion.** GHG Protocol's GWP guidance assigns
   CH₄ **non-fossil (27.0)** to stationary and mobile combustion, and reserves
   fossil CH₄ (29.8) for fugitive fossil sources. The register therefore carries
   `CH4_non_fossil`; the two are not interchangeable and the loader rejects a
   generic `CH4`.
3. **Latest official grid factor.** Vietnam publishes one national value a year,
   with no regional or hourly split: 0.9130 (2018) → 0.6766 (2022) → 0.6592
   (2023) → **0.6187 (2024, latest)**. The register uses 2024. Note this is a
   *location-based* factor; a market-based figure needs contractual instruments
   and is a separate methodology.

The IPCC tables are unchanged by the 2019 Refinement (Vol. 2 Ch. 1 and Ch. 2 are
both marked "no refinement" for these values).

> **Factors are only as good as their edition.** A factor update changes the
> total without changing any activity data. The register carries
> `publication_year` per row precisely so a year-on-year comparison can be
> attributed to the factor change rather than to a real reduction. On its own,
> switching this facility's Scope 2 from the 2022 to the 2024 grid factor would
> move the total by about 8.6% with no physical change at all.

Global warming potentials are **IPCC AR6 WG1, 100-year**: CO₂ 1.0, CH₄ fossil
29.8, CH₄ non-fossil 27.0, N₂O 273.0.

## Honest limits

This is a calculation engine, not an assurance opinion and not a compliance
determination.

- **Dispersion is a screening model.** Gaussian plume assumes steady wind, flat
  terrain, no chemistry, no deposition, one point source. Regulators screen
  permits with it; a site-specific AERMOD run is what an EIA actually requires.
- **Scope 2 is location-based.** A market-based figure needs contractual
  instruments (RECs, PPAs) and is a separate methodology, not a second column.
- **Freight is tank-to-wheel only.** Well-to-wheel would roughly double it.
- **One facility, operational control.** A group inventory needs a consolidation
  boundary and a statement of which one.
- **The activity data is simulated.** It is shaped like a real plant (seasonal
  electricity load, winter steam demand) so the pipeline is exercised
  realistically, not because the numbers belong to anyone.

## Repository layout

```
src/ghg/
  activity.py    # CSV ingest, unit canonicalisation, fail-closed validation
  factors.py     # factor register loader, AR6 GWP table, unit maths
  inventory.py   # join + convert + aggregate
  dispersion.py  # Gaussian plume, Briggs coefficients, plume rise
  plume_map.py   # vectorised concentration field + contour map
  chart.py       # scope breakdown + monthly trend PNGs
  report.py      # Markdown generation
  pdf.py         # Markdown -> PDF renderer
  ledger.py      # machine-readable ledger CSV + run manifest JSON
  cli.py         # `ghg inventory | dispersion | factors`
data/
  activity/      # the monthly activity extract
  factors/       # the cited factor register
  stack.json     # stack + meteorology for the dispersion section
tests/           # pytest: validation, arithmetic, physics, report, PDF, scenario, pipeline
```

## Machine-readable outputs

A PDF is a poor integration point: a BI tool, an ERP reconciliation or an
auditor's data room cannot parse a table out of one, and re-keying the numbers by
hand is exactly the manual step an inventory exists to remove. So each run also
writes two files beside the reports.

**`out/emissions_ledger.csv`** — one row per (period, source, gas):

| period | activity_source | scope | gas | quantity | unit | emission_factor | denominator | mass_kg | gwp100 | tco2e | citation |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 2025-01 | grid_electricity | 2 | CO2e | 332895 | kWh | 0.6187 | kWh | 205962.14 | 1 | 205.96 | Vietnam grid EF, 2024 |
| 2025-01 | diesel_furnace | 1 | CO2 | 8040.9 | L | 2.6765 | L | 21521.47 | 1 | 21.52 | IPCC 2006 T1.4 |
| 2025-01 | diesel_furnace | 1 | CH4_non_fossil | 8040.9 | L | 0.000361 | L | 2.90 | 27 | 0.078 | IPCC 2006 T2.3 |

Every row carries the factor, its denominator and mass unit, the citation, the
publication year and the GWP that was applied. A tCO₂e number whose factor cannot
be cited is not evidence, so no field is derived twice and nothing is dropped on
the way out.

**`out/run_manifest.json`** — run identity, so a total can be tied to its inputs:

```json
{
  "schema_version": "ghg-run-manifest.v1",
  "run_timestamp": "2025-12-01T00:00:00+00:00",
  "gwp_standard": "IPCC AR6 WG1, 100-year (Table 7.15)",
  "line_count": 108,
  "total_tco2e": 3737.04825528,
  "scope_totals_tco2e": {"1": 1360.01, "2": 2138.23, "3": 238.81},
  "inputs": {"activity": {"name": "activity_2025.csv", "sha256": "918a07…"},
             "factors":  {"name": "emission_factors.csv", "sha256": "e1fedf…"}}
}
```

`run_timestamp` honours `SOURCE_DATE_EPOCH`, so the committed manifest can be
regenerated and compared byte for byte — CI does exactly that, and also asserts
the ledger sums to the manifest's own total.

CSV rather than Parquet on purpose: emitting Parquet needs `pyarrow`, and adding a
large binary wheel to a CLI whose runtime is numpy/matplotlib/fpdf2 is a poor trade
for a format DuckDB, pandas, Excel and Power Query all read as-is. Converting is
one line:

```bash
duckdb -c "COPY (SELECT * FROM read_csv('out/emissions_ledger.csv')) \
           TO 'out/emissions_ledger.parquet' (FORMAT parquet)"
```

## Scenario analysis: is a fall a reduction?

A total that drops is not automatically a reduction. Part of any year-on-year
change comes from an emission factor being republished, not from anything the
plant did — and a report showing only totals cannot tell the two apart.

```bash
ghg scenario --out out
```

Every source's change is split into three terms that sum exactly to the observed
difference:

```
activity_effect = (Q_new - Q_old) x EF_old      what the plant consumed
factor_effect   = Q_old x (EF_new - EF_old)     what the register said
interaction     = (Q_new - Q_old) x (EF_new - EF_old)
```

On the shipped data that matters:

| Effect | Grid electricity | Reading |
|---|---:|---|
| Activity | **+158.21 t** | consumption rose 7.5% |
| Factor | **−130.25 t** | grid factor fell 6.1% (0.6592 → 0.6187) |
| Interaction | −9.72 t | |
| **Net** | **+18.24 t** | looks like a 0.9% rise |

The naive headline, "electricity emissions up 0.9%", hides two opposite moves of
an order of magnitude more. One is the plant growing; the other is Vietnam's grid
decarbonising. Only the first is something the operator can act on.

### Both Scope 2 figures, never summed

The GHG Protocol Scope 2 Guidance requires a location-based and a market-based
figure where contractual instruments exist. They answer different questions:

| Method | Answers |
|---|---|
| Location-based | what intensity is the grid I draw from? |
| Market-based | what did the contracts I hold actually buy? |

```bash
ghg scenario --instrument "wind PPA" 1200 0.0 --out out
```

The model refuses instruments covering more electricity than was consumed — that
is how a market-based figure gets gamed — and says plainly when no instruments
exist that the market figure is not a reduction.

## How the dispersion model was verified

The chemistry and the plumbing are easy to get right; the physics is where a
plausible number hides a wrong one. So the constants were checked against
published sources rather than written from memory, and each check is a test:

| Claim | How it is pinned |
|---|---|
| Briggs rural σ_y, σ_z coefficients | `test_briggs_sigma_is_a_factor_of_x_in_neutral_air` — note σ_z uses b=0.0015, not σ_y's 0.0001 |
| Briggs urban E/F coefficient | `test_urban_coefficient_tables_differ_from_rural_per_class` — catches the 0.00015 → 0.0015 slip |
| Rural vs urban wind-profile exponents | `test_wind_profile_increases_with_height` — p=0.15 rural / 0.25 urban for class D |
| Holland plume rise | `test_holland_plume_rise_by_hand` — arithmetic in the docstring, 20.03 m |
| Briggs stack-tip downwash *lowers* the stack | `test_downwash_correction_lowers_the_stack_for_a_lazy_plume` — h' = h + 2[(vs/u)−1.5]d |
| Ground-level Gaussian with reflection ×2 | `test_centreline_concentration_by_hand` — full worked sum, 222.9 µg/m³ at 500 m |
| Lid reflection series | `test_mixing_lid_stops_the_far_field_from_decaying_away` |
| Well-mixed limit when σ_z > 1.6·L | `test_well_mixed_limit_is_used_when_sigma_exceeds_the_lid` |
| Map agrees with scalar model | `test_map_summary_matches_the_scalar_model` — the numpy and scalar paths are separate implementations |
| Peak is downwind, not at the stack | `test_peak_is_a_local_maximum` |

### Five bugs found during development, all of which produced plausible output

1. **Stack-tip downwash applied backwards.** I had raised a slow exit velocity to
   1.5u; Briggs actually *lowers the stack height* by `2[(vs/u)−1.5]d`. The
   effect is non-conservative — it under-predicts ground-level concentration for
   exactly the low-velocity stacks a permit reviewer asks about.
2. **Urban wind exponents on rural sites.** Class F at a 30 m stack differs by
   24% between the two sets, and concentration is inversely proportional to wind
   speed, so every stable-air rural result was biased.
3. **Urban σ_z coefficient for E/F was 10× too large** — invisible at 500 m,
   wrong at 2 km where a fence-line receptor sits.
4. **`mass_emitted_kg` ignored the factor's mass-unit multiplier** while `tCO2e`
   applied it, so the two ledger columns disagreed by 1000× for gram-based
   factors.
5. **The provenance table declared 7 columns and emitted 6**, so the PDF renderer
   silently dropped every row. A column-count test now guards it.

Two of these (1 and 2) were caught by an independent review of the physics after
the tests were green — which is the argument for having the numbers checked
against a published source rather than only against themselves.

## Running it

### Docker (the intended path)

```bash
docker build -t ghg-engine .
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD/out:/app/out" ghg-engine
```

### Tests, in the same image

```bash
docker run --rm ghg-engine pytest -q
```

### Without Docker

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
ghg inventory --out out
pytest -q
```

### Reproducible output

The report stamps its own generation time, so two runs over the same data used to
differ and the committed artifact could never be verified. The timestamp now comes
from `SOURCE_DATE_EPOCH` (the reproducible-builds convention):

```bash
SOURCE_DATE_EPOCH=1764547200 ghg inventory --out out
```

With it pinned, the Markdown, the PNGs, the ledger CSV and the run manifest are
byte-identical across runs and machines, and so is the PDF **on the same system**.
The ledger and manifest are the two files that most need this property: the
manifest records input hashes, so regenerating it has to produce the same bytes
or the CI staleness check degrades into noise.

The PDF is not byte-identical *across* systems, and pretending otherwise would be
wrong: it embeds a subset of the system DejaVu font, and different distributions
ship different DejaVu builds (the host and the slim Docker image here differ; the
embedded font makes the file about 5 KB larger). The rendered *text* and page count
are identical everywhere — only the embedded font bytes differ. CI therefore
compares the Markdown byte for byte and the PDF by text and page count, which is
what actually has to stay stable.

### Tests and CI

`pytest tests/ --cov=ghg` runs 144 checks at 96% coverage. GitHub Actions runs
lint, mypy, the coverage gate (90% floor), the full pipeline — including an
assertion that the ledger reconciles to the manifest's own headline total — the
Docker build and the in-image test suite on every push. A separate job builds the
wheel, installs it into a clean venv and runs the CLI from a directory with no
`data/` of its own, so the packaging cannot break silently. A final job regenerates
the reports, ledger and manifest and diffs them byte for byte against the
committed copies.

### Ad-hoc dispersion

```bash
ghg dispersion --height 30 --emission 25 --wind 3 --stability D \
               --distance 100 300 500 1000 2000
```

Prints ground-level concentration (µg/m³) on the plume centreline at each
distance. `--mixing-height` enables lid reflection.

## Using it on your own plant

1. Replace `data/activity/activity_2025.csv`. Required columns: `period` (ISO
   month), `site`, `activity_source`, `quantity`, `unit`.
2. Point each `activity_source` at a factor row in
   `data/factors/emission_factors.csv`. An unregistered source is an error, by
   design — there is no fallback factor.
3. Check the unit: `activity_unit` must equal the factor's
   `factor_unit_denominator`. There is no implicit kWh→MWh conversion, because
   that is a 1000× error a plausible total hides.
4. Set the stack and meteorology in `data/stack.json`.
5. `ghg inventory`.

## Why the tests are shaped this way

Each test is a specific way the spreadsheet approach fails:

- `test_hand_calculated_diesel_line` — the arithmetic is worked in the docstring
  and asserted, so the tCO₂e column means what the report claims.
- `test_unit_mismatch_fails_rather_than_reinterpreting` — the 1000× error.
- `test_non_monthly_periods_are_rejected` — a quarter labelled `2025-Q1` cannot
  be summed into a monthly series without an allocation someone approved.
- `test_total_appears_in_headline_and_matches_ledger_sum` — re-derives the
  headline from the printed ledger, the way a reviewer checks it.
- `test_mass_unit_gram_is_applied_once` — pins the mass-unit multiplier, which a
  previous version applied in one column and not the other.

## Licence

MIT.
