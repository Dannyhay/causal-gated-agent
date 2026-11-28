# Majadas verification-gated prototype

See [CURRENT.md](CURRENT.md) for the active protocol, common-year reference rule and retrieval commands. MILESTONE.md records the preceding freeze. The material below documents the earlier ES-LM2 feasibility audit.

# LIST verification-gated prototype • first working milestone

## Replay

Use Python 3.11, pandas 3.0.5 and NumPy 2.4.6 (tested). Supply the original ES-LM2 FLUXNET archive and the existing CLASS_Local_Package installation. Both are external inputs.

    python event_audit.py /path/to/EUF_ES-LM2_FLUXNET_2014-2024_v1.3_r1.zip > audit.json
    python class_check.py /path/to/CLASS_Local_Package > installation.json

The JSON snapshots alongside the scripts are the actual outputs of these runs. The archive and model hashes allow comparison on replay.

## Observation protocol

Use archive start timestamps in site clock time. QC flag 0 selects measured observations for all MDS fields. NETRAD availability uses finite values after removing the missing sentinel. Daily tower Tmax requires at least 44 of 48 measured half-hours. Pool JJA Tmax from earlier summers with at least 80 valid days, then take the 90th percentile. Three or more consecutive valid days strictly above it form an episode. Missing days break a run. Boundary flags record whether the preceding and following days could be classified. Coverage fractions include nights. Daytime paired flux coverage and bias remain to be assessed.

For each episode's first observable morning, average all six measured values from 06:00 through 08:30. For each sensor, compare with the median of prior-year calendar-week medians (±3 days, at least five complete mornings per year and three eligible years). Reference years can differ by depth. These are descriptive local references. Matched-year sensitivity and measurement uncertainty belong in the perturbation gate before using differences as model inputs.

## Site-specific decisions

The archived BIFVARINFO_HH metadata list TA_F_MDS at 15 m and SWC sensors at 5, 10, 20 and 30 cm. A model T2m comparison requires a matched observation or a separately verified height operator. The four probes constrain an observed profile down to 30 cm. Deeper root-zone initialization requires an explicit assumption and sensitivity test.

Use 13–17 July as the primary ES-LM2 daily-run window within the 8–17 July Extremadura heatwave documented by AEMET. The tower cannot establish local onset. Keep 21–24 July as a separate local episode. ES-LM2 is the N+P treatment. ES-LMa is the untreated footprint and ES-LM1 the N treatment. Keep their soil states and flux targets separate. See majadas_coverage.json for the measured-data gap and the neighbouring towers. No 2022 site pressure-level profile was located in the checked local holdings. The collocated local profile file covers 2017. Supplying event-year morning profiles is the next forcing milestone. A daytime CLASS experiment initialized each morning estimates same-day sensitivity conditional on the observed atmospheric state.

The coupled reference run tests finite outputs, positive layer depth and maximum absolute energy residual below 1e-5 W/m². It does not test site skill. No 2022 counterfactual, seasonal LKIF, LLM benchmark or heat attribution has yet been executed. When comparing observed and simulated LKIF, record the drift coefficient and covariance ratio separately. Equal flow signs can arise from different combinations of these factors. Missing or inconclusive flow estimates leave mechanism agreement unverified.
