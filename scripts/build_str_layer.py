"""Build site/data/str.json: the City's short-term rental (STR) registrations, placed on the map.

Reads short_term_rentals/str_registrations.json, every "Short Term Housing Registration" license in the City's
Citizen Self Service portal (public License search; saved from the browser, holder names left out), and
matches each license to a registered building in site/data/index.json by parcel ID, then by street address.
Licenses on parcels with no long-term registration get their own dot at the tax parcel ("extra"), the same
way build_ptu.py places audited listings missing from the registry.

"Current" means license status Issued (the 2026 license year). Every other status (Expired, Revoked,
Void, ...) is kept per building as history.

Output, keyed like compliance.json:
  classes      STR classification labels (Mainland - Owner Occupied, ...); records refer to them by index
  buildings    {building id: {"n": current licenses, "cur": [rec], "past": [rec]}}
  extra        [{"id": parcel id, "lat", "lon", "addr": [street address], "n", "cur", "past"}]
  rec          [license #, class index, status, unit, issue date, expiration date]   (dates YYYY-MM-DD or "")

Run after build_site_data.py (needs shapely).  Usage: python -I scripts/build_str_layer.py <Portland_Rent_Records dir>
"""
import glob, json, re, sys
from collections import Counter, defaultdict
from pathlib import Path

from shapely.geometry import shape
from shapely.ops import unary_union

ROOT = Path(sys.argv[1])
SITE = ROOT / "site" / "data"
SRC = ROOT / "short_term_rentals" / "str_registrations.json"
CURRENT = "Issued"

norm = lambda s: re.sub(r"\s+", " ", (s or "").strip().upper())
day = lambda s: (s or "")[:10]

raw = json.load(open(SRC))
idx = json.load(open(SITE / "index.json"))
bids = {b["id"] for b in idx["buildings"]}
by_addr = defaultdict(set)
for b in idx["buildings"]:
    for a in b["addr"]:
        by_addr[norm(a)].add(b["id"])

# tax parcels, for licenses on parcels with no long-term registration
geoms, p_addr, p_by_addr = defaultdict(list), {}, defaultdict(set)
for f in sorted(glob.glob(str(ROOT / "city_parcels" / "*.geojson"))):
    for ft in json.load(open(f))["features"]:
        if not ft.get("geometry"):
            continue
        a = ft["properties"]
        k = norm(a["IAS_PARCEL_ID"])
        geoms[k].append(shape(ft["geometry"]))
        p_addr.setdefault(k, f"{a['ST_NUM']} {a['ST_NAME']}".strip())
        p_by_addr[norm(f"{a['ST_NUM']} {a['ST_NAME']}")].add(k)

classes = {}


def ccode(t):
    return classes.setdefault(t, len(classes))


buildings, extra, how = {}, {}, Counter()
unplaced = []
for r in raw["records"]:
    cls = r["cls"] or re.sub(r"^Short Term Housing Registration - ", "", r["type"] or "")
    rec = [r["lic"], ccode(cls), r["status"], (r["unit"] or "").strip(), day(r["issued"]), day(r["expires"])]
    p, a = norm(r["parcel"]), norm(f"{r['num']} {r['street']}")
    if p in bids:
        key, tgt = p, buildings
    elif len(by_addr.get(a, ())) == 1:
        key, tgt = next(iter(by_addr[a])), buildings
    elif p in geoms:
        key, tgt = p, extra
    elif len(p_by_addr.get(a, ())) == 1:
        key, tgt = next(iter(p_by_addr[a])), extra
    else:
        unplaced.append({"lic": r["lic"], "address": r["addr"], "parcel": r["parcel"], "class": cls, "status": r["status"]})
        continue
    how["registered building" if tgt is buildings else "parcel only"] += r["status"] == CURRENT
    e = tgt.setdefault(key, {"n": 0, "cur": [], "past": []})
    if r["status"] == CURRENT:
        e["n"] += 1
        e["cur"].append(rec)
    else:
        e["past"].append(rec)

for e in list(buildings.values()) + list(extra.values()):
    e["cur"].sort(key=lambda x: (x[3], x[0]))
    e["past"].sort(key=lambda x: x[5], reverse=True)

# extra dots only where a license is current; parcels with only old licenses stay off the map
out_extra = []
for k, e in sorted(extra.items()):
    if not e["n"]:
        continue
    g = geoms[k]
    pt = (unary_union(g) if len(g) > 1 else g[0]).representative_point()
    out_extra.append({"id": k, "lat": round(pt.y, 6), "lon": round(pt.x, 6), "addr": [p_addr[k]], **e})

out = {
    "source": {"portal": raw.get("url"), "search": raw.get("source"), "retrieved": raw.get("retrieved"),
               "info": "https://www.portlandmaine.gov/short-term-rental-registration"},
    "current_status": CURRENT,
    "classes": [t for t, _ in sorted(classes.items(), key=lambda kv: kv[1])],
    "totals": {"licenses": len(raw["records"]), "current": sum(r["status"] == CURRENT for r in raw["records"]),
               "current_at_registered_buildings": how["registered building"], "current_parcel_only": how["parcel only"],
               "buildings_with_current": sum(1 for e in buildings.values() if e["n"]), "extra_dots": len(out_extra),
               "unplaced": len(unplaced)},
    "buildings": buildings,
    "extra": out_extra,
    "unplaced": unplaced,
}
json.dump(out, open(SITE / "str.json", "w"), separators=(",", ":"))
print(json.dumps(out["totals"]), f"{(SITE / 'str.json').stat().st_size / 1e6:.2f} MB")
