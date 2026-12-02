"""Extract Portland, ME long-term rental registration PDFs (license years 2021-2025)
into one unit-by-year table, with per-row provenance back to the PDF page/row.

Usage: python -I extract_rents.py <Portland_Rent_Records dir>
"""
import csv, hashlib, json, re, sys
from collections import Counter
from datetime import date
from pathlib import Path

import pdfplumber

ROOT = Path(sys.argv[1])
PDF_DIR = ROOT / "city_rental_registration"
OUT_DIR = ROOT / "combined"
OUT_DIR.mkdir(exist_ok=True)

CITY_PAGE = "https://www.portlandmaine.gov/rent-history"
ASSETS = {
    2025: "a3e42e99-933d-461b-b4f9-21e9637fb0a2",
    2024: "9b23d3d2-c7dc-4528-a1b6-3d5a39374506",
    2023: "3c217f0a-ce9f-4d64-8859-08753cfdea2c",
    2022: "84357a3e-516b-4419-a129-7cb817bad1d1",
    2021: "4f72815f-4fcb-4e60-bb53-9428db92e105",
}

# Position in the PDF table -> standardized column name (22 columns in every year)
COLS = [
    "pdf_license_year_col", "license_number", "address", "parcel_id", "units_in_building",
    "unit_number", "base_rent", "previous_rent", "a_allowable_increase", "tax_rate_increase",
    "b_new_tenancy_increase", "c_banked_rent_used", "d_rent_board_increase", "total_increase",
    "current_rent", "banked_rent_remaining", "security_deposit", "other_payments",
    "bedrooms", "bathrooms", "kitchen_included", "exemption_status",
]
PROPERTY_COLS = ["license_number", "address", "parcel_id", "units_in_building"]
MONEY_COLS = COLS[6:18]

# Header text (as printed in the PDF) -> standardized column. Layouts differ by year:
# 2024 has no "Tax Rate" column; 2025 drops the "License Year" column after page 1.
HEADER_PATTERNS = [
    (r"^license year", "pdf_license_year_col"), (r"^license number", "license_number"),
    (r"^address", "address"), (r"^parcel", "parcel_id"), (r"^units$", "units_in_building"),
    (r"^unit #", "unit_number"), (r"^base rent", "base_rent"), (r"^previous rent", "previous_rent"),
    (r"^a\) allowable", "a_allowable_increase"), (r"^tax rate", "tax_rate_increase"),
    (r"^b\) 5%", "b_new_tenancy_increase"), (r"^c\) banked", "c_banked_rent_used"),
    (r"^d\) rent board", "d_rent_board_increase"), (r"^total increase", "total_increase"),
    (r"^current rent", "current_rent"), (r"^banked rent remaining", "banked_rent_remaining"),
    (r"^current (sec|security)", "security_deposit"), (r"^other payments", "other_payments"),
    (r"(bed ?rms|bedrooms)", "bedrooms"), (r"(bth ?rms|bathrooms)", "bathrooms"),
    (r"^(kit inc|kitchen)", "kitchen_included"), (r"^(unit desc|exemption)", "exemption_status"),
]


def map_header(cells):
    out = []
    for c in cells:
        name = next((n for pat, n in HEADER_PATTERNS if c and re.search(pat, c, re.I)), None)
        if name is None:
            raise ValueError(f"unrecognized header cell {c!r}")
        out.append(name)
    return out


def layout_for(n, layout):
    """Pick the column layout for a header-less row of n cells, given the year's header layout."""
    if n == len(layout):
        return layout
    trimmed = [c for c in layout if c != "pdf_license_year_col"]
    if n == len(trimmed):
        return trimmed
    units_only = trimmed[trimmed.index("unit_number"):]  # page where all property cells were blank
    if n == len(units_only):
        return units_only
    return None


def clean(s):
    return None if s is None else re.sub(r"\s+", " ", s).strip()


def money(s):
    if s in (None, ""):
        return None, False
    t = s.replace("$", "").replace(",", "").strip()
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()")
    try:
        v = float(t)
        return (-v if neg else v), False
    except ValueError:
        return None, True


def number(s):
    if s in (None, ""):
        return None, False
    try:
        return float(s), False
    except ValueError:
        return None, True


LICENSE_START = re.compile(r"^(LTR-\d{6}-|\d{8}$)")


def num_or_none(s):
    try:
        return int(s)
    except (TypeError, ValueError):
        return s


def sha256(p):
    h = hashlib.sha256()
    h.update(p.read_bytes())
    return h.hexdigest()


rows, headers, qc = [], [], []
today = date.today().isoformat()

