"""Build site/data/ptu.json: the Portland Tenants Union's March 2026 Zillow audit, placed on the map.

Each audited listing (sheet 'All Listings', Status = Complete) is matched by street address to a
registered building in site/data/index.json, or failing that to a tax parcel, so listings at
buildings missing from the 2021-2025 registry still get a dot. Listings marked 'Exclude' by PTU
(address or unit not confidently identified) are left out, as in PTU's own analysis.
Per-listing results come from three sheets, joined on date/address/unit/price:
  'All Listings'                  registration status, exemption, allowable rent, issues, notes
  'All Listings (non-excluded)'   'Price non-compliance?': PTU's overall verdict (non-compliant in any way)
  'Registered, Non-Exempt'        'RC Compliance': whether the asking rent is above the allowable rent

Run after build_site_data.py (needs openpyxl, shapely).  Usage: python -I scripts/build_ptu.py <Portland_Rent_Records dir>
"""
import glob, json, re, sys
from collections import defaultdict
from pathlib import Path

import openpyxl
from shapely.geometry import shape
from shapely.ops import unary_union
from shapely.strtree import STRtree

ROOT = Path(sys.argv[1])
OUT = ROOT / "site" / "data"
PTU = ROOT / "tenants_union" / "PTU_Zillow_Audit_Mar2026.xlsx"

SUFFIX = {"STREET": "ST", "AVENUE": "AVE", "ROAD": "RD", "LANE": "LN", "PLACE": "PL", "DRIVE": "DR",
          "TERRACE": "TER", "TERR": "TER", "COURT": "CT", "BOULEVARD": "BLVD", "PROMENADE": "PROM",
          "EASTERN PROM": "EASTERN PROM", "WESTERN PROM": "WESTERN PROM", "PARKWAY": "PKWY", "SQUARE": "SQ",
          "CIRCLE": "CIR", "HEIGHTS": "HTS", "EXTENSION": "EXT", "WAY": "WAY"}


def norm(a):
    a = re.sub(r"[.,#]", " ", str(a or "").upper())
    a = re.sub(r"\bSAINT\b", "ST", a)
    a = re.sub(r"\s+(FLOOR|FL|APT|UNIT)\s+\w+$", "", re.sub(r"\s+", " ", a).strip())
    return " ".join(SUFFIX.get(w, w) for w in a.split(" "))


def variants(a):
    """'18-20 NORWOOD ST' -> 18-20, 18 and 20 NORWOOD ST"""
    a = norm(a)
    m = re.match(r"^(\d+)[A-Z]?\s*-\s*(\d+)[A-Z]?\s+(.*)$", a)
    if m:
        return [a, f"{m[1]} {m[3]}", f"{m[2]} {m[3]}"]
    m = re.match(r"^(\d+)([A-Z])\s+(.*)$", a)  # 12A Main St
    return [a, f"{m[1]} {m[3]}"] if m else [a]


def val(v):
    if hasattr(v, "date"):
        return v.date().isoformat()
    if isinstance(v, float):
        v = round(v, 2)
        return int(v) if v.is_integer() else v
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


# ---- audit rows
wb = openpyxl.load_workbook(PTU, read_only=True, data_only=True)


def sheet(name):
    rows = list(wb[name].iter_rows(values_only=True))
    h = [str(x).strip() if x is not None else "" for x in rows[0]]
    return [(i, dict(zip(h, r))) for i, r in enumerate(rows[1:], start=2) if r[1]]


key = lambda r: (val(r["Date"]), norm(r["Address"]), norm(r["Unit"]), val(r["Price"]))
verdict = {key(r): val(r["Price non-compliance?"]) for _, r in sheet("All Listings (non-excluded)")}
rc = {key(r): val(r["RC Compliance"]) for _, r in sheet("Registered, Non-Exempt")}

# ---- places to match against
idx = json.load(open(OUT / "index.json"))
by_addr = defaultdict(set)
for b in idx["buildings"]:
    for a in b["addr"]:
        for v in variants(a):
            by_addr[v].add(b["id"])
