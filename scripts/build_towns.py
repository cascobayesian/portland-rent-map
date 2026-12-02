"""Build site/data/towns.json: land outlines of Portland and nearby towns, plus Portland's city limit.

Source: Maine GeoLibrary town and township boundary polygons (1:24,000), downloaded from ArcGIS Online.
Land polygons follow the coastline, so anything not covered by them is drawn as water.
Needs shapely.  Usage: python -I scripts/build_towns.py <raw non-dissolved geojson> <out json>
"""
import json
import sys

from shapely.geometry import box, mapping, shape
from shapely.ops import unary_union

CLIP = box(-70.52, 43.50, -69.92, 43.86)
TOL = 0.00003  # degrees, about 3 m

raw = json.load(open(sys.argv[1]))
land, city = {}, []
for f in raw["features"]:
    p = f["properties"]
    g = shape(f["geometry"]).buffer(0)
    if p["TOWN"] == "Portland":
        city.append(g)  # land and water: the legal city limit
    if p["LAND"] == "y" and p["TYPE"] != "submerged":
        land.setdefault(p["TOWN"], []).append(g)


def rounded(geom):
    def r(c):
        return [[round(x, 5), round(y, 5)] for x, y in c]
    m = mapping(geom)
    if m["type"] == "Polygon":
        m["coordinates"] = [r(ring) for ring in m["coordinates"]]
    elif m["type"] == "MultiPolygon":
        m["coordinates"] = [[r(ring) for ring in poly] for poly in m["coordinates"]]
    elif m["type"] in ("LineString",):
        m["coordinates"] = r(m["coordinates"])
    elif m["type"] == "MultiLineString":
        m["coordinates"] = [r(l) for l in m["coordinates"]]
    return m


features = []
for town, parts in sorted(land.items()):
    g = unary_union(parts).intersection(CLIP).simplify(TOL, preserve_topology=True)
    if g.is_empty:
        continue
    # label point: on the largest piece, so island towns label on land
    big = max(getattr(g, "geoms", [g]), key=lambda x: x.area)
    lp = big.representative_point()
    features.append({"type": "Feature", "properties": {"kind": "land", "town": town, "portland": int(town == "Portland"),
                                                       "lx": round(lp.x, 5), "ly": round(lp.y, 5)},
                     "geometry": rounded(g)})
limit = unary_union(city).simplify(TOL, preserve_topology=True)
features.append({"type": "Feature", "properties": {"kind": "limit", "town": "Portland"},
                 "geometry": rounded(limit.boundary)})
json.dump({"type": "FeatureCollection", "features": features}, open(sys.argv[2], "w"), separators=(",", ":"))
print(len(features), "features")
