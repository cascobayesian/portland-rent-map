"""Build the data files for the rent-registry map site.

Joins combined/portland_rent_registration_2021_2025.csv to the City of Portland tax-parcel
layer (city_parcels/*.geojson) by parcel ID (falling back to street address), adds the owner of record
(city_parcel_owners/owners.csv, from scripts/fetch_owners.py) and the allowable-rent range computed by
scripts/compliance_check.py (combined/compliance/unit_year_flags.csv), and writes:
  site/data/parcels.json    simplified parcel outlines, the map's base layer
  site/data/buildings.json  one entry per mapped parcel, with every unit-year record

Usage: python -I build_site_data.py <Portland_Rent_Records dir>
"""
import csv, glob, json, re, statistics, sys
from collections import defaultdict
from pathlib import Path

from shapely.geometry import mapping, shape
from shapely.ops import unary_union

ROOT = Path(sys.argv[1])
OUT = ROOT / "site" / "data"
OUT.mkdir(parents=True, exist_ok=True)

norm = lambda s: re.sub(r"\s+", " ", (s or "").strip().upper())

# ---- parcels
geoms, attrs, by_addr = defaultdict(list), {}, defaultdict(set)
for f in sorted(glob.glob(str(ROOT / "city_parcels" / "*.geojson"))):
    for ft in json.load(open(f))["features"]:
        a = ft["properties"]
        if not ft.get("geometry"):
            continue
        k = norm(a["IAS_PARCEL_ID"])
        geoms[k].append(shape(ft["geometry"]))
        attrs.setdefault(k, a)
        by_addr[norm(f"{a['ST_NUM']} {a['ST_NAME']}")].add(k)
parcel_shape = {k: unary_union(g) if len(g) > 1 else g[0] for k, g in geoms.items()}

# ---- owner of record (optional: the site shows "not available" without it)
owners = {}
of = ROOT / "city_parcel_owners" / "owners.csv"
if of.exists():
    for o in csv.DictReader(open(of)):
        if o["OWN"]:
            owners.setdefault(norm(o["IAS_PARCEL_ID"]), {
                "name": o["OWN"].strip(),
                "mail": ", ".join(x for x in ((o["OWN_ADDR"] or "").strip().title(), (o["OWN_CITY"] or "").strip().title(),
                                              f"{o['OWN_ST'] or ''} {o['OWN_ZIP'] or ''}".strip()) if x)})

# ---- allowable rent from the compliance check (optional). The range runs from the "strict" ceiling
# (no new-tenancy increases) to the "generous" one (a 5%-of-base new-tenancy increase every year).
# Only meaningful when the reported base rent is plausible, so other rows get no range.
ceilings = {}
cf = ROOT / "combined" / "compliance" / "unit_year_flags.csv"
if cf.exists():
    for c in csv.DictReader(open(cf)):
        if c["base_rent"] and 100 <= float(c["base_rent"]) <= 15000 and c["ceiling_strict"]:
            ceilings[c["record_id"]] = (round(float(c["ceiling_strict"])), round(float(c["ceiling_generous"])))

# ---- registry rows
rows = list(csv.DictReader(open(ROOT / "combined" / "portland_rent_registration_2021_2025.csv")))
def num(v):
    if v == "":
        return None
    f = round(float(v), 2)
    return int(f) if f.is_integer() else f


RECON = {}  # reconciliation text -> code


def rcode(t):
    if t not in RECON:
        RECON[t] = len(RECON)
    return RECON[t]

EXEMPT = {}  # exemption text -> code (keeps the file small)


def ecode(t):
    t = t or ""
    if t not in EXEMPT:
        EXEMPT[t] = len(EXEMPT)
    return EXEMPT[t]


