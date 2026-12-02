"""Download owner of record for every Portland tax parcel (no geometry).

Source: City of Portland GIS, planningCadastre/Tax_Parcels_and_Values (assessor owner of record).
Writes city_parcel_owners/owners.csv, joined to the registry by IAS_PARCEL_ID in build_site_data.py.

Usage: python -I fetch_owners.py <Portland_Rent_Records dir>
"""
import csv, json, subprocess, sys, urllib.parse
from pathlib import Path

ROOT = Path(sys.argv[1])
OUT = ROOT / "city_parcel_owners"
OUT.mkdir(exist_ok=True)
URL = "https://gis.portlandmaine.gov/maps/rest/services/planningCadastre/Tax_Parcels_and_Values/MapServer/1/query"
FIELDS = ["IAS_PARCEL_ID", "ST_NUM", "ST_NAME", "OWN", "OWN_ADDR", "OWN_CITY", "OWN_ST", "OWN_ZIP",
          "UNITS", "YRBLT", "URL_ASSESSOR"]

rows, offset = [], 0
while True:
    q = urllib.parse.urlencode({"where": "1=1", "outFields": ",".join(FIELDS), "returnGeometry": "false",
                                "orderByFields": "OBJECTID", "resultOffset": offset, "resultRecordCount": 2000,
                                "f": "json"})
    # curl, not urllib: the python.org build on this Mac has no root certificates installed
    d = json.loads(subprocess.run(["curl", "-sf", "--max-time", "60", f"{URL}?{q}"], check=True,
                                  capture_output=True).stdout)
    feats = d.get("features", [])
    rows += [f["attributes"] for f in feats]
    if not feats or not d.get("exceededTransferLimit"):
        break
    offset += len(feats)

with open(OUT / "owners.csv", "w", newline="") as f:
    w = csv.DictWriter(f, FIELDS)
    w.writeheader()
    w.writerows(rows)
print("parcels", len(rows), "with owner", sum(bool(r["OWN"]) for r in rows))