parcel_addr, parcel_pt = defaultdict(set), {}
pg = defaultdict(list)
for f in sorted(glob.glob(str(ROOT / "city_parcels" / "*.geojson"))):
    for ft in json.load(open(f))["features"]:
        a = ft["properties"]
        if not ft.get("geometry"):
            continue
        k = re.sub(r"\s+", " ", (a["IAS_PARCEL_ID"] or "").strip().upper())
        pg[k].append(shape(ft["geometry"]))
        for v in variants(f"{a['ST_NUM']} {a['ST_NAME']}"):
            parcel_addr[v].add(k)
registered = {b["id"]: b["nUnits"] for b in idx["buildings"]}

# the city's address points (city_addresses/), placed on the parcel that contains them
pids = list(pg)
shapes = [unary_union(pg[k]) if len(pg[k]) > 1 else pg[k][0] for k in pids]
tree = STRtree(shapes)
point_addr = defaultdict(set)
for f in sorted(glob.glob(str(ROOT / "city_addresses" / "*.geojson"))):
    for ft in json.load(open(f))["features"]:
        if not ft.get("geometry"):
            continue
        p = shape(ft["geometry"])
        hit = [pids[j] for j in tree.query(p, predicate="within")]
        for v in variants(ft["properties"]["ADDRESS"]):
            point_addr[v].update(hit)


def pick(ids):
    """Several parcels at one address (condominiums): use the registered one with the most units."""
    return sorted(ids, key=lambda k: (-registered.get(k, -1), k))[0]


listings, extra, unplaced = [], {}, []
for i, r in sheet("All Listings"):
    if r["Status"] != "Complete":
        continue
    vs = variants(r["Address"])
    for how, table in (("registry address", by_addr), ("city address point", point_addr), ("parcel address", parcel_addr)):
        ids = next((table[v] for v in vs if table.get(v)), None)
        if ids:
            break
    if not ids:
        unplaced.append({"address": r["Address"], "unit": val(r["Unit"]), "row": i,
                         "verdict": verdict.get(key(r))})
        continue
    pid = pick(ids)
    if pid not in registered and pid not in extra:
        g = unary_union(pg[pid]) if len(pg[pid]) > 1 else pg[pid][0]
        p = g.representative_point()
        extra[pid] = {"id": pid, "lat": round(p.y, 6), "lon": round(p.x, 6), "addr": [norm(r["Address"])]}
    k = key(r)
    listings.append({
        "b": pid, "row": i, "placedBy": how,
        "date": val(r["Date"]), "address": val(r["Address"]), "unit": val(r["Unit"]),
        "beds": val(r["Bed"]), "baths": val(r["Bath"]), "price": val(r["Price"]),
        "registered": val(r["Registered?"]), "exempt": val(r["Exempt? (select type)"]),
        "allowable": val(r["Allowable Rent"]), "diff": val(r["Diff"]),
        "correctCalc": val(r["Correct Calculations?"]), "issues": val(r["Registration Issues"]),
        "notes": val(r["Notes"]),
        "verdict": verdict.get(k), "rentCheck": rc.get(k),
    })

out = {
    "source": {"title": "Portland Tenants Union, March 2026 Zillow rental audit",
               "sheet": "https://docs.google.com/spreadsheets/d/15ImpRI9QAcglS4cnsqjTSD1JzCG4DxwMdq33SYjGJCI",
               "article": "https://www.pressherald.com/2026/05/14/portland-tenants-union-alleges-rent-control-noncompliance-after-zillow-audit/"},
    "listings": listings, "extra": sorted(extra.values(), key=lambda b: b["id"]), "unplaced": unplaced,
}
json.dump(out, open(OUT / "ptu.json", "w"), separators=(",", ":"))
n_b = len({l["b"] for l in listings})
print(len(listings), "listings placed at", n_b, "buildings (", len(extra), "not in registry );", len(unplaced), "unplaced")
for u in unplaced:
    print("  unplaced:", u)
print("verdicts", sum(l["verdict"] is not None for l in listings), "rent checks", sum(l["rentCheck"] is not None for l in listings))
