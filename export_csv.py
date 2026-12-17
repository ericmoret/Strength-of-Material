#!/usr/bin/env python3
"""
export_csv.py
─────────────
Fetches the paper's computed values and source tables from the manuscript
Google Spreadsheet and writes:

    data/Strength_Material.csv          (read by StrengthofMaterial.tex)
    data/Young_Modulus.csv
    data/Nearest_Neighbor_Distance.csv
    data/Molar_Volume.csv
    data/Boiling_Temperature.csv
    data/Surface_Energy.csv
    data/Cohesive_Energy.csv
    data/Crystal_Structure.csv

Strength_Material.csv carries every input, every absolute uncertainty and
every derived quantity of the "Strength of Material" worksheet, so that each
row can be recomputed independently of Google Sheets. Values are read
UNFORMATTED (full precision, percentages as fractions), not as displayed.

After writing, the script recomputes σT, γS, Va, the deviations and all
propagated uncertainties from the exported inputs and reports any value that
disagrees with the spreadsheet (see verify_rows()).

Requirements:
    pip install gspread google-auth-oauthlib

Authentication: see DATA_EXPORT.md.
"""

import argparse
import csv
import math
import os
import pickle
from tempfile import NamedTemporaryFile
from typing import Dict, List, Optional, Tuple, Union

import gspread
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from google.oauth2 import service_account

# ── Config ────────────────────────────────────────────────────────────────────
SPREADSHEET_ID = "13H830QYqOlnJA_4lWBY5cUHAxXhsO1aWBLKupElNB6Q"
SHEET_NAME     = "Strength of Material"

DATA_DIR    = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
OUTPUT_PATH = os.path.join(DATA_DIR, "Strength_Material.csv")

# Supporting worksheets → CSV file and the columns to keep (in order).
SUPPORTING_SHEETS = {
    "Young Modulus": ("Young_Modulus.csv",
        ["Atomic_Number", "Symbol", "Name", "E", "E_err", "Source", "Notes"]),
    "Nearest Neighbor Distance": ("Nearest_Neighbor_Distance.csv",
        ["Atomic_Number", "Symbol", "Name", "d", "d_err", "Source", "Notes"]),
    "Molar Volume": ("Molar_Volume.csv",
        ["Atomic_Number", "Symbol", "Name", "Vm", "Vm_err", "Source", "Notes"]),
    "Boiling Temperature": ("Boiling_Temperature.csv",
        ["Atomic_Number", "Symbol", "Name", "Tb", "Tb_err", "Source", "Notes"]),
    "Surface Energy": ("Surface_Energy.csv",
        ["Atomic_Number", "Symbol", "Name", "γS", "γS_err", "Source", "Notes"]),
    "Cohesive Energy": ("Cohesive_Energy.csv",
        ["Atomic_Number", "Symbol", "Name", "Ec", "Ec_err", "Source", "Notes"]),
    "Crystal Structure": ("Crystal_Structure.csv",
        ["Atomic_Number", "Symbol", "Name", "Crystal_Structure", "Source", "Notes"]),
}

# CSV column → worksheet header, in output order.
# Units: E GPa, d pm, Vm cm³/mol, Va nm³, Tb K, Ec kJ/mol, σT GPa, γS J/m².
# "dev." and "dev. err." columns are fractions (0.052 = 5.2 %).
# An empty uncertainty means "not reported by the source", not zero.
COLUMN_MAP = [
    ("Atomic_Number",     "Atomic_Number"),
    ("Name",              "Name"),
    ("Crystal_Structure", "Crystal_Structure"),
    ("Symbol",            "Symbol"),
    ("Modulus/Young",     "Young’s modulus"),
    ("E err.",            "δE"),
    ("d",                 "Atoms_Shortest_Distance"),
    ("d err.",            "δd"),
    ("Vm",                "Vm_recommended_cm3mol"),
    ("Vm err.",           "δVm"),
    ("Va",                "Atomic_Volume best data"),
    ("Boiling_Point",     "Temperature of Boiling"),
    ("Tb err.",           "δTb"),
    ("Ec",                "Cohesive Energy"),
    ("σT pred.",          "σT pred."),
    ("σT pred. err.",     "δσT pred."),
    ("σT exp.",           "σT exp."),
    ("σT exp. err.",      "δσT exp."),
    ("σT dev.",           "σT dev."),
    ("σT dev. err.",      "σT dev. err"),
    ("γS pred.",          "γS pred."),
    ("γS pred. err.",     "δγS pred."),
    ("γS exp.",           "γS exp."),
    ("γS exp. err.",      "δγS exp."),
    ("γS dev.",           "γS dev."),
]
TEXT_COLUMNS   = {"Name", "Crystal_Structure", "Symbol"}
OUTPUT_COLUMNS = [csv_name for csv_name, _ in COLUMN_MAP]

