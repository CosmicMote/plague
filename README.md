# Plague — outbreak simulator

A browser-based toy model of how a pathogen spreads through the continental United States and
which public-health interventions slow it. **Toy model with illustrative parameters; not a
forecast.** See `SPEC.md` for the full specification.

_This README is completed in Phase 6._

## Data

`make data` downloads the source data and rebuilds `data/bundle/` (committed). See
`docs/data.md`. One file (FAA CY2019 enplanements) must be downloaded manually; `make data`
prints the URL and where to save it.
