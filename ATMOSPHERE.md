# Atmospheric initialisation: station pressure, θ reference, CLASS4GL profile mode • 28 November 2026

## Changes in `pilot_pair.py`

1. **Station pressure.** `tower()` reads `PA_F` (or `PA`), in kPa. If a QC column exists, only measured values are used. It stops if the archive has no station pressure or if the 07:30–08:00 UTC value falls outside 800–1050 hPa.
2. **Terrain offset.** The ERA5 cell surface is about 511 m and the tower about 260 m. `initialize()` shifts every ERA5 height by the hypsometric thickness between ERA5 surface pressure and station pressure, Δz = (Rd·Tv/g)·ln(PA/sp), with Tv from ERA5 t2m and the lowest-level q. It then extends the morning mixed layer down to the tower: θ, q, u and v are unchanged, and h = ERA5 BLH + Δz. For 13 July, sp is 960.6 hPa and PA must come from the archive. With a test value of 985.5 hPa, Δz = +227 m and h rises from 266 m to 493 m.
3. **θ reference.** CLASS uses θ referenced to its surface pressure Ps: it computes `qsat(theta, Ps)` and `esat(theta)`, and recovers T as θ·(p/Ps)^κ. `fetch_profiles.above_ground()` returns θ referenced to 1000 hPa, so it is no longer used here. θ is recomputed from ERA5 T as T·(PA/p)^κ. The previous version gave the land surface air that was too warm: by about 3.6 K at 960 hPa, or about 1.3 K at 985 hPa. Its 15 m operator used the same 10⁵ Pa reference, which largely cancelled the error in T15 and hid it. The operator now uses T15 = θ15·(p15/Ps)^κ with Ps = PA. Constants match CLASS (Rd = 287, cp = 1005, g = 9.81).
4. **Profile mode (default).** `--atmosphere profile` passes CLASS4GL `sw_ap=True` and an `air_ap` table. The first three rows are the mixed-layer rows CLASS4GL requires (z = 2 m, z = h, z = h with the jump). Above them come every ERA5 level more than 1 m above h, with z relative to the tower, p, θ (PA-referenced), q, u and v. The free troposphere's structure (stable cap, near-neutral residual layer, stable layer above) is kept, and CLASS4GL applies its own `gammatheta_lower_limit` (0.002 K m⁻¹). `--atmosphere fit` keeps the previous single three-level lapse rate for comparison. Both modes require a jump of at least 0.1 K at h; fit mode also requires a positive lapse rate. The table is written to `initial_air_profile.csv`, and its hash is recorded with each member's inputs.
5. **Guard.** During `model.run()`, pandas `ChainedAssignmentError` warnings are raised as errors. After the run, the driver checks that the core actually activated `sw_ap`.
6. **Run card.** Adds `atmosphere_setup`: mode, ERA5 surface pressure, station pressure and its column, terrain offset, ERA5 BLH, θ reference, and the number of profile levels above h.

## CLASS4GL profile mode on current pandas (`patches/class4gl_sw_ap_pandas2.patch`)

Upstream CLASS4GL `model.py` (github.com/hendrikwout/class4gl) does not run `sw_ap` on pandas ≥ 2:
- `DataFrame.append` was removed in pandas 2.0 (`AttributeError`);
- under pandas copy-on-write (the default in pandas 3), `self.air_ap['theta'][0:3] = np.nan` and `air_ap_head.values[...] = ...` are silent no-ops.

The patch replaces these with `.iloc`/column assignment and `pd.concat`. It covers only the `sw_ap` path (the `sw_ac` code paths are not patched). **Check the pinned CLASS_Local_Package and your pandas version** (`python -c "import pandas; print(pandas.__version__)"`). If the pinned core is unpatched, profile mode now stops with `ChainedAssignmentError` instead of silently running without the profile, as verified here against unpatched upstream.

## Tests (shim around patched upstream CLASS4GL, pandas 3.0.5)

- `test_pilot_pair.py` PASS with profile mode as the default (60 trajectories, 12 parameter sets, 4 variants).
- Real 13 July ERA5 column, synthetic tower radiation, test PA = 985.5 hPa. These show model behaviour, not event results:

| Mode | h at 10 / 12 / 14 / 16 UTC (m) | Afternoon ΔT15 (K) | ΔH | ΔLE (W m⁻²) | Δh (m) |
|---|---|---|---|---|---|
| fit | 892 / 1317 / 1629 / 1811 | 0.323 | 11.5 | −11.6 | 41 |
| profile | 880 / 1720 / 2825 / 3385 | 0.242 | 12.5 | −11.8 | 123 |

ERA5 BLH at 14 UTC is 2168 m above the cell, about 2395 m above the tower. Profile mode brings h from about 30% too low to about 18% too high (with synthetic radiation). The flux response barely changes, but ΔT15 drops by about 25%, because the extra heat is mixed through a deeper layer. A boundary layer that is too shallow inflates the temperature signal.

## Still open

- Confirm `PA_F` is present in the FLUXNET-2025 ES-LM2 archive, and the tower elevation, from site metadata.
- The height operator still uses d = ⅔·8.7 m, which the CLASS surface layer does not include (inconsistent with G4's "consistent roughness/displacement").
- The pilot driver initialises at the fixed 13 July 08 UTC. The seasonal G7 runs need a per-day loop over `profiles/<batch>_*.nc`.
- Subsidence: `sw_ac` with ERA5 `w` (moving the free-tropospheric profile) is not used. ws = −divU·h from ω at h only.