for year in sorted(ASSETS):
    pdf_path = PDF_DIR / f"Portland_LongTermRentalRegistration_{year}.pdf"
    digest = sha256(pdf_path)
    asset_url = f"https://content.civicplus.com/api/assets/{ASSETS[year]}"
    carry = None  # current property: dict filled from PDF words; carries across page breaks
    header_seen = None
    layout = None
    prop_x = {}  # x-range of each property column on the page (constant within a file)
    year_rows = []  # (out, carry) pairs; property fields are filled in once the year is done
    with pdfplumber.open(pdf_path) as pdf:
        for pno, page in enumerate(pdf.pages, start=1):
            words = page.extract_words()
            used = set()
            for tno, tbl in enumerate(page.find_tables(), start=1):
                trows, ttext = tbl.rows, tbl.extract()
                pre_layout = layout
                for i, raw in enumerate(ttext):
                    if any(c and re.match(r"license number", clean(c), re.I) for c in raw):
                        pre_layout = map_header([clean(c) for c in raw])
                    lay = layout_for(len(raw), pre_layout) if pre_layout else None
                    if lay and all(c in lay for c in PROPERTY_COLS):
                        for c in PROPERTY_COLS:
                            bb = trows[i].cells[lay.index(c)]
                            if bb:
                                prop_x[c] = (bb[0], bb[2])
                for rno, raw in enumerate(ttext, start=1):
                    cells = [clean(c) for c in raw]
                    # Row height from its rightmost cell: property cells are merged down across a building's
                    # units, so the row's own bbox can overlap the rows below it.
                    last = [c for c in trows[rno - 1].cells if c][-1]
                    rtop, rbot = last[1], last[3]
                    # Property details read from word positions: the table-cell reading drops them for some
                    # buildings (merged cells), which would attach those units to the building above.
                    wf = {}
                    for c, (x0, x1) in prop_x.items():
                        ws = [w for w in words if rtop - 1 <= w["top"] < rbot - 1 and w["x0"] >= x0 - 1 and w["x1"] <= x1 + 1]
                        used.update(id(w) for w in ws)
                        wf[c] = " ".join(w["text"] for w in sorted(ws, key=lambda w: (round(w["top"]), w["x0"])))
                    src = dict(license_year=year, source_pdf_page=pno, source_table_on_page=tno,
                               source_row_in_table=rno)
                    if any(c and re.match(r"license number", c, re.I) for c in cells):
                        layout = map_header(cells)
                        labels = dict(zip(layout, cells))
                        if header_seen != labels:
                            headers.append({"license_year": year, "first_seen_pdf_page": pno,
                                            "n_columns": len(cells), **labels})
                            header_seen = labels
                        continue
                    if all(c in (None, "") for c in cells):
                        qc.append({**src, "issue": "blank row skipped", "raw": json.dumps(cells)})
                        continue
                    row_layout = layout_for(len(cells), layout)
                    if row_layout is None:
                        qc.append({**src, "issue": f"unexpected column count {len(cells)}", "raw": json.dumps(cells)})
                        continue
                    rec = {c: None for c in COLS}
                    rec.update(zip(row_layout, cells))
                    cell_license = rec["license_number"]
                    inherited = True
                    if LICENSE_START.match(wf.get("license_number", "")):
                        carry = {c: [wf[c]] if wf.get(c) else [] for c in PROPERTY_COLS}
                        carry["_from"] = f"p{pno}/t{tno}/r{rno}"
                        inherited = False
                    elif carry:
                        for c in PROPERTY_COLS:  # text that wrapped onto this row belongs to the open property
                            if wf.get(c):
                                carry[c].append(wf[c])
                    else:
                        qc.append({**src, "issue": "unit row before any property row", "raw": json.dumps(cells)})
                    if cell_license and inherited:
                        qc.append({**src, "issue": "table cell has a license number but no license word starts here",
                                   "raw": json.dumps(cells)})

                    flags = []
                    out = {
                        "record_id": f"LY{year}-p{pno:03d}-t{tno}-r{rno:02d}",
                        "license_year": year,
                    }
                    for c in COLS[1:6]:
                        out[c] = rec[c]
                    for c in MONEY_COLS:
                        out[c], bad = money(rec[c])
                        if bad:
                            flags.append(f"unparsed {c}={rec[c]!r}")
                    for c in ("bedrooms", "bathrooms"):
                        out[c], bad = number(rec[c])
                        if bad:
                            flags.append(f"unparsed {c}={rec[c]!r}")
                    kit = (rec["kitchen_included"] or "").upper()
                    out["kitchen_included"] = {"TRUE": True, "FALSE": False}.get(kit)
                    out["exemption_status"] = rec["exemption_status"]
                    # header labels tell you what dates "previous"/"current" refer to in this file
                    out["previous_rent_label_in_pdf"] = header_seen.get("previous_rent")
                    out["current_rent_label_in_pdf"] = header_seen.get("current_rent")
                    out["columns_not_in_this_pdf"] = ", ".join(c for c in COLS[1:] if c not in layout)

                    # How the landlord-reported total relates to its parts (reported values, not recomputed)
                    v = lambda c: out[c] or 0.0
                    abcd = sum(v(c) for c in ("a_allowable_increase", "b_new_tenancy_increase",
                                              "c_banked_rent_used", "d_rent_board_increase"))
                    tot = out["total_increase"]
                    if tot is None:
                        out["total_increase_reconciles_as"] = "no total reported"
                    elif abs(abcd - tot) <= 0.02:
                        out["total_increase_reconciles_as"] = "a+b+c+d"
                    elif abs(abcd + v("tax_rate_increase") - tot) <= 0.02:
                        out["total_increase_reconciles_as"] = "a+b+c+d+tax rate"
                    elif abs(v("current_rent") - v("previous_rent") - tot) <= 0.02:
                        out["total_increase_reconciles_as"] = "current - previous rent"
                    else:
                        out["total_increase_reconciles_as"] = "none of these"
                    if not out["unit_number"]:
                        flags.append("no unit number reported")
                    if all((out[c] or 0) == 0 for c in ("previous_rent", "current_rent")):
                        flags.append("no rent reported (all $0/blank)")

                    out.update({
                        "property_fields_carried_down": inherited,
                        "property_fields_from_pdf_row": carry["_from"] if carry else None,
                        "property_text_in_table_cells": " | ".join(rec[c] or "" for c in PROPERTY_COLS),
                        "qc_flags": "; ".join(flags),
                        "source_file": f"city_rental_registration/{pdf_path.name}",
                        "source_pdf_page": pno,
                        "source_table_on_page": tno,
                        "source_row_in_table": rno,
                        "source_cells_mapped_to": ", ".join(row_layout),
                        "source_raw_cells": " | ".join("" if c is None else c for c in cells),
                        "source_download_url": asset_url,
                        "source_landing_page": CITY_PAGE,
                        "source_file_sha256": digest,
                        "extracted_on": today,
                    })
                    year_rows.append((out, carry))
            for w in words:  # a license number printed in the property column but not tied to any row
                lx = prop_x.get("license_number")
                if lx and id(w) not in used and w["x0"] >= lx[0] - 1 and w["x1"] <= lx[1] + 1 and LICENSE_START.match(w["text"]):
                    qc.append({"license_year": year, "source_pdf_page": pno, "issue": "license word not assigned to a row",
                               "raw": w["text"]})
    for out, cp in year_rows:
        for c in PROPERTY_COLS:
            out[c] = clean(" ".join(cp[c])) if cp else None
        out["units_in_building"] = num_or_none(out["units_in_building"])
        if out["license_number"]:  # "LTR-005997- 2024" is one license number wrapped onto two lines
            out["license_number"] = re.sub(r"^(LTR-\d{6}-) (\d{4})$", r"\1\2", out["license_number"])
        rows.append(out)
    print(year, sum(r["license_year"] == year for r in rows), "unit rows", file=sys.stderr)