# Physical constants used by the spreadsheet (CODATA 2018, exact).
K_B = 1.380649e-23        # J/K
N_A = 6.02214076e23       # 1/mol
VERIFY_RTOL = 1e-9

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]
TOKEN_FILE     = os.path.expanduser("~/.cache/gspread_token.pkl")
CLIENT_SECRETS = os.path.expanduser("~/.config/gspread/credentials.json")
SERVICE_ACCOUNT_CANDIDATES = [
    os.path.expanduser("~/sa.json"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "sa.json"),
    os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"),
]


# ── Auth ──────────────────────────────────────────────────────────────────────
def get_credentials():
    # Prefer a service-account JSON when one is present; this avoids the browser flow.
    for candidate in SERVICE_ACCOUNT_CANDIDATES:
        if candidate and os.path.exists(candidate):
            return service_account.Credentials.from_service_account_file(candidate, scopes=SCOPES)

    # Otherwise fall back to the cached token or browser-based OAuth.
    creds = None
    if os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, "rb") as f:
            creds = pickle.load(f)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(CLIENT_SECRETS):
                raise FileNotFoundError(
                    "Google OAuth client credentials not found. "
                    "Create ~/.config/gspread/credentials.json from Google Cloud Console, "
                    "or place a service-account JSON at ~/sa.json or ./sa.json."
                )
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRETS, SCOPES)
            creds = flow.run_local_server(port=0)
        os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
        with open(TOKEN_FILE, "wb") as f:
            pickle.dump(creds, f)
    return creds


# ── Cell handling ─────────────────────────────────────────────────────────────
def format_number(value):
    """Full-precision number as plain decimal text (no exponent, no unit)."""
    value = float(value)
    if value.is_integer():
        return str(int(value))
    text = repr(value)
    if "e" in text or "E" in text:
        text = f"{value:.20f}".rstrip("0").rstrip(".")
    return text


def cell_to_text(value, column, sheet_name, sheet_row, numeric):
    """Convert an UNFORMATTED cell to CSV text. Blank/FALSE → ''."""
    if value is None or value == "" or value is False:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return format_number(value)
    text = str(value).strip()
    if text.startswith("#"):
        raise ValueError(
            f"Spreadsheet error {text!r} in {sheet_name!r}, row {sheet_row}, "
            f"column {column!r}. Fix the sheet before exporting."
        )
    if numeric:
        try:
            return format_number(text.replace(",", ""))
        except ValueError:
            raise ValueError(
                f"Expected a number in {sheet_name!r}, row {sheet_row}, "
                f"column {column!r}; got {text!r}."
            ) from None
    return text


def find_header_row(rows, required_columns, sheet_name):
    for index, row in enumerate(rows):
        if set(required_columns).issubset({str(cell).strip() for cell in row}):
            return index
    raise RuntimeError(
        f"Could not find header row with {', '.join(sorted(required_columns))} "
        f"in worksheet {sheet_name!r}."
    )


def get_unformatted(worksheet):
    return worksheet.get_all_values(value_render_option="UNFORMATTED_VALUE")


# ── Paper table ───────────────────────────────────────────────────────────────
def build_strength_rows(rows):
    sources = [source for _, source in COLUMN_MAP]
    header_index = find_header_row(rows, {"Symbol", "σT pred.", "σT exp."}, SHEET_NAME)
    header = [str(cell).strip() for cell in rows[header_index]]
    column_indices = {name: index for index, name in enumerate(header)}

    missing = [source for source in sources if source not in column_indices]
    if missing:
        raise RuntimeError(
            f"Missing columns in worksheet {SHEET_NAME!r}: {', '.join(missing)}."
        )

    result = []
    for sheet_row, row in enumerate(rows[header_index + 1:], start=header_index + 2):
        def raw(column):
            index = column_indices[column]
            return row[index] if index < len(row) else ""

        if not str(raw("Symbol")).strip():
            continue
        record = {
            csv_name: cell_to_text(raw(source), source, SHEET_NAME, sheet_row,
                                   numeric=csv_name not in TEXT_COLUMNS)
            for csv_name, source in COLUMN_MAP
        }
        if not record["σT pred."]:
            continue
        result.append(record)
    return result