LABELS = {}  # (year) -> previous/current labels
buildings = {}
unmatched = defaultdict(lambda: {"years": set(), "units": 0})
match_how = {}
for r in rows:
    pid, adr = norm(r["parcel_id"]), norm(r["address"])
    if pid in parcel_shape:
        key, how = pid, "parcel ID"
    elif adr in by_addr and len(by_addr[adr]) == 1:
        key, how = next(iter(by_addr[adr])), "street address"
    else:
        u = unmatched[(r["license_number"], r["address"], r["parcel_id"])]
        u["years"].add(int(r["license_year"]))
        u["units"] += 1
        continue
    y = int(r["license_year"])
    LABELS[y] = [r["previous_rent_label_in_pdf"], r["current_rent_label_in_pdf"]]
    b = buildings.setdefault(key, {"addresses": set(), "licenses": set(), "units": {}, "how": set()})
    b["addresses"].add(r["address"])
    b["licenses"].add(r["license_number"])
    b["how"].add(how)
    ukey = (r["license_number"], norm(r["unit_number"]) or "(no unit #)")
    u = b["units"].setdefault(ukey, {"label": r["unit_number"] or "(no unit #)", "lic": r["license_number"], "years": {}})
    if y >= max(u["years"] or [0]):
        u["label"] = r["unit_number"] or "(no unit #)"
    # one record per unit per year; if a landlord listed the same unit # twice, keep both
    rec = [y, num(r["base_rent"]), num(r["previous_rent"]), num(r["a_allowable_increase"]),
           num(r["tax_rate_increase"]), num(r["b_new_tenancy_increase"]), num(r["c_banked_rent_used"]),
           num(r["d_rent_board_increase"]), num(r["total_increase"]), num(r["current_rent"]),
           num(r["banked_rent_remaining"]), num(r["security_deposit"]), num(r["other_payments"]),
           num(r["bedrooms"]), num(r["bathrooms"]),
           {"True": 1, "False": 0}.get(r["kitchen_included"]), ecode(r["exemption_status"]),
           int(r["source_pdf_page"]), int(r["source_row_in_table"]),
           rcode(r["total_increase_reconciles_as"]), *ceilings.get(r["record_id"], (None, None))]
    assert r["source_table_on_page"] == "1", r["record_id"]  # record_id is rebuilt from page/row in the site
    u["years"].setdefault(y, []).append(rec)

