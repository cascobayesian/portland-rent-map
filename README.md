# Portland, Maine rent registry: map and rent check

Two web tools built on five years of the rents that Portland, Maine landlords report to the city:

- **Rent check** ([`check.html`](check.html)): a one-question lookup for tenants. Type your address, pick your unit, and see whether the registered rent increases stay within the city's rent control limits.
- **Rent registry map** ([`index.html`](index.html)): every registered rental building on its tax parcel, with every rent reported for each unit since 2021, the owner of record, an estimate of the allowable rent, and compliance flags.

Live: [rent check](https://cascobayesian.github.io/files/portland-rent-map/check.html) · [map](https://cascobayesian.github.io/files/portland-rent-map/)

> **Unofficial.** These figures were scraped from the City's published PDFs and may contain extraction mistakes. A flag is a lead worth checking, not a legal finding. For the definitive record, see the City of Portland, [portlandmaine.gov/rent-history](https://www.portlandmaine.gov/rent-history). This project is not affiliated with the City of Portland.

## The data

### Where it comes from

Portland's rent stabilization ordinance (City Code Ch. 6, Art. XII) requires landlords to register every long-term rental unit each year. For each unit they report the base rent (June 2020), the previous and current rent, the increases claimed, banked rent, the security deposit, bedrooms and bathrooms, and any exemption from rent control. The City publishes these filings as one large PDF per license year on its [Rent Increase History](https://www.portlandmaine.gov/rent-history) page. In December 2022 the Maine Business & Consumer Court ruled that this data is public, not a trade secret.

| Source | What it supplies | Collected |
|---|---|---|
| City of Portland, *Long Term Rental Registration Data*, license years 2021–2025 (PDFs in [`source/city_rental_registration/`](source/city_rental_registration)) | Every rent figure | Downloaded 2026-10-14 |
| City of Portland GIS, `planningCadastre/Tax_Parcels_and_Values` | Parcel outlines (base map, building locations) and owner of record with mailing address | Downloaded 2026-10-14 and 2026-10-28 |
| City of Portland GIS, `Political/Council_Districts` (layer 112) | Council district outlines | 2026-10-28 |
| City of Portland Citizen Self Service portal, public License search for "Short Term Housing Registration" ([`source/str_registrations.json`](source/str_registrations.json)) | 2,304 short-term rental licenses, 767 of them issued for 2026. Holder names were left out on purpose. | 2026-10-28 |
| Portland Tenants Union, [Zillow audit](https://www.pressherald.com/2026/05/14/portland-tenants-union-alleges-rent-control-noncompliance-after-zillow-audit/) of 271 listings (March 2026) | Audit layer on the map | Public Google Sheet |
| Maine GeoLibrary town boundaries; MaineDOT public roads | Coastline, neighbouring towns, city limit, highways | 2026-10-18 |
| City rent control FAQ, v2025.10.24 | Allowable Increase Percentage by year | |

The current license year (2026) has no bulk file. It can only be looked up one address at a time in the City's portal, so it is not included.

### How it was processed

1. **Extraction** (`scripts/extract_rents.py`, needs `pdfplumber`). Each PDF is read table by table. The column layout changes from year to year (2024 has no tax-rate column, and the "previous" and "current" dates shift), so the headers of each file are detected and mapped to one common set of columns. Every output row keeps its source file, PDF page, row and raw cell text, so any figure can be traced back to the City's document. The result is about 95,500 unit-year rows.
2. **Mapping** (`scripts/fetch_owners.py`, `scripts/build_site_data.py`). Registrations are matched to tax parcels on parcel ID, or on street address when the ID doesn't match. The owner of record is joined from the assessor's layer. Owners are often an LLC or trust rather than the person who manages the building. The result is 5,353 mapped buildings, written to `data/index.json` (the dots) and `data/units_NN.json` (unit records, loaded when a building is opened).
3. **Compliance check** (`scripts/compliance_check.py`, `scripts/build_compliance_layer.py`). Every unit-year is tested against the ordinance. The rules, and how the registry has to be read for them to work, are written up in [`docs/compliance.md`](docs/compliance.md). Two points matter most:
   - Landlords often fill the increase columns (a)–(d) with what they were *entitled* to, not the increase they took. So the check tests the **rent actually charged** against everything the ordinance could have allowed, rather than trusting those columns.
   - The registry can't show whether a previous tenant left voluntarily, which is what unlocks the 5% new-tenancy increase. Each unit is therefore checked against a strict ceiling (allowable increases only) and a generous one (a new tenancy every single year). Rent above the generous ceiling breaks the ordinance under any facts.
   - Allowable Increase Percentage by calendar year: none before 2022, then 4.3% (2022), 7.0% (2023), 2.0% (2024), 2.5% (2025). License year *L* reports rent as of Nov 1 of year *L*−1.
4. **Map layers** (`build_str_layer.py`, `build_ptu.py`, `build_roads.py`, `build_towns.py`). These place the short-term rentals and the Tenants Union audit on the map, and draw the base map.
5. **Rent check tiers** (`data/tiers_NN.json`). Each unit gets one of six tiers and a plain-language sentence explaining why (see below). The scoring script that produced these files is not yet in this repository.

### Files in `data/`

| File | Contents |
|---|---|
| `index.json` | One entry per building: id (parcel), location, addresses, license numbers, latest year, unit count, median rent, chunk number. Also field names, exemption labels and each year's column labels. |
| `units_00.json` … `units_21.json` | Per building: every unit and every year it was registered, with all reported figures and the PDF page and row they came from |
| `tiers_00.json` … `tiers_21.json` | Per building, per unit: `[tier, reason]` for the rent check |
| `compliance.json` | Per building: units in each highlight category. Per record: its compliance flags. |
| `parcels.json` | Simplified tax parcel outlines (the base map) |
| `districts.json` | Council district outlines |
| `str.json` | Short-term rental licenses by building |
| `ptu.json` | Tenants Union audit listings, matched to buildings |
| `towns.json`, `roads.json` | Coastline, neighbouring towns, city limit, highways |

## The tools

### Rent check (`check.html`)

A tenant types an address. The search matches it against the registry while they type, tolerating "Street"/"St" and unit numbers typed into the address. If the building has several units, the tenant picks theirs. The result places the unit on a scale from *Full compliance* to *Likely overcharged*, with one sentence explaining the most serious finding:

| Tier | Label | Typical reason | Units |
|---|---|---|---|
| 1 | Likely rent violation | Rent rose more than 10% in one year without Rent Board approval | 1,174 |
| 2 | Strong possible violation | Rent rose more than the increases the landlord listed can justify, or part of a rise was never registered | 1,002 |
| 3 | Worth a closer look | A slightly-too-large rise, a "previous rent" higher than last year's registered rent, or an over-claimed allowable increase | 2,844 |
| 4 | Registration problems | Blank rents, missing base rent, figures that don't add up, deposit above two months' rent | 7,670 |
| 5 | Minor paperwork gaps | Missing bedroom count, rounding in the totals | 3,906 |
| 6 | Looks fine | Increases within the limits, or the unit claims an exemption from rent control | 11,627 |

Counts are over all 28,223 unit entries in the 2021–2025 registry. "How do other units compare?" shows that distribution with the tenant's unit highlighted. "Look at the data for your address" opens the map at that building and unit (`index.html?b=<parcel id>&u=<unit index>`).

If the address or unit isn't in the registry, the page explains the likely reasons: a different unit label, a neighbouring or corner address, an exempt unit, or an unregistered rental, which is itself a violation.

### Rent registry map (`index.html`)

- **Dots**: one per registered building, coloured by median current rent and sized by number of units. Search by address.
- **Building panel**: click a dot to see its owner of record, license numbers and a bar of its units. Pick a unit to see every year it was registered: base, previous and current rent, the increases claimed (a)–(d), banked rent, deposit, bedrooms and bathrooms, exemption, a rent-over-time chart, and the estimated allowable rent range. Every figure links back to its PDF page and row.
- **Highlights**: recolour the map by overcharged rent (clear), possible overcharge, any violation, legal only if tenants left voluntarily, any compliance issue, exempted units, short-term rentals (2026 licenses), or the Tenants Union Zillow audit. Counts use the current registration (license year 2025).
- **Compliance flags** per unit, for every year, each with the ordinance section it rests on.
- **Council districts**: optional outlines of the five districts.

Both pages are static HTML and JavaScript with no build step. Serve this folder with any web server (for example `python3 -m http.server`) and open `check.html` or `index.html`. Opening the files directly from disk won't work, because the browser blocks the data fetches.

## Rebuilding the data

The scripts take one argument, a project folder laid out like this:

```
<folder>/
  city_rental_registration/   the five PDFs (source/city_rental_registration here)
  city_parcels/               tax parcel GeoJSON from the City GIS
  city_parcel_owners/         owners.csv (scripts/fetch_owners.py)
  city_council_districts/     council_districts.geojson
  short_term_rentals/         str_registrations.json (source/ here)
  tenants_union/              PTU_Zillow_Audit_Mar2026.xlsx
  roads/, city_boundaries/    MaineDOT roads, Maine GeoLibrary towns
  combined/                   written by the scripts
  site/data/                  written by the scripts (= data/ here)
```

Run in this order (Python 3 with `pandas`, `numpy`, `shapely`, `pdfplumber`, `openpyxl`):

```sh
python -I scripts/extract_rents.py <folder>          # PDFs -> combined/portland_rent_registration_2021_2025.csv
python -I scripts/build_workbook.py <folder>         # optional: Excel workbook with sources and column dictionary
python -I scripts/fetch_owners.py <folder>
python -I scripts/build_site_data.py <folder>        # index.json, units_NN.json, parcels.json
python -I scripts/compliance_check.py <folder>       # combined/compliance/
python -I scripts/build_compliance_layer.py <folder> # compliance.json, districts.json
python -I scripts/build_str_layer.py <folder>
python -I scripts/build_ptu.py <folder>
python -I scripts/owner_overcharges.py <folder>      # optional: overcharged units per owner
```

`build_roads.py` and `build_towns.py` build the base map layers. The large intermediate CSV (about 100 MB) and the raw GIS downloads are not included here, but the scripts regenerate them.

## Caveats

- These are the landlords' own reports, extracted from PDFs. Typos in the City's files, and any extraction errors, carry through.
- The registry can't show voluntary move-outs, Rent Board orders, tax-rate pass-throughs under the pre-2022 ordinance, or grandfathered deposits. Flags that depend on these are marked as unclear, not as violations.
- Unit labels are typed by landlords and sometimes change between years, so a unit's history can be split across labels.
- Owners are the owner of record in the assessor's data.

---

Drafted with claude.
