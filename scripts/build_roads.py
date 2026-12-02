"""Build site/data/roads.json: major highways around Portland, for map context.

Source: MaineDOT Public Roads (gis.maine.gov dot/MaineDOT_OpenData layer 52), saved to roads/.
  hwy  Interstate and Other Freeway or Expressway (I-95, I-295 and their ramps and spurs)
  art  Other Principal Arterial (US 1, US 302, Routes 9, 22, 25, 100 and similar)
Needs shapely.  Usage: python -I scripts/build_roads.py <Portland_Rent_Records dir>
"""
import glob, json, sys
from pathlib import Path

from shapely.geometry import mapping, shape
from shapely.ops import linemerge, unary_union

ROOT = Path(sys.argv[1])
TOL = 0.00004
CLASS = {"Interstate": "hwy", "Other Freeway or Expressway": "hwy", "Other Principal Arterial": "art"}

lines = {"hwy": [], "art": []}
for f in sorted(glob.glob(str(ROOT / "roads" / "*.geojson"))):
    for ft in json.load(open(f))["features"]:
        if not ft.get("geometry"):
            continue
        p = ft["properties"]
        g = shape(ft["geometry"])
        lines[CLASS[p["fedfunccls"]]].append(g)


def rnd(c):
    return [rnd(x) for x in c] if isinstance(c[0], (list, tuple)) else [round(c[0], 5), round(c[1], 5)]


features = []
for cls, gs in lines.items():
    g = linemerge(unary_union(gs)).simplify(TOL)
    m = mapping(g)
    features.append({"type": "Feature", "properties": {"kind": cls},
                     "geometry": {"type": m["type"], "coordinates": rnd(m["coordinates"])}})
out = ROOT / "site" / "data" / "roads.json"
json.dump({"type": "FeatureCollection", "features": features}, open(out, "w"), separators=(",", ":"))
print(out, round(out.stat().st_size / 1e3), "KB")
