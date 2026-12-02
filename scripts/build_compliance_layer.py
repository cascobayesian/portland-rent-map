"""Build the map site's compliance and council-district layers.

Reads combined/compliance/unit_year_flags.csv (from compliance_check.py), the site's own building files
(site/data/index.json, units_*.json) and city_council_districts/council_districts.geojson, and writes:
  site/data/compliance.json  per building: units in each filter category and district; per record: its flags
  site/data/districts.json   simplified council district outlines

Filter categories count units in the current registration (license year 2025, rents as of Nov 2024) only;
the panel still lists each unit's flags from every year:
  clear    overcharged rent, clearly outside the window (see CLEAR below)
  over     possible overcharge: increase over 10%, over entitlement, or rent over the 6-235.1 ceiling, but not clear
  viol     any violation flag (overcharge, reporting/calculation, deposit)
  turn     legal only if the previous tenants left voluntarily
  issue    any compliance flag at all (violation or unclear)
  exempt   claims a rent-control exemption
over, viol, turn and issue count only units that don't claim an exemption.

Usage: python -I build_compliance_layer.py <Portland_Rent_Records dir>   (needs pandas, shapely)
"""
import glob, json, sys
from pathlib import Path

import pandas as pd
from shapely.geometry import Point, mapping, shape
from shapely.strtree import STRtree

ROOT = Path(sys.argv[1])
SITE = ROOT / "site" / "data"

# short codes for the page; labels and explanations live in index.html
CODES = {
    "V_increase_over_10pct": "o10", "V_increase_over_entitlement": "oent", "V_rent_over_ceiling": "oceil",
    "V_increase_not_reported": "unrep", "V_aip_miscalculated": "aipx", "V_new_tenancy_miscalculated": "ntx",
    "V_banked_rent_overstated": "bank", "V_deposit_over_2_months": "dep2", "V_deposit_over_1_month": "dep1",
    "U_legal_only_with_voluntary_turnover": "turn", "U_above_base_at_start": "start", "U_base_rent_changed": "basech",
    "U_base_rent_missing": "nobase", "U_previous_rent_contradicts_last_report": "prev",
    "U_increase_columns_inconsistent": "cols", "U_banked_rent_used_without_record": "bankuse",
    "U_tax_rate_increase_claimed": "tax", "U_rent_board_increase_claimed": "board", "U_no_rent_reported": "norent",
    "U_implausible_amounts": "bad", "U_left_coverage_with_big_increase": "left", "U_unit_not_identifiable": "dup",
    "C_clear_overcharge": "clr",
}
OVER = ["V_increase_over_10pct", "V_increase_over_entitlement", "V_rent_over_ceiling"]
CURRENT = 2025  # filter counts use the latest license year only; per-record flags keep every year
# A clear overcharge is rent above the generous ceiling (base rent plus every allowed increase, with a 5%
# new-tenancy increase every year) by more than turnovers or paperwork could explain: at least CLEAR_MIN $/month
# and CLEAR_PCT of the ceiling (an unreported 2023 tax-rate increase was worth up to about 9%). The figures must
# also hang together, so typos don't count: a base rent of at least $100 that never changed and wasn't already
# below the January 2021 rent, no implausible amounts, rent at most CLEAR_JUMP x last year's, and an excess no
# larger than the ceiling itself.
CLEAR_MIN, CLEAR_PCT, CLEAR_JUMP = 100, 0.10, 1.5

u = pd.read_csv(ROOT / "combined" / "compliance" / "unit_year_flags.csv", low_memory=False)
V = [c for c in CODES if c.startswith(("V_", "C_"))]
U = [c for c in CODES if c.startswith("U_")]
u["page"] = u.source_pdf_page.astype(int)
u["row"] = u.record_id.str.extract(r"-r(\d+)$")[0].astype(int)
u["key"] = u.license_year.astype(str) + "|" + u.page.astype(str) + "|" + u.row.astype(str)
u["exempt"] = ~u.exemption_status.fillna("").isin(["None of the above", ""])
x, ceil = u.excess_V_rent_over_ceiling.fillna(0), u.ceiling_generous
u["C_clear_overcharge"] = ((u.V_rent_over_ceiling == 1) & (x >= (CLEAR_PCT * ceil).clip(lower=CLEAR_MIN)) & (x <= ceil)
                           & (u.base_rent >= 100) & (u.U_base_rent_changed == 0) & (u.U_above_base_at_start == 0)
                           & (u.U_implausible_amounts == 0)
                           & (u.py_current.isna() | (u.current_rent <= CLEAR_JUMP * u.py_current))).astype(int)
u["excess_C_clear_overcharge"] = x.where(u.C_clear_overcharge == 1, 0)