# Flag buildings where the PDF lists far more unit rows than the building declares
n_rows = Counter((r["license_year"], r["property_fields_from_pdf_row"]) for r in rows)
for r in rows:
    n, decl = n_rows[(r["license_year"], r["property_fields_from_pdf_row"])], r["units_in_building"]
    if isinstance(decl, int) and n > max(2 * decl, decl + 5):
        r["qc_flags"] = "; ".join(filter(None, [r["qc_flags"], f"PDF lists {n} unit rows for a building declaring {decl} units"]))
    if not r["address"]:
        r["qc_flags"] = "; ".join(filter(None, [r["qc_flags"], "no address in PDF"]))

# Link the same unit across years where possible (license # + parcel + unit # as written)
for r in rows:
    r["unit_match_key"] = "|".join(str(r[c] or "").upper() for c in ("license_number", "parcel_id", "unit_number"))

fields = list(rows[0].keys())
fields.insert(1, fields.pop(fields.index("unit_match_key")))
with open(OUT_DIR / "portland_rent_registration_2021_2025.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=fields)
    w.writeheader()
    w.writerows(rows)

json.dump({"fields": fields, "headers": headers, "qc": qc}, open(OUT_DIR / "_extract_meta.json", "w"), indent=1)
print(len(rows), "rows;", len(qc), "qc items;", len(headers), "distinct header layouts", file=sys.stderr)
