# Raw data CSV export

`StrengthofMaterial.tex` reads `data/Strength_Material.csv`. Run
[`export_csv.py`](./export_csv.py) to regenerate that CSV from the
`Strength of Material` worksheet and export the seven source worksheets:

- `Young Modulus` → `data/Young_Modulus.csv`
- `Nearest Neighbor Distance` → `data/Nearest_Neighbor_Distance.csv`
- `Molar Volume` → `data/Molar_Volume.csv`
- `Boiling Temperature` → `data/Boiling_Temperature.csv`
- `Surface Energy` → `data/Surface_Energy.csv`
- `Cohesive Energy` → `data/Cohesive_Energy.csv` (Kittel Ch. 3 Table 1, Brewer)
- `Crystal Structure` → `data/Crystal_Structure.csv` (Kittel Ch. 1 Table 3)

Values are read unformatted (full precision, percentages as fractions), so
display units and rounding in the sheet do not affect the export. A cell that
shows a spreadsheet error (`#REF!`, `#ERROR!`, …) stops the export.

`Strength_Material.csv` contains every input, absolute uncertainty and derived
value needed to recompute each row without the spreadsheet:

| Column | Meaning | Unit |
|---|---|---|
| `Atomic_Number`, `Name`, `Crystal_Structure`, `Symbol` | identification | |
| `Modulus/Young`, `E err.` | E and its uncertainty | GPa |
| `d`, `d err.` | nearest-neighbor distance | pm |
| `Vm`, `Vm err.` | molar volume | cm³/mol |
| `Va` | atomic volume, Vm/N_A | nm³ |
| `Boiling_Point`, `Tb err.` | boiling temperature | K |
| `Ec` | cohesive energy (0 K) | kJ/mol |
| `σT pred.`, `σT pred. err.` | Eq. 1 and its propagated uncertainty | GPa |
| `σT exp.`, `σT exp. err.` | Griffith-Orowan reference and its uncertainty | GPa |
| `σT dev.`, `σT dev. err.` | \|pred − exp\|/exp and its uncertainty | fraction |
| `γS pred.`, `γS pred. err.` | Eq. 2 and its uncertainty | J/m² |
| `γS exp.`, `γS exp. err.` | experimental surface energy | J/m² |
| `γS dev.` | \|pred − exp\|/exp | fraction |

An empty uncertainty means the source states none; it counts as zero in the
propagation, so propagated uncertainties are lower bounds. The file includes
only rows with a non-empty `σT pred.`.

After writing, the exporter recomputes every derived column from the exported
inputs (constants: k_B = 1.380649e-23 J/K, N_A = 6.02214076e23 /mol) and
prints any value that differs from the spreadsheet by more than 1e-9
(relative), followed by a σT summary with uncertainties. It exits with
status 1 when a mismatch is found.

Each reference CSV contains `Atomic_Number`, `Symbol`, `Name`, the selected
value (`E`, `d`, `Vm`, `Tb`, `γS`, or `Ec`), its uncertainty (`*_err`, empty when not
stated), `Source`, and `Notes`. Alternative values that were considered but
not selected remain in the spreadsheet and are not copied into these files.

The CSV is also a build input, so it can be used to compile the paper without
running the export script or connecting to Google Sheets.

## Requirements

- Python 3
- The Python packages `gspread` and `google-auth-oauthlib`
- Network access and permission to read the configured Google spreadsheet

Install the packages with:

```sh
python3 -m pip install gspread google-auth-oauthlib
```

## Google Cloud setup

Follow Google's maintained instructions for [creating a service
account](https://cloud.google.com/iam/docs/service-accounts-create) and
[creating a service-account JSON key](https://cloud.google.com/iam/docs/keys-create-delete).
The key is downloaded from Google Cloud; do not write the JSON file by hand.
Also enable the [Google Sheets API](https://console.cloud.google.com/apis/library/sheets.googleapis.com)
and [Google Drive API](https://console.cloud.google.com/apis/library/drive.googleapis.com)
in the Cloud project.

A service account is a separate identity, not your personal Google account.
For this script, give it access by [sharing the spreadsheet](https://support.google.com/drive/answer/2494822?hl=en)
with the service account's `client_email` address as a **Viewer**. No broad
project role is needed for reading a spreadsheet shared with that account.

Store its JSON key outside the project folder. The script checks `~/sa.json`
first. On macOS, protect a key stored there with:

```sh
chmod 600 "$HOME/sa.json"
```

If you use another path, set `GOOGLE_APPLICATION_CREDENTIALS` as described
below. Never commit or share the key; it contains a private credential. If key
creation is blocked by your organization, use the interactive OAuth flow below
or ask your administrator for an approved alternative.

## Authentication and key safety

The script looks for a service-account JSON file in this order:

1. `~/sa.json`
2. `sa.json` beside `export_csv.py`
3. The path in `GOOGLE_APPLICATION_CREDENTIALS`

An earlier file in this list takes precedence over later ones. If using the
environment-variable option, make sure neither of the first two paths contains
a different key. For example:

```sh
export GOOGLE_APPLICATION_CREDENTIALS="$HOME/.config/strength-material/sa.json"
```

If none is present, it uses the cached OAuth token at
`~/.cache/gspread_token.pkl`. If there is no valid token, it starts the browser
sign-in flow using OAuth client credentials at
`~/.config/gspread/credentials.json`. The requested spreadsheet and Drive
scopes are read-only.

Treat the service-account JSON as a password: it contains a private key. Do not
commit it, email it, paste it into chat, or store it in a shared project folder.
Do not add OAuth client credentials or cached tokens to version control either.
If a key is exposed, delete/revoke it in Google Cloud and create a replacement.
If your organization prevents creating service-account keys, use the
interactive OAuth option above or ask your administrator about an approved
alternative.

## Export

From the project directory, run:

```sh
python3 export_csv.py
```

The script prints the number of exported rows and rows with strength data, then
prints a short strength-data summary. It writes all five output files only
after it has read and validated the required worksheets and converted the
paper's computed values. Rows without an element symbol are skipped, and
spreadsheet formula errors in numeric cells are exported as blank values.

Review all five generated CSVs before committing them. Running the script
replaces the existing files; it does not create backups.
