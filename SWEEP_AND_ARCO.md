# Pilot sweep and ERA5 without CDS • 27 November 2026

## What changed

- `pilot_pair.py` runs the 13 July pair over a soil-parameter grid (`configs/pilot_sweep.json`: wwilt 0.06–0.09 × wfc 0.18–0.26, wsat 0.38). For each set it runs five members: control, the preregistered `full` reference, and three single-layer variants (`wg_only`, `w2_only`, `robust20_only`, where only the 20 cm channel takes its reference value). It writes `sweep.csv`, all trajectories, LE by tile (`LEveg`, `LEsoil`, `LEliq`), unadjudicated control-vs-tower skill per parameter set, and the sign stability and range per variant. The baseline (0.08, 0.22, 0.38) is reported separately under `preregistered_baseline`. The run card now hashes `pilot_pair.py`, `fetch_profiles.py` and the sweep config. The grid is an exploratory placeholder, not the G8 adjudication range.
- `fetch_profiles_arco.py` extracts the same ERA5 fields from the public ARCO-ERA5 Zarr store on Google Cloud (`gcp-public-data-arco-era5`, `full_37-1h-0p25deg-chunk-1.zarr-v3`), anonymously over HTTPS. Its output files pass `fetch_profiles.point()` unchanged. A manifest records every chunk key, byte count and SHA-256. `fetch_profiles.point()` gained an optional `which` hours argument (default unchanged).
- `RUN_JULY13.command` uses the ARCO fetcher. The CDS command is kept as a commented fallback.
- `profiles/` already contains the validated 13 July 06–09 UTC pilot files (24 chunks, 2.5 GB transferred, 14 s), so the launcher skips the download.

## Tests

`test_pilot_pair.py` passes with the synthetic atmosphere and a synthetic tower archive, against a shim around upstream CLASS4GL `model.py` (github.com/hendrikwout/class4gl), not the pinned CLASS_Local_Package: 60 trajectories of 480 steps, 12 parameter sets, four variants, in 12 s. The upstream coupled example closes the energy balance to 3.8e-12 W m-2, comparable to `class_check.json`. Rerun the test with the pinned package.

## Findings from the real 13 July column (no event result)

1. **Terrain mismatch.** The nearest ERA5 cell (40.0, −5.75) has a mean terrain height of 511 m and 960.6 hPa surface pressure at 08 UTC. The neighbouring row to the north reaches 976–1155 m (Gredos foothills). The tower stands at about 260 m (to confirm from site metadata and `PA_F`). Converting model θ to 15 m air temperature with the ERA5 surface pressure would put the model about 2.5 K cooler than the tower from geometry alone, enough to fail G4's 1 K bias limit. Either set `Ps` and the height operator from the tower pressure and extend the mixed layer down to site elevation, or compare in potential temperature.
2. **One lapse rate cannot represent this column.** At 08 UTC: ERA5 BLH 266 m, with only the 950 hPa level (100 m) below it. There is a stable layer from 337–829 m (≈0.007 K m⁻¹), a near-neutral residual layer from 1.1–2.2 km (≈0.0008 K m⁻¹), and stable air above. The three-level fit picks 0.007 K m⁻¹. Illustrative CLASS runs from this start with synthetic tower radiation reach h = 1.49 km at 14 UTC; ERA5 BLH is 2.17 km. Forcing the residual-layer rate instead runs away to 6.3 km. A shallow model boundary layer concentrates surface heating, so it would also inflate ΔT between members. CLASS4GL's profile mode (`sw_ap`, full fitted air profile) exists for this; the pinned core appears to be CLASS4GL `model.py`.
3. **Sensitivity in the synthetic sweep (plumbing check, synthetic forcing).** Perturbing wg alone barely changes the afternoon: force-restore dries a near-wilting top layer within hours, so its effect is mostly confined to the morning. The persistent signal is carried by w2 through transpiration. Across wwilt 0.06–0.09 at wfc 0.22, `full` ΔLE ranged from −8.7 to −13.3 W m⁻² and ΔT15 from +0.25 to +0.27 K, sign-stable. `robust20_only` gave about half the `full` effect. These numbers are not event estimates. They show the earlier claim that wwilt would decide the answer was overstated for this model; the real-forcing sweep will say whether that holds at Majadas.

## Seasonal inventory (fetched 28 November 2026, 00:12–01:30)

All 503 soil-complete mornings were fetched for 06–09 UTC, as the amendment specifies: the 13 July pilot plus 19 monthly batches, 2015-06 to 2022-08. That is 2,012 hourly timestamps and 22,132 chunks, about 1.3 TB transferred at about 225 MB/s. The extracted files take 12 MB in `profiles/`: for each batch, `<batch>_pressure.nc`, `<batch>_single.nc`, `<batch>_above_ground.nc` and two manifests with the SHA-256 of every chunk.

Every batch passes `fetch_profiles.point()` (exact timestamp set, levels, grid cell, units, finite values). Across batches: no missing pressure-level values; surface pressure 948–967 hPa; 08 UTC BLH 79–1094 m; 08 UTC t2m 11.9–31.7 °C. The terrain caveat (cell mean 511 m, tower about 260 m) applies to every day.

`fetch_profiles_arco.py --cache DIR` caches each 3 x 3 cut, so an interrupted fetch resumes where it stopped. A first version of the cache keyed files with `Path.with_suffix`, which collapsed different hours into one file name. It failed loudly on the first read, the cache was deleted, and no batch file was written with it.