# ── Supporting tables ─────────────────────────────────────────────────────────
def select_source_columns(rows, sheet_name, columns):
    header_index = find_header_row(rows, set(columns), sheet_name)
    header = [str(cell).strip() for cell in rows[header_index]]
    column_indices = {name: index for index, name in enumerate(header)}
    # Atomic_Number, plus value and *_err when the table has an uncertainty
    # column (Crystal Structure has a text value and no uncertainty).
    numeric = {columns[0]}
    if columns[4].endswith("_err"):
        numeric |= {columns[3], columns[4]}
    selected_rows = [columns]
    for sheet_row, row in enumerate(rows[header_index + 1:], start=header_index + 2):
        cells = [row[column_indices[name]] if column_indices[name] < len(row) else ""
                 for name in columns]
        if not any(str(cell).strip() for cell in cells):
            continue
        selected_rows.append([
            cell_to_text(cell, name, sheet_name, sheet_row, numeric=name in numeric)
            for name, cell in zip(columns, cells)
        ])
    return selected_rows


# ── Independent recomputation ─────────────────────────────────────────────────
def _num(record, column):
    value = record.get(column, "")
    return float(value) if value != "" else None


def _rel(record, value_col, err_col):
    """Relative uncertainty; a missing uncertainty contributes 0."""
    value, err = _num(record, value_col), _num(record, err_col)
    return err / value if (value and err) else 0.0


def recompute(record):
    """Recompute every derived column from the exported inputs.

    σT pred = √(2 kB Tb E / Va)              (Eq. 1)
    σT exp  = √(E γS / d)                    (Eq. 3, Griffith-Orowan)
    γS pred = 2 kB Tb d / Va                 (Eq. 2)
    Uncertainties: relative errors added in quadrature,
      δσT pred/σT = ½√(rTb² + rE² + rVm²)
      δσT exp/σT  = ½√(rγS² + rE² + rd²)
      δ(dev)      = (σT pred/σT exp)·½√(rTb² + rd² + rVm² + rγS²)   (E cancels)
      δγS pred/γS = √(rTb² + rd² + rVm²)                           (E cancels)
    """
    E, d, Vm, Tb = (_num(record, c) for c in ("Modulus/Young", "d", "Vm", "Boiling_Point"))
    g_exp = _num(record, "γS exp.")
    rE  = _rel(record, "Modulus/Young", "E err.")
    rd  = _rel(record, "d", "d err.")
    rVm = _rel(record, "Vm", "Vm err.")
    rTb = _rel(record, "Boiling_Point", "Tb err.")
    rG  = _rel(record, "γS exp.", "γS exp. err.")

    out = {}
    if Vm:
        out["Va"] = Vm / N_A * 1e21                                   # nm³
    if Tb and E and Vm:
        Va_m3 = Vm * 1e-6 / N_A
        s_pred = math.sqrt(2 * K_B * Tb * E * 1e9 / Va_m3) / 1e9      # GPa
        out["σT pred."] = s_pred
        out["σT pred. err."] = s_pred / 2 * math.sqrt(rTb**2 + rE**2 + rVm**2)
        if d:
            g_pred = 2 * K_B * Tb * d * 1e-12 / Va_m3                 # J/m²
            out["γS pred."] = g_pred
            out["γS pred. err."] = g_pred * math.sqrt(rTb**2 + rd**2 + rVm**2)
    if E and g_exp and d:
        s_exp = math.sqrt(E * 1e9 * g_exp / (d * 1e-12)) / 1e9
        out["σT exp."] = s_exp
        out["σT exp. err."] = s_exp / 2 * math.sqrt(rG**2 + rE**2 + rd**2)
        if "σT pred." in out:
            ratio = out["σT pred."] / s_exp
            out["σT dev."] = abs(ratio - 1)
            out["σT dev. err."] = ratio / 2 * math.sqrt(rTb**2 + rd**2 + rVm**2 + rG**2)
        if "γS pred." in out:
            out["γS dev."] = abs(out["γS pred."] - g_exp) / g_exp
    return out


