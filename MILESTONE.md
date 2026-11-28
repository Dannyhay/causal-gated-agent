# Frozen protocol and event preflight

Current specification supersedes the site choice in the historical review notes. The preregistered primary site is ES-LM1 (+N). The secondary footprint is ES-LM2 (+N+P). Compartments below 30 cm remain unmeasured. Any use of the 10–30 cm channels as a proxy for deeper roots needs an explicit mapping and a sensitivity test.

The protocol snapshot is Git commit cde9654a6e0861ae36cc59f4ab93c07e89f36301. It followed earlier ES-LM2 observation audits and preceded the paired flux audit and all event simulations. Benchmark questions are written; agent performance has yet to be scored. Restore the committed files with git clone benchmark/protocol.bundle protocol-snapshot.

## Results

All 17 primary-site mornings have the six required shallow readings. Zero have six measured readings at any of 10, 20 or 30 cm. A model run holding a prescribed deep state fixed while perturbing only 5 cm would answer a distinct shallow-soil question. The original ES-LM1 question triggers a data limitation for every morning.

ES-LM2 qualifies on measured profile and historical reference for July 13–17. The July 12 afternoon has measured paired fluxes but lacks a complete ES-LM2 morning profile. For the observational comparison, six July afternoons and three June afternoons meet the common-slot rule. The files report LM1 minus LM2 and preserve daily sign variations. These are footprint contrasts; nutrient treatment, vegetation, surface properties and measurement differences may all contribute.

## Reproduce

From this directory, using Python with pandas, numpy, xarray, a NetCDF backend and cdsapi:

    python paired_towers.py /path/to/fluxnet-2025/archives results
    python fetch_profiles.py profiles
    python check_eligibility.py results/morning_soil.csv profiles results/eligibility.csv

The retrieval requests 06–09 UTC at 13 pressure levels over the nearest Majadas grid cell and its neighbours. The July request is first, the June request second. A live attempt failed at DNS resolution from the analysis environment. The browser download page required login. No remote job ID or retrieved profile was obtained.

The next eligible July pair is ES-LM2 on July 13, conditional on obtaining the profile, constructing the daytime control and documenting site parameters. The primary ES-LM1 profile perturbation remains underdetermined independently of profile access. Release no numeric warming estimate until the verified site run exists. A reported effect would be conditional on daily atmospheric initialization and would omit interday atmospheric heat carry-over.

## Sources

- Copernicus ERA5 pressure-level data, DOI 10.24381/cds.bd0915c6.
- AEMET June 2022 national event dates, 12–18 June. https://www.aemet.es/documentos/es/conocermas/recursos_en_linea/publicaciones_y_estudios/publicaciones/Informes_estado_clima/IECLI_2022_baja_res.pdf
- AEMET Extremadura July 2022 regional event dates, 8–17 July. https://www.aemet.es/documentos/es/serviciosclimaticos/vigilancia_clima/resumenes_climat/ccaa/extremadura/avance_climat_ext_jul_2022.pdf
