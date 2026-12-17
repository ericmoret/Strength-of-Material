# Strength of Material

This project contains the LaTeX source and data for a paper on estimating the
theoretical strength of solids from their boiling points.

Read the [compiled paper](./StrengthofMaterial.pdf).

## Build the paper

Install a TeX distribution with XeLaTeX, `latexmk`, and the packages used by
the source, then run this command from the project directory:

```sh
latexmk -xelatex -interaction=nonstopmode -halt-on-error StrengthofMaterial.tex
```

The build reads `data/Strength_Material.csv`. No Google account or
network access is needed to compile the paper when this CSV is present.

## Project files

- `StrengthofMaterial.tex` — paper source.
- `data/Strength_Material.csv` — every input, uncertainty and derived value
  used by the paper (25 columns, see `DATA_EXPORT.md`), limited to elements
  with predicted strength.
- `data/Young_Modulus.csv`, `data/Nearest_Neighbor_Distance.csv`,
  `data/Molar_Volume.csv`, `data/Boiling_Temperature.csv`,
  `data/Surface_Energy.csv`, `data/Cohesive_Energy.csv`,
  `data/Crystal_Structure.csv` — selected values with uncertainty, source, and
  notes.
- `export_csv.py` — regenerates these eight CSV files from the configured Google
  spreadsheet and checks every derived value against an independent
  recomputation.
- [`DATA_EXPORT.md`](./DATA_EXPORT.md) — export setup, authentication, and
  credential-safety instructions.

Running `export_csv.py` overwrites the CSV files. Review the generated data
before replacing the committed snapshots. Never commit service-account keys,
OAuth credentials, or cached authentication tokens.
