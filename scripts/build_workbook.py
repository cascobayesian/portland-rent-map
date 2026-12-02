"""Build combined/portland_rent_records_2021_2025.xlsx from the extracted CSV, the
extraction metadata, and the Portland Tenants Union audit workbook.

Usage: python -I build_workbook.py <Portland_Rent_Records dir>
"""
import csv, hashlib, json, sys
from collections import Counter
from datetime import date
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(sys.argv[1])
COMB = ROOT / "combined"
CSV = COMB / "portland_rent_registration_2021_2025.csv"
META = json.load(open(COMB / "_extract_meta.json"))
PTU = ROOT / "tenants_union" / "PTU_Zillow_Audit_Mar2026.xlsx"
PTU_URL = "https://docs.google.com/spreadsheets/d/15ImpRI9QAcglS4cnsqjTSD1JzCG4DxwMdq33SYjGJCI"
PTU_ARTICLE = ("https://www.pressherald.com/2026/05/14/"
               "portland-tenants-union-alleges-rent-control-noncompliance-after-zillow-audit/")

NUMERIC = {"license_year", "units_in_building", "base_rent", "previous_rent", "a_allowable_increase",
           "tax_rate_increase", "b_new_tenancy_increase", "c_banked_rent_used", "d_rent_board_increase",
           "total_increase", "current_rent", "banked_rent_remaining", "security_deposit", "other_payments",
           "bedrooms", "bathrooms", "source_pdf_page", "source_table_on_page", "source_row_in_table"}
BOOL = {"kitchen_included", "property_fields_carried_down"}

