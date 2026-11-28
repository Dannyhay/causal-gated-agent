# causal-gated-agent

**A verification-gated workflow for land–atmosphere questions: it runs a process model and refuses to report a result that fails a physics or observation check.**

Status: prototype, in development (November 2026). The deterministic pipeline runs end to end on real data. The LLM layers (question → spec planner, slot-filling reply writer) are built and tested with scripted responses; live Claude and Ollama runs are next. See `AGENT.md`.

## What it does

A question such as *"How did soil moisture amplify the 2022 heatwave at ES-LM2 (Majadas de Tiétar)?"* becomes a typed experiment. CLASS4GL is run with the observed soil state and with a climatological reference. Deterministic gates then compare the control run with the flux tower. The effect is released only if every mandatory gate passes; otherwise the system withholds it or refuses, and says why.

```mermaid
flowchart TD
    Q[Natural-language question] --> P[LLM planner<br/>tools, then submit_spec]
    P --> V[Spec validator<br/>code]
    V -- "errors, max 3 attempts" --> P
    V --> X[Executor runs CLASS4GL<br/>5 soil states x 12 parameter sets]
    T[(Tower data<br/>FLUXNET ES-LM2)] --> X
    E[(ERA5 profiles<br/>503 mornings)] --> X
    X --> G[Deterministic gates G1-G8]
    T --> G
    G --> D{Decision<br/>answer / withhold / refuse}
    D --> W[LLM reply writer<br/>placeholders, never numbers]
    W --> C[Code fills and checks every number]
    C -- "errors, max 3 attempts" --> W
    C --> R[Reply + replayable run card]
```

An LLM touches exactly two stages: it proposes a specification, and it writes prose. Code validates the
specification, runs the model, scores the gates, decides, and supplies every number. Each LLM stage is
fenced by a code check that can hand the work back — up to three attempts — and the reply falls back to a
fixed template if three drafts fail.


Design rules:
- **The LLM never computes or verifies numbers.** All numbers come from code.
- **The verifier is not an LLM.** Thresholds are fixed in `configs/gates.yaml`.
- **Every number in a reply must appear in the gate report** (`score_gates.grounded`), or no reply is written.
- **Refusal is a first-class output**, scored like answers.

## First result: 2022 heatwave, ES-LM2 (13–17 July)

Four afternoons were simulated (13, 14, 16, 17 July). 15 July was excluded because three afternoon shortwave half-hours are gap-filled and the protocol requires measured radiation.

| Gate | Result (pooled, 40 half-hours) | Verdict |
|---|---|---|
| G4 temperature at 15 m | bias −0.40 K, RMSE 1.17 K | pass |
| G5 sensible heat | +35 % measured, +10.5 % closure-corrected | — |
| G5 latent heat | −78 % (r = 0.19) measured, −82 % (r = 0.36) closure-corrected | **fail** |
| G6 soil contrast | 10–30 cm below the reference interval on 5 of 5 mornings; probe repeatability undocumented | inconclusive |

**Decision: refuse.** The model reproduces afternoon air temperature but evaporates about a quarter of what the tower measures, so its estimate of the soil-moisture effect (withheld: +0.21 K mean, 0.13–0.30 K across days and soil parameters) rests on the wrong surface energy partition. A temperature-only check would have released it. Full reply: [`results/ES-LM2_event_2022-07/answer.txt`](results/ES-LM2_event_2022-07/answer.txt); gate details: `gate_report.json` in the same folder.

## Protocol and timestamps

The gates, benchmark questions and reference spec were committed before any event simulation: tag `protocol-v1` (27 Nov 2026, 21:07 CET) and the pre-simulation amendment `protocol-v1.1` (21:16). These are local commit times; the first push to GitHub was later, after results existed, so the public record shows only that the protocol is no later than the push. The gate thresholds, benchmark questions and reference spec are unchanged since `protocol-v1`/`v1.1`. Choices made after the freeze are recorded in `benchmark/amendment_2026-11-28.md`, adopted as `protocol-v1.2`; that amendment was written *after* the runs it describes and says so.

## Repository layout

