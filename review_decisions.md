# Crosscheck decisions • 27 November 2026

## Question and site

What change in daytime air temperature and turbulent fluxes does CLASS simulate on 13–17 July at the N+P footprint when its morning soil state is replaced by the local seasonal reference, with atmospheric initialization and forcing fixed within each pair? The inference covers five observed afternoons. Duration, onset, nutrient-treatment effects and the contribution of antecedent land feedback to the initial atmospheric profile are distinct questions.

The regional window follows [AEMET's July bulletin](https://www.aemet.es/documentos/es/serviciosclimaticos/vigilancia_clima/resumenes_climat/ccaa/extremadura/avance_climat_ext_jul_2022.pdf). Site treatment identities follow the [Majadas experiment paper](https://doi.org/10.1029/2020JG006005). A neighbouring footprint can supply regional temperature context. Its flux and soil measurements belong to a separate experiment. The local ES-LMa archive begins in 2020, so it will need a longer reference for the same event protocol.

## Verification design

- G1 checks numerical and interface integrity. Report tower energy closure on matched daylight observations before applying any correction. Score recall by fault class, with one denominator per set of injected faults.
- G2 checks each integrated state against the implemented tendency and timestep. In the pinned CLASS core, wg includes soil evaporation and force–restore exchange, Wl has a separate tendency, and w2 stays prescribed. Whole-column storage minus integrated total evapotranspiration would spuriously flag valid trajectories. An independent reconstruction from state and flux components is preferable to simply rereading the tendency exported by the solver.
- G3 uses variable-specific bounds with units. The original plan's [0,1] range for temperature is a typo. EF can also fall outside [0,1] during advection or sign changes. Evaluate only in a prespecified daylight flux regime and preserve excluded counts.
- G6 examines perturbations by model layer. Convert percent to volume fraction by dividing by 100. Require the documented sensor uncertainty, reference sampling uncertainty, hydraulic bounds and an explicit parameterization of the unmeasured deep soil before adjudicating. Absolute probe accuracy alone does not establish uncertainty in a same-probe anomaly.
- G7 evaluates conditional response structure under daily initialization. Compare model and observations on the same time grid, covariates, height and daylight regime. Prevent cross-gap and overnight derivatives. Report drift coefficient, covariance ratio and signed flow with dependence-aware uncertainty. Compensating sign reversals cannot pass the mechanism check. Insufficient precision gives an inconclusive verdict. Determine data requirements by recovery and power tests rather than assuming a fixed number of summers.
- G8 varies field capacity, wilting point and unobserved deep storage over independently supported bounds with consistent soil textures. Report sign stability and effect spread separately. Neither site has a preassigned answer/refusal label.
- slimcol has an optional third store, root fractions and deep uptake. A full-by-default initial deep store can make summer cooling sensitive to an assumed initial condition. Site-specific depth, capacity, uptake fractions and spin-up are prerequisites for a comparative experiment.

## Remaining before the first site simulation

Freeze numerical decision thresholds, uncertainty sources, the daylight and height comparison operator, and benchmark questions before running the event. Obtain event-year atmospheric profiles. No outcome labels, sensor specifications, soil hydraulic parameter ranges or model effects have been inferred from the tower coverage check.

## Replay

    python majadas_coverage.py /path/to/archives/*ES-LM*.zip

The included JSON records whole days with zero measured TA, partial days below the daily completeness threshold, and measured counts for the first five regional event days. The records establish missing observations. Their cause requires a station log.