DICTIONARY = [
    ("record_id", "Identification", "Unique row ID: LY<license year>-p<PDF page>-t<table on page>-r<row in table>. Encodes where the row sits in the source PDF."),
    ("unit_match_key", "Identification", "license_number|parcel_id|unit_number (upper-cased). A convenience key for following a unit across years. Unit numbers are typed by landlords and change form between years (e.g. '66/1st flr' in 2021 vs '1' in 2023), so a match failing does not mean the unit disappeared."),
    ("license_year", "Identification", "Rental registration license year of the source PDF (from the file the row came from)."),
    ("license_number", "Property", "City rental registration license number."),
    ("address", "Property", "Registered parcel address (may differ from mailing address)."),
    ("parcel_id", "Property", "City assessor parcel ID (map/block/lot)."),
    ("units_in_building", "Property", "Number of units on the registration."),
    ("unit_number", "Unit", "Unit identifier as entered by the landlord."),
    ("base_rent", "Rent ($)", "Base rent (June 2020) - the rent-control baseline."),
    ("previous_rent", "Rent ($)", "Previous rent. The date it refers to differs by year - see previous_rent_label_in_pdf."),
    ("a_allowable_increase", "Rent ($)", "(a) Allowable annual increase (CPI-based percentage) in dollars."),
    ("tax_rate_increase", "Rent ($)", "Property-tax pass-through increase. Not reported in the 2024 PDF (blank for all 2024 rows)."),
    ("b_new_tenancy_increase", "Rent ($)", "(b) 5% new-tenancy increase in dollars."),
    ("c_banked_rent_used", "Rent ($)", "(c) Banked rent applied this year."),
    ("d_rent_board_increase", "Rent ($)", "(d) Increase approved by the Rent Board."),
    ("total_increase", "Rent ($)", "Total increase as reported (header says a+b+c+d). See total_increase_reconciles_as."),
    ("current_rent", "Rent ($)", "Current rent. The date it refers to differs by year - see current_rent_label_in_pdf."),
    ("banked_rent_remaining", "Rent ($)", "Banked rent remaining after this year."),
    ("security_deposit", "Rent ($)", "Current security deposit."),
    ("other_payments", "Rent ($)", "Other payments reported."),
    ("bedrooms", "Unit", "Number of bedrooms."),
    ("bathrooms", "Unit", "Number of bathrooms."),
    ("kitchen_included", "Unit", "Kitchen included (TRUE/FALSE)."),
    ("exemption_status", "Unit", "Rent-control exemption category reported ('Unit Desc' in 2021-2024 PDFs, 'Exemption Status' in 2025). 'None of the above' = not exempt."),
    ("previous_rent_label_in_pdf", "Annotation", "Exact column header for previous rent in the source PDF (records the date it refers to)."),
    ("current_rent_label_in_pdf", "Annotation", "Exact column header for current rent in the source PDF."),
    ("columns_not_in_this_pdf", "Annotation", "Standard columns that the source PDF for this year does not have; those fields are blank, not zero."),
    ("total_increase_reconciles_as", "Annotation", "Which reported figures add up to the reported total (within $0.02): 'a+b+c+d', 'a+b+c+d+tax rate', 'current - previous rent', or 'none of these'. Describes the landlord's reported numbers; nothing was recalculated."),
    ("property_fields_carried_down", "Provenance", "TRUE if this row is not the building's first unit row. The PDFs print license #, address, parcel and unit count once per building, in a cell merged down across its units; those values are copied onto every unit row of the building."),
    ("property_fields_from_pdf_row", "Provenance", "PDF location (p<page>/t<table>/r<row>) of the building's first unit row, where its license # appears. Can be on an earlier page for large buildings."),
    ("property_text_in_table_cells", "Provenance", "license # | address | parcel | units as the PDF table reader returned them for this row (often blank). Kept as a cross-check: the property fields themselves are read from the words printed in those columns, by position, because the table reader drops the merged property cell for some buildings."),
    ("qc_flags", "Annotation", "Notes on this row: no unit number reported; no rent reported (all $0/blank); no address in PDF (the building is still located by parcel ID); PDF lists far more unit rows than the building declares; unparsed values."),
    ("source_file", "Provenance", "Source PDF, relative to the Portland_Rent_Records folder."),
    ("source_pdf_page", "Provenance", "Page number in the source PDF (1 = first page)."),
    ("source_table_on_page", "Provenance", "Table number on that page (always 1 in these files)."),
    ("source_row_in_table", "Provenance", "Row number within that page's table, counting the header row when the page has one."),
    ("source_cells_mapped_to", "Provenance", "Which standard column each raw cell was assigned to, in order. Shows how layouts that differ by year were mapped."),
    ("source_raw_cells", "Provenance", "The row's cells exactly as extracted from the PDF, separated by ' | '. Blank cells mean the PDF cell was empty."),
    ("source_download_url", "Provenance", "URL the PDF was downloaded from."),
    ("source_landing_page", "Provenance", "City web page that links to the PDF."),
    ("source_file_sha256", "Provenance", "SHA-256 checksum of the downloaded PDF, for checking that a later copy is the same file."),
    ("extracted_on", "Provenance", "Date of extraction."),
]

HDR_FONT = Font(bold=True, color="FFFFFF")
HDR_FILL = PatternFill("solid", fgColor="1F4E78")


def header(ws, cols, widths=None):
    ws.append(cols)
    for i, c in enumerate(ws[1], start=1):
        c.font, c.fill = HDR_FONT, HDR_FILL
        c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(cols[i - 1], 14)
    ws.freeze_panes = "A2"


def conv(k, v):
    if v == "":
        return None
    if k in NUMERIC:
        f = float(v)
        return int(f) if f.is_integer() and k in {"license_year", "source_pdf_page", "source_table_on_page", "source_row_in_table"} else f
    if k in BOOL:
        return v == "True"
    return v


wb = openpyxl.Workbook()