| Path | Contents |
|---|---|
| `configs/gates.yaml` | frozen gate thresholds |
| `benchmark/` | questions, reference spec, amendments |
| `event_audit.py`, `majadas_coverage.py`, `paired_towers.py`, `check_eligibility.py` | observation audits and preflight |
| `fetch_profiles_arco.py`, `fetch_profiles.py` | ERA5 extraction (ARCO-ERA5, CDS fallback) and validation |
| `profiles/` | ERA5 3×3-cell extractions for 503 soil-complete JJA mornings, with chunk manifests |
| `pilot_pair.py`, `test_pilot_pair.py` | CLASS4GL paired runs, soil-parameter sweep, engineering test |
| `score_gates.py`, `score_g6.py` | gate scoring, decision and grounded reply |
| `results/` | derived tables and the event run cards, scores and replies |
| `patches/` | pandas ≥ 2 fix for CLASS4GL `sw_ap` (if your copy lacks it) |
| `cga/`, `prompts/`, `AGENT.md` | planner, validator, executor, reply writer, LLM backends |
| `ATMOSPHERE.md`, `SWEEP_AND_ARCO.md`, `JULY13.md` | design notes |

## Running it

Requirements: Python ≥ 3.11 with numpy, pandas, xarray, netCDF4, numcodecs; a CLASS4GL core exposed as `class_core` (`core`, `upstream_example()`); the FLUXNET ES-LM2 archive (not included, see below).

```bash
python test_pilot_pair.py /path/to/CLASS_package /path/to/EUF_ES-LM2_FLUXNET_2014-2024_v1.3_r1.zip
./RUN_EVENT.command        # set MAJADAS_CLASS, MAJADAS_ARCHIVE, MAJADAS_PYTHON if paths differ
```

`RUN_EVENT.command` runs the four event days, scores G6 and the pooled gates, and writes `runs/event_2022-07/answer.txt`.

## Limitations

- One site, one event, one model; the daily reset excludes heat carried over between days.
- The model's vegetation draws water only from 10–30 cm, while the oaks at Majadas use deeper water; this is the likely cause of the G5 failure.
- G2, G3, G7 and G8 are not scored yet; the parameter sweep is a placeholder, not site-supported bounds.
- G6 rests on four reference years and cannot pass without a documented probe repeatability.

## Data and licences

Code: MIT (see `LICENSE`).

Tower data: derived tables in `results/` contain values from the FLUXNET product for ES-LM2, shared under CC-BY-4.0. FLUXNET data products were produced and harmonized by eddy covariance regional networks and data processing centers, including AmeriFlux, ChinaFlux, European Fluxes Database, ICOS, JapanFlux, KoFlux, OzFlux, SAEON, and TERN. These products also include a modified version of ERA5 hourly data provided by the Copernicus Climate Change Service. Site: ES-LM2, "Majadas del Tietar South", 39.934593 N, 5.775881 W, 265 m, savanna; PI Sung-Ching Lee ([ICOS station metadata](https://meta.icos-cp.eu/resources/stations/ES_ES-LM2)).

> Ecosystem Thematic Centre, Carrara, A., Hertel, M., Kolle, O., Lopez Jimenez, R., Migliavacca, M., Perez-Priego, O., Reichstein, M., El-Madany, T. (2021). Fluxnet Product from Majadas del Tietar South, 2013-12-31–2020-12-31, FLUXNET, https://hdl.handle.net/11676/dDlpnhS3XKyZjB22MUzP_nAm

**That citation does not cover the data used here.** It is the 2021 release, covering 2013-12-31 to 2020-12-31. The archive these results come from is `EUF_ES-LM2_FLUXNET_2014-2024_v1.3_r1.zip`, and the event analysed is July 2022 — outside the cited period, although the 2015–2019 reference years fall inside it. The citation and PID for the 2014–2024 v1.3 release must be taken from that download's own metadata and added here before this repository is made public or cited. The raw FLUXNET archive is not redistributed here; download it from the ICOS Carbon Portal.

ERA5: `profiles/` contains extractions from ERA5 hourly data on pressure and single levels (Hersbach et al. 2020), read from the ARCO-ERA5 store (Carver & Merose 2023). Contains modified Copernicus Climate Change Service information (2026).

CLASS4GL (Wouters et al. 2019) is not included; `patches/` contains a diff against its `model.py`.
