# Amended Majadas experiment • 27 November 2026

The original protocol is cde9654. Amendment 0bf19fd selects ES-LM2 for the July simulation. Both commits and tags are in benchmark/amended_protocol.bundle. No GitHub remote was configured and no external push occurred. The previous milestone and audit outputs document the decision history. The active reference is benchmark/reference_spec.yaml.

The common-year comparison requires at least five complete mornings per sensor in the seven-day calendar window in a reference year. All four sensors must meet that requirement. The original event audit used per-sensor years. The current protocol uses common years, with their interannual ranges and leave-one-year-out medians in results/reference_sensitivity.csv. The sample is too small for a precise tail probability. The eight complete soil mornings are June 12–14 and July 13–17. Common measured depths do not establish moisture below 30 cm.

Wind-sector diagnostics use ES-LM2 wind direction at the matched half-hours of the original nine eligible afternoons. Sector means weight half-hours equally. Counts by day overlap across sectors. Treat differences as descriptive; source-area and wind-speed changes could covary with direction. These sectors do not separate vegetation, treatment, time of day or soil effects.

The seasonal calendar includes 503 complete soil mornings. The 08 UTC initialization follows the end of the measured soil averaging window. Point profiles require surface pressure and geopotential, temperature, humidity, winds, pressure velocity and valid above-ground geometry. Surface 2 m temperature, dewpoint and boundary-layer height are retained for checks. Pressure velocity has units Pa/s. Conversion to vertical motion for a CLASS subsidence parameter requires local density and sign conventions. Seasonal evidence for G7 still requires common observed and modeled outcomes and successful structural recovery.

## Reproduce

    python seasonal_inputs.py /path/to/fluxnet-2025/archives results
    python fetch_profiles.py profiles --pilot-only
    python fetch_profiles.py profiles
    python check_eligibility.py results/morning_soil.csv profiles results/eligibility.csv

The pilot runs first and is excluded from subsequent monthly request batches. A retry reuses validated input files. The live pilot download stopped during CDS hostname resolution. No simulation or model-effect estimate exists. Inputs and the height operator still require validation after retrieval. ECMWF documents the invariant surface field under the single-level variable name geopotential (parameter 129).
