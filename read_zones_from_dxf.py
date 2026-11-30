"""Read SIMOPS zones from the AutoCAD sketch (DXF) and rebuild the zone table.

Usage:
    pip install ezdxf
    python read_zones_from_dxf.py UMW-01_Zone_Sketch.dxf            # print the zones
    python read_zones_from_dxf.py UMW-01_Zone_Sketch.dxf zones.csv  # also save a CSV

Drawing conventions (see Map_Settings in the workbook):
    - every zone is a closed LWPOLYLINE on layer ZONES, in meters
    - its Zone_ID is stored as XDATA (app id SIMOPS_AGENT); if that is missing,
      the script uses the ZONE_ID text that sits inside the polyline
Works for any polygon shape, not only rectangles: it returns the vertices,
the bounding box and the area, so you can redraw zones in AutoCAD and re-run it.
"""
import csv
import sys

import ezdxf

ZONE_LAYER, LABEL_LAYER, APP_ID = "ZONES", "ZONE_ID", "SIMOPS_AGENT"


def point_in_polygon(x, y, pts):
    """Ray-casting test: True if (x, y) is inside the polygon pts."""
    inside = False
    j = len(pts) - 1
    for i in range(len(pts)):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def polygon_area(pts):
    """Shoelace formula, square meters."""
    return abs(sum(pts[i][0] * pts[i - 1][1] - pts[i - 1][0] * pts[i][1] for i in range(len(pts)))) / 2


def read_zones(path):
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    labels = []
    for t in msp.query(f'TEXT[layer=="{LABEL_LAYER}"]'):
        p = t.get_placement()[1]   # (alignment, point, optional 2nd point)
        labels.append((t.dxf.text.strip(), p.x, p.y))
    zones = []
    for pl in msp.query(f'LWPOLYLINE[layer=="{ZONE_LAYER}"]'):
        if not pl.closed:
            continue
        pts = [(round(x, 3), round(y, 3)) for x, y in pl.get_points("xy")]
        zone_id, source = None, ""
        if pl.has_xdata(APP_ID):
            values = [tag.value for tag in pl.get_xdata(APP_ID)]
            zone_id, source = (values[0], "XDATA") if values else (None, "")
        if not zone_id:
            inside = [text for text, x, y in labels if point_in_polygon(x, y, pts)]
            zone_id, source = (inside[0], "label") if inside else ("UNLABELED", "none")
        xs, ys = zip(*pts)
        zones.append({
            "Zone_ID": zone_id, "X_Min_m": min(xs), "Y_Min_m": min(ys), "X_Max_m": max(xs), "Y_Max_m": max(ys),
            "Area_m2": round(polygon_area(pts), 1), "Vertices": len(pts), "ID_Source": source,
            "Points": " ".join(f"{x:g},{y:g}" for x, y in pts),
        })
    return sorted(zones, key=lambda z: z["Zone_ID"])


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    zones = read_zones(sys.argv[1])
    print(f"{'Zone_ID':8} {'X_Min':>7} {'Y_Min':>7} {'X_Max':>7} {'Y_Max':>7} {'Area_m2':>8}  ID from")
    for z in zones:
        print(f"{z['Zone_ID']:8} {z['X_Min_m']:7g} {z['Y_Min_m']:7g} {z['X_Max_m']:7g} {z['Y_Max_m']:7g} "
              f"{z['Area_m2']:8g}  {z['ID_Source']}")
    print(f"{len(zones)} zones")
    if len(sys.argv) > 2:
        with open(sys.argv[2], "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(zones[0]))
            writer.writeheader()
            writer.writerows(zones)
        print("saved", sys.argv[2])