def verify_rows(records, rtol=VERIFY_RTOL):
    """Compare exported derived values with an independent recomputation.

    A blank exported value is accepted when the recomputed value is 0
    (the sheet blanks zero uncertainties)."""
    problems = []
    for record in records:
        for column, expected in recompute(record).items():
            exported = _num(record, column)
            if exported is None:
                if expected != 0:
                    problems.append((record["Symbol"], column, "", expected))
                continue
            if not math.isclose(exported, expected, rel_tol=rtol, abs_tol=1e-12):
                problems.append((record["Symbol"], column, exported, expected))
    return problems


# ── Main ──────────────────────────────────────────────────────────────────────
CsvRows = Union[List[Dict[str, str]], List[List[str]]]
CsvOutput = Tuple[CsvRows, str, Optional[List[str]]]


def write_atomically(outputs):
    """outputs: {final_path: (rows_or_dicts, encoding, fieldnames_or_None)}"""
    os.makedirs(DATA_DIR, exist_ok=True)
    temps = {}
    try:
        for path, (rows, encoding, fieldnames) in outputs.items():
            with NamedTemporaryFile("w", newline="", encoding=encoding,
                                    dir=DATA_DIR, delete=False) as f:
                temps[path] = f.name
                if fieldnames:
                    writer = csv.DictWriter(f, fieldnames=fieldnames)
                    writer.writeheader()
                    writer.writerows(rows)
                else:
                    csv.writer(f).writerows(rows)
        for path, temp in temps.items():
            os.replace(temp, path)
    finally:
        for temp in temps.values():
            if os.path.exists(temp):
                os.remove(temp)


def report(out_rows):
    problems = verify_rows(out_rows)
    if problems:
        print(f"\n✗  {len(problems)} value(s) differ from the independent recomputation:")
        for symbol, column, exported, expected in problems:
            print(f"   {symbol:3s} {column:15s} sheet={exported!s:>22}  recomputed={expected:.12g}")
    else:
        print("✓  All derived values and uncertainties match an independent recomputation.")

    def pm(value, err):
        return f"{float(value):6.2f} ± {float(err):5.2f}" if err else f"{float(value):6.2f}        "

    for r in out_rows:
        if r["σT exp."]:
            dev_err = f" ± {100 * float(r['σT dev. err.']):4.1f}%" if r["σT dev. err."] else ""
            print(f"   {r['Symbol']:3s}  σT pred={pm(r['σT pred.'], r['σT pred. err.'])}"
                  f"  σT exp={pm(r['σT exp.'], r['σT exp. err.'])}"
                  f"  dev={100 * float(r['σT dev.']):5.1f}%{dev_err}")
    return problems


def main():
    parser = argparse.ArgumentParser(
        description="Export the manuscript spreadsheet and supporting worksheets to CSV files.",
        epilog=(
            "Requires network access and read permission for the configured Google spreadsheet. "
            "See DATA_EXPORT.md for authentication setup."
        ),
    )
    parser.parse_args()

    gc = gspread.authorize(get_credentials())
    spreadsheet = gc.open_by_key(SPREADSHEET_ID)

    out_rows = build_strength_rows(get_unformatted(spreadsheet.worksheet(SHEET_NAME)))

    supporting = {}
    for sheet_name, (filename, columns) in SUPPORTING_SHEETS.items():
        rows = get_unformatted(spreadsheet.worksheet(sheet_name))
        supporting[filename] = select_source_columns(rows, sheet_name, columns)

    outputs: Dict[str, CsvOutput] = {
        OUTPUT_PATH: (out_rows, "utf-8", OUTPUT_COLUMNS)
    }
    for filename, rows in supporting.items():
        outputs[os.path.join(DATA_DIR, filename)] = (rows, "utf-8-sig", None)
    write_atomically(outputs)

    has_st = sum(1 for r in out_rows if r["σT pred."] and r["σT exp."])
    print(f"✓  Wrote {len(out_rows)} elements ({has_st} with σT exp.) → {OUTPUT_PATH}")
    for filename, rows in supporting.items():
        print(f"✓  Wrote {len(rows) - 1} rows → {os.path.join(DATA_DIR, filename)}")

    return 1 if report(out_rows) else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except FileNotFoundError as exc:
        print(f"\nERROR: {exc}\n")
        raise SystemExit(1)