# record -> building, from the site's own unit files
rec_b = {}
for f in sorted(glob.glob(str(SITE / "units_*.json"))):
    for bid, b in json.load(open(f)).items():
        for un in b["units"]:
            for r in un["recs"]:
                rec_b[f"{r[0]}|{r[17]}|{r[18]}"] = bid
u["b"] = u.key.map(rec_b)
print(f"records placed on a building: {u.b.notna().sum():,} of {len(u):,}")
u = u[u.b.notna()]

# current categories: the latest license year only, one count per unit. A unit is a license + unit label;
# the PDFs repeat some rows (one building lists 960 rows for 30 units), so repeats count once.
cur = u[u.license_year == CURRENT].copy()
cur["unit_label"] = cur.license_number.astype(str) + "|" + cur.unit_number.fillna("").astype(str).str.upper().str.strip()
cat = pd.DataFrame({
    "clear": cur.C_clear_overcharge == 1, "over": cur[OVER].any(axis=1), "viol": cur[V].any(axis=1), "turn": cur["U_legal_only_with_voluntary_turnover"] == 1,
    "issue": cur[V + U].any(axis=1), "exempt": cur.exempt})
cat["unit"], cat["b"] = cur.unit_label, cur.b
per_unit = cat.groupby(["b", "unit"])[["clear", "over", "viol", "turn", "issue", "exempt"]].any()
per_unit.loc[per_unit.clear, "over"] = False  # possible overcharge = flagged as over but not clear
# the rent-control categories count only units that aren't exempt; a unit the PDF lists twice with different
# exemption answers counts as exempt. Exempt units keep their deposit flags in the per-record list below.
per_unit.loc[per_unit.exempt, ["clear", "over", "viol", "turn", "issue"]] = False
per_b = per_unit.groupby("b").sum().astype(int)
per_b["n"] = per_unit.groupby("b").size()

# council districts
dist = json.load(open(ROOT / "city_council_districts" / "council_districts.geojson"))
polys = [(int(f["properties"]["NAME"]), shape(f["geometry"])) for f in dist["features"]]
tree = STRtree([p for _, p in polys])
idx = json.load(open(SITE / "index.json"))
bdist = {}
for b in idx["buildings"]:
    pt = Point(b["lon"], b["lat"])
    hits = [polys[i][0] for i in tree.query(pt) if polys[i][1].covers(pt)]
    if not hits:  # a point just offshore of a district edge: take the nearest district
        hits = [min(polys, key=lambda p: p[1].distance(pt))[0]]
    bdist[b["id"]] = hits[0]

# per-record flags, excess in whole $/month where the check measures one
recs = {}
flag_cols = list(CODES)
for row in u[u[flag_cols].any(axis=1)].itertuples(index=False):
    r = row._asdict()
    parts = []
    # a clear overcharge replaces the possible-overcharge flags it rests on
    for c in flag_cols:
        if r[c] and not (c in OVER and r["C_clear_overcharge"]):
            x = r.get("excess_" + c, 0) or 0
            parts.append(f"{CODES[c]}:{round(x)}" if x >= 0.5 else CODES[c])
    recs.setdefault(r["b"], {})[r["key"]] = ",".join(parts)

buildings = {}
for b in idx["buildings"]:
    bid = b["id"]
    c = per_b.loc[bid].to_dict() if bid in per_b.index else {}
    buildings[bid] = {"d": bdist[bid], **{k: int(c.get(k, 0)) for k in ["n", "clear", "over", "viol", "turn", "issue", "exempt"]}}
    if bid in recs:
        buildings[bid]["r"] = recs[bid]

totals = {k: {"buildings": sum(1 for v in buildings.values() if v[k]), "units": sum(v[k] for v in buildings.values())}
          for k in ["clear", "over", "viol", "turn", "issue", "exempt"]}
totals["units_current"] = int(per_b.n.sum())
out = {"source": "combined/compliance/unit_year_flags.csv (scripts/compliance_check.py)", "current_year": CURRENT,
       "totals": totals,
       "districts": {str(k): sum(1 for v in buildings.values() if v["d"] == k) for k, _ in sorted(polys)},
       "buildings": buildings}
json.dump(out, open(SITE / "compliance.json", "w"), separators=(",", ":"))

# label point: median location of the district's registered buildings (district polygons include harbor water)
def label_pt(k):
    pts = [(b["lon"], b["lat"]) for b in idx["buildings"] if bdist[b["id"]] == k]
    return [round(sorted(c)[len(c) // 2], 5) for c in zip(*pts)]
feats = []
for k, p in sorted(polys):
    lx, ly = label_pt(k)
    feats.append({"type": "Feature", "properties": {"d": k, "lx": lx, "ly": ly},
                  "geometry": mapping(p.simplify(0.00008, preserve_topology=True))})
json.dump({"type": "FeatureCollection", "features": feats}, open(SITE / "districts.json", "w"),
          separators=(",", ":"))
print(json.dumps(totals), out["districts"])