# --- README
readme = wb.active
readme.title = "README"
rows = list(csv.DictReader(open(CSV)))
by_year = Counter(r["license_year"] for r in rows)
lines = [
    ("Portland, Maine rent registration records, license years 2021-2025", True),
    (f"Built {date.today().isoformat()}.", False),
    ("", False),
    ("What this is", True),
    ("Sheet 'units' has one row per rental unit per license year, combined from the five 'Long Term Rental Registration Data' PDFs the City of Portland publishes at https://www.portlandmaine.gov/rent-history. All values are as reported by landlords; nothing was recalculated or corrected.", False),
    ("Rows per license year: " + ", ".join(f"{y}: {by_year[y]:,}" for y in sorted(by_year)) + f"; total {len(rows):,}.", False),
    ("", False),
    ("Tracing a row back to its source", True),
    ("1. source_file + source_pdf_page give the PDF and page. source_row_in_table counts rows in that page's table (header row included when the page has one).", False),
    ("2. source_raw_cells is the row exactly as it appears in the PDF. Search the PDF page for the unit number or rent to find it.", False),
    ("3. The PDFs print license #, address, parcel and unit count once per building, in a cell merged down across its units. These are read from the words printed in those columns, by position on the page, and copied to each of the building's unit rows (property_fields_carried_down = TRUE). property_fields_from_pdf_row gives the row where the building starts.", False),
    ("4. source_download_url and source_file_sha256 identify the exact file. The PDFs are saved in city_rental_registration/.", False),
    ("5. Checked: 200 random rows; every raw cell was found on the cited PDF page. Every license number printed in the PDFs starts exactly one building (4,442-4,870 per year).", False),
    ("6. Correction (2026-10-14): the first version of this file read property details from the table cells, which are missing for some buildings. That attached about 31,000 unit rows to the building listed above them. This version reads them by position and replaces it.", False),
    ("", False),
    ("Things to know before comparing years", True),
    ("- 'Previous' and 'current' rent refer to different dates in each file. See the 'pdf_header_labels' sheet and the *_label_in_pdf columns. For example, the 2023 file is labeled Nov 2021 -> Nov 2023, while 2024 is labeled Nov 2022 -> Nov 2023.", False),
    ("- The 2024 PDF has no Tax Rate column, so tax_rate_increase is blank for 2024.", False),
    ("- About a third of rows report no rent (all $0 or blank): qc_flags = 'no rent reported'. Many of these are exempt or owner-occupied units. Filter them out before computing averages.", False),
    ("- The reported 'Total Increase' does not always equal a+b+c+d. total_increase_reconciles_as records which combination matches.", False),
    ("- unit_match_key links units across years only when the landlord typed the unit number the same way each year.", False),
    ("- The current license year (2026) is not published in bulk. It can only be looked up one address at a time in the Citizen Self Service portal.", False),
    ("", False),
    ("Other sheets", True),
    ("column_dictionary: definition of every column in 'units'.", False),
    ("pdf_header_labels: the exact column headers printed in each PDF, mapped to standard names.", False),
    ("sources: each source file with URL, page count, rows extracted and checksum.", False),
    ("ptu_audit_listings: Portland Tenants Union audit of March 2026 Zillow listings, one row per listing, with its sheet and row in the union's spreadsheet. This is a different kind of record (advertised asking rents checked against the registry), so it is kept separate and not merged into 'units'.", False),
]
readme.column_dimensions["A"].width = 140
for text, bold in lines:
    readme.append([text])
    c = readme.cell(readme.max_row, 1)
    c.alignment = Alignment(wrap_text=True, vertical="top")
    if bold:
        c.font = Font(bold=True, size=12)

# --- units
ws = wb.create_sheet("units")
fields = list(rows[0].keys())
widths = {"record_id": 22, "unit_match_key": 30, "address": 26, "exemption_status": 34,
          "source_file": 52, "source_raw_cells": 80, "source_cells_mapped_to": 40, "qc_flags": 34,
          "previous_rent_label_in_pdf": 26, "current_rent_label_in_pdf": 26, "source_download_url": 40,
          "source_landing_page": 32, "source_file_sha256": 20, "total_increase_reconciles_as": 22}
header(ws, fields, widths)
for r in rows:
    ws.append([conv(k, r[k]) for k in fields])
money_cols = [i + 1 for i, k in enumerate(fields) if k in NUMERIC and k.endswith(("rent", "increase", "used", "remaining", "deposit", "payments"))]
for col in money_cols:
    for cell in ws.iter_rows(min_row=2, min_col=col, max_col=col):
        cell[0].number_format = '"$"#,##0.00'