# ---- write buildings
out = []
for key, b in buildings.items():
    pt = parcel_shape[key].representative_point()
    a = attrs[key]
    units = sorted(b["units"].values(), key=lambda u: (u["lic"], [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", u["label"].upper())]))
    latest = max(y for u in units for y in u["years"])
    rents = [rec[9] for u in units for rec in u["years"].get(latest, []) if rec[9]]
    out.append({
        "id": key,
        "lat": round(pt.y, 6), "lon": round(pt.x, 6),
        # buildings with no address in the PDF are labelled with the parcel layer's street address
        "addr": sorted(x for x in b["addresses"] if x) or [f"{a['ST_NUM']} {a['ST_NAME']}".strip() + " (parcel address)"],
        "parcelAddr": f"{a['ST_NUM']} {a['ST_NAME']}".strip(),
        "lic": sorted(b["licenses"]),
        "landUse": a.get("LAND_USE"), "yrBuilt": a.get("YRBLT"), "owner": owners.get(key),
        "matchedBy": sorted(b["how"]),
        "latestYear": latest,
        "nLatest": sum(len(u["years"].get(latest, [])) for u in units),
        "median": round(statistics.median(rents)) if rents else None,
        "units": [{"label": u["label"], "lic": u["lic"],
                   "recs": [rec for y in sorted(u["years"]) for rec in u["years"][y]]} for u in units],
    })
out.sort(key=lambda b: b["id"])

meta = {
    "fields": ["year", "base", "previous", "a_allowable", "tax_rate", "b_new_tenancy", "c_banked_used",
               "d_rent_board", "total_increase", "current", "banked_remaining", "deposit", "other",
               "beds", "baths", "kitchen", "exemption", "pdf_page", "pdf_row", "total_reconciles_as",
               "allowable_low", "allowable_high"],
    "reconciles": [t for t, _ in sorted(RECON.items(), key=lambda kv: kv[1])],
    "exemptions": [t for t, _ in sorted(EXEMPT.items(), key=lambda kv: kv[1])],
    "labels": {str(y): v for y, v in sorted(LABELS.items())},
    "pdfs": {
        "2021": "https://content.civicplus.com/api/assets/4f72815f-4fcb-4e60-bb53-9428db92e105",
        "2022": "https://content.civicplus.com/api/assets/84357a3e-516b-4419-a129-7cb817bad1d1",
        "2023": "https://content.civicplus.com/api/assets/3c217f0a-ce9f-4d64-8859-08753cfdea2c",
        "2024": "https://content.civicplus.com/api/assets/9b23d3d2-c7dc-4528-a1b6-3d5a39374506",
        "2025": "https://content.civicplus.com/api/assets/a3e42e99-933d-461b-b4f9-21e9637fb0a2",
    },
    "unmatched": [{"lic": l, "address": a, "parcel": p, "years": sorted(v["years"]), "rows": v["units"]}
                  for (l, a, p), v in sorted(unmatched.items())],
    "haveOwners": bool(owners), "haveAllowable": bool(ceilings),
    "counts": {"rows": len(rows), "buildings": len(out),
               "unitRecords": sum(len(u["recs"]) for b in out for u in b["units"])},
}
# Index (map points) loads up front; unit records are split into chunk files fetched on click.
CHUNK = 250
index = []
for i, b in enumerate(out):
    b["chunk"] = i // CHUNK
    index.append({k: b[k] for k in ("id", "lat", "lon", "addr", "lic", "latestYear", "nLatest", "median", "chunk")}
                 | {"nUnits": len(b["units"])})
for f in OUT.glob("units_*.json"):
    f.unlink()
for c in range(0, len(out), CHUNK):
    part = {b["id"]: {k: v for k, v in b.items() if k not in ("lat", "lon", "chunk")} for b in out[c:c + CHUNK]}
    json.dump(part, open(OUT / f"units_{c // CHUNK:02d}.json", "w"), separators=(",", ":"))
(OUT / "buildings.json").unlink(missing_ok=True)
json.dump({"meta": meta, "buildings": index}, open(OUT / "index.json", "w"), separators=(",", ":"))

# ---- base layer: every parcel, simplified; flag registered ones
# Some city parcels are mostly open water (Back Cove is one parcel). Where the state's town layer
# (city_boundaries/) says an unregistered parcel is at least 85% water, cut the water out of it.
water = None
tf = ROOT / "city_boundaries" / "maine_towns_casco_bay.geojson"
if tf.exists():
    water = unary_union([shape(f["geometry"]).buffer(0) for f in json.load(open(tf))["features"]
                         if f["properties"]["TOWN"] == "Portland" and f["properties"]["LAND"] == "n"])
feats = []
for k, g in parcel_shape.items():
    if water is not None and k not in buildings and g.intersects(water):
        g = g.buffer(0)
        if g.intersection(water).area >= 0.85 * g.area:
            g = g.difference(water)
            if g.is_empty:
                continue
    s = g.simplify(0.00002, preserve_topology=True)
    if s.is_empty:
        continue
    gm = mapping(s)

    def rnd(c):
        return [rnd(x) for x in c] if isinstance(c[0], (list, tuple)) else [round(c[0], 5), round(c[1], 5)]

    feats.append({"type": "Feature", "properties": {"r": 1 if k in buildings else 0},
                  "geometry": {"type": gm["type"], "coordinates": rnd(gm["coordinates"])}})
json.dump({"type": "FeatureCollection", "features": feats}, open(OUT / "parcels.json", "w"), separators=(",", ":"))

print("buildings", len(out), "unit records", meta["counts"]["unitRecords"], "of", len(rows),
      "unmatched props", len(unmatched), "unmatched rows", sum(v["units"] for v in unmatched.values()))
sizes = {f.name: f.stat().st_size for f in OUT.iterdir()}
print("index", round(sizes["index.json"] / 1e6, 2), "MB; parcels", round(sizes["parcels.json"] / 1e6, 2), "MB;",
      sum(n.startswith("units_") for n in sizes), "unit chunks, largest",
      round(max(v for n, v in sizes.items() if n.startswith("units_")) / 1e6, 2), "MB")
