"""Overcharged units per owner of record, current registration (license year 2025).

Reads site/data/compliance.json (per-building counts from build_compliance_layer.py) and the owner of record
in site/data/units_*.json (assessor data, from fetch_owners.py via build_site_data.py). Writes
combined/compliance/owner_overcharges.csv (grouped by owner name) and owner_overcharges_by_mail.csv (grouped
by owner mailing address, which joins LLCs run from the same office).

Counts are units in the 2025 registration: n = all units, exempt = units claiming an exemption,
clear = overcharged rent, possible = possible overcharge (not clear). Exempt units are never counted as
overcharged.

Usage: python -I owner_overcharges.py <Portland_Rent_Records dir>   (needs pandas)
"""
import glob, json, re, sys
from pathlib import Path

import pandas as pd

ROOT = Path(sys.argv[1])
SITE, OUT = ROOT / "site" / "data", ROOT / "combined" / "compliance"

comp = json.load(open(SITE / "compliance.json"))["buildings"]
rows = []
for f in sorted(glob.glob(str(SITE / "units_*.json"))):
    for bid, b in json.load(open(f)).items():
        c = comp.get(bid, {})
        o = b.get("owner") or {}
        rows.append({"b": bid, "addr": b["addr"][0], "owner": o.get("name", "(no owner record)"),
                     "mail": o.get("mail", ""), "n": c.get("n", 0), "exempt": c.get("exempt", 0),
                     "clear": c.get("clear", 0), "possible": c.get("over", 0)})
df = pd.DataFrame(rows)
df = df[df.n > 0]  # buildings with a 2025 registration
df["owner"] = df.owner.str.upper().str.replace(r"\s+", " ", regex=True).str.strip()
df["mail_key"] = df.mail.str.upper().str.replace(r"[^A-Z0-9 ]", "", regex=True).str.replace(r"\s+", " ", regex=True).str.strip()


def group(key, label):
    g = df.groupby(key).agg(buildings=("b", "size"), units=("n", "sum"), exempt=("exempt", "sum"),
                            clear=("clear", "sum"), possible=("possible", "sum"),
                            owners=("owner", lambda s: "; ".join(sorted(set(s)))),
                            addresses=("addr", lambda s: "; ".join(sorted(set(s)))))
    g["any"] = g.clear + g.possible
    g["covered"] = g.units - g.exempt
    g["clear_share"] = (g.clear / g.units).round(3)
    g["any_share"] = (g["any"] / g.units).round(3)
    g["any_share_covered"] = (g["any"] / g.covered.where(g.covered > 0)).round(3)
    g = g.sort_values(["clear", "any", "units"], ascending=False)
    g.index.name = label
    return g


by_owner = group("owner", "owner")
by_owner.drop(columns="owners").to_csv(OUT / "owner_overcharges.csv")
by_mail = group("mail_key", "mailing_address")
by_mail.to_csv(OUT / "owner_overcharges_by_mail.csv")

t = df[["n", "exempt", "clear", "possible"]].sum()
print(f"2025 units {t.n:,}  exempt {t.exempt:,}  clear {t.clear:,}  possible {t.possible:,}  "
      f"owners {df.owner.nunique():,}  mailing addresses {df.mail_key.nunique():,}")
for name, g in [("owner", by_owner), ("mail", by_mail)]:
    a = g[g["any"] > 0]
    print(f"[{name}] groups with any overcharge {len(a):,}; with a clear one {(g.clear > 0).sum():,}")