ws.auto_filter.ref = ws.dimensions

# --- column_dictionary
cd = wb.create_sheet("column_dictionary")
header(cd, ["column", "group", "definition"], {"column": 30, "group": 16, "definition": 120})
for row in DICTIONARY:
    cd.append(list(row))
    cd.cell(cd.max_row, 3).alignment = Alignment(wrap_text=True, vertical="top")
missing = set(fields) - {d[0] for d in DICTIONARY}
assert not missing, missing

# --- pdf_header_labels
hl = wb.create_sheet("pdf_header_labels")
cols = ["license_year", "first_seen_pdf_page", "n_columns", "pdf_license_year_col"] + [
    c for c in ("license_number", "address", "parcel_id", "units_in_building", "unit_number", "base_rent",
                "previous_rent", "a_allowable_increase", "tax_rate_increase", "b_new_tenancy_increase",
                "c_banked_rent_used", "d_rent_board_increase", "total_increase", "current_rent",
                "banked_rent_remaining", "security_deposit", "other_payments", "bedrooms", "bathrooms",
                "kitchen_included", "exemption_status")]
header(hl, cols, {c: 20 for c in cols})
for h in META["headers"]:
    hl.append([h.get(c, "(not in this PDF)") for c in cols])

# --- sources
src = wb.create_sheet("sources")
scol = ["source_file", "description", "download_url", "landing_page", "pages", "rows_extracted",
        "sha256", "downloaded_on"]
header(src, scol, {"source_file": 52, "description": 50, "download_url": 60, "landing_page": 40, "sha256": 66})
pages = Counter()
first = {}
for r in rows:
    pages[r["source_file"]] = max(pages[r["source_file"]], int(r["source_pdf_page"]))
    first.setdefault(r["source_file"], r)
for f, r in sorted(first.items()):
    src.append([f, f"City of Portland, {r['license_year']} License Year - Long Term Rental Registration Data",
                r["source_download_url"], r["source_landing_page"], pages[f],
                sum(x["source_file"] == f for x in rows), r["source_file_sha256"], "2026-10-14"])

# --- ptu_audit_listings
ptu_sha = hashlib.sha256(PTU.read_bytes()).hexdigest()
pw = openpyxl.load_workbook(PTU, data_only=True, read_only=True)
sheet = pw["All Listings"]
prow = list(sheet.iter_rows(values_only=True))
phdr = [str(h) if h is not None else f"(unnamed col {i+1})" for i, h in enumerate(prow[0])]
pa = wb.create_sheet("ptu_audit_listings")
prov = ["ptu_record_id", "source_file", "source_sheet", "source_row", "source_url", "source_article", "source_file_sha256"]
header(pa, prov + phdr, {"Notes": 60, "Address": 24, "source_file": 40, "source_url": 40, "source_article": 40})
n_ptu = 0
for i, r in enumerate(prow[1:], start=2):
    if all(v in (None, "") for v in r):
        continue
    n_ptu += 1
    pa.append([f"PTU-AllListings-r{i:03d}", "tenants_union/PTU_Zillow_Audit_Mar2026.xlsx", "All Listings", i,
               PTU_URL, PTU_ARTICLE, ptu_sha] + list(r))
for c in pa.iter_rows(min_row=2, min_col=len(prov) + 1, max_col=len(prov) + 1):
    c[0].number_format = "yyyy-mm-dd"
src.append(["tenants_union/PTU_Zillow_Audit_Mar2026.xlsx",
            "Portland Tenants Union, March 2026 Zillow rental audit (sheet 'All Listings' copied to ptu_audit_listings)",
            PTU_URL, PTU_ARTICLE, None, n_ptu, ptu_sha, "2026-10-14"])

out = COMB / "portland_rent_records_2021_2025.xlsx"
wb.save(out)
print(out, len(rows), "unit rows;", n_ptu, "PTU listings")
