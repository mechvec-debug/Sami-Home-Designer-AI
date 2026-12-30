import math
from typing import Any, Dict, List, Tuple

from modules.interior_planner import classify_room


def _bounds(geometry: Dict[str, Any]) -> Tuple[float, float, float, float]:
    xs, ys = [], []
    for w in geometry.get("walls", []):
        xs.extend([float(w["start"][0]), float(w["end"][0])])
        ys.extend([float(w["start"][1]), float(w["end"][1])])
    for f in geometry.get("floors", []):
        xs.extend([float(f["x"]), float(f["x"]) + float(f["width"])])
        ys.extend([float(f["y"]), float(f["y"]) + float(f["height"])])
    if not xs:
        return 0.0, 10.0, 0.0, 10.0
    return min(xs), max(xs), min(ys), max(ys)


def _ortho_path(p1: Tuple[float, float], p2: Tuple[float, float], horiz_first: bool = True) -> List[List[float]]:
    x1, y1 = p1
    x2, y2 = p2
    mid = [round(x2, 3), round(y1, 3)] if horiz_first else [round(x1, 3), round(y2, 3)]
    return [[round(x1, 3), round(y1, 3)], mid, [round(x2, 3), round(y2, 3)]]


class MEPGenerator:
    def generate_mep(
        self,
        geometry: Dict[str, Any],
        room_configs: List[Dict[str, Any]] = None,
        road_side: str = "North",
    ) -> Dict[str, Any]:
        """Generates schematic Fresh Water, Drainage, and Electrical layouts from house_geometry.json."""
        floors = geometry.get("floors", [])
        doors = geometry.get("doors", [])
        min_x, max_x, min_y, max_y = _bounds(geometry)
        preset_map = {cfg["index"]: cfg.get("preset") for cfg in (room_configs or [])}

        rooms = []
        for idx, fl in enumerate(floors):
            name = fl.get("name") or f"Room_{idx + 1}"
            preset = preset_map.get(idx) or classify_room(name)
            x, y, w, h = float(fl["x"]), float(fl["y"]), float(fl["width"]), float(fl["height"])
            rooms.append(
                {
                    "index": idx,
                    "name": name,
                    "preset": preset,
                    "x": x,
                    "y": y,
                    "w": w,
                    "h": h,
                    "cx": x + w / 2.0,
                    "cy": y + h / 2.0,
                    "area": w * h,
                }
            )

        # ------------------------------------------------------------------
        # 1. FRESH WATER SUPPLY (OHT Riser + Cold/Hot branches to wet zones)
        # ------------------------------------------------------------------
        water_fixtures: List[Dict[str, Any]] = []
        for r in rooms:
            if r["preset"] == "bathroom":
                water_fixtures.append({"room": r["name"], "kind": "Wash Basin", "x": round(r["x"] + r["w"] * 0.30, 3), "y": round(r["y"] + r["h"] - 0.30, 3), "hot": True})
                water_fixtures.append({"room": r["name"], "kind": "WC Cistern", "x": round(r["x"] + r["w"] * 0.72, 3), "y": round(r["y"] + r["h"] - 0.30, 3), "hot": False})
                water_fixtures.append({"room": r["name"], "kind": "Shower Mixer", "x": round(r["x"] + 0.35, 3), "y": round(r["y"] + 0.45, 3), "hot": True})
            elif r["preset"] == "kitchen":
                water_fixtures.append({"room": r["name"], "kind": "Kitchen Sink", "x": round(r["cx"], 3), "y": round(r["y"] + r["h"] - 0.35, 3), "hot": True})
                water_fixtures.append({"room": r["name"], "kind": "RO / Utility Tap", "x": round(r["x"] + r["w"] - 0.35, 3), "y": round(r["y"] + r["h"] - 0.35, 3), "hot": False})
            elif r["preset"] == "courtyard":
                water_fixtures.append({"room": r["name"], "kind": "Fountain / Bibcock", "x": round(r["cx"], 3), "y": round(r["cy"], 3), "hot": False})

        # Place Overhead Tank (OHT) riser near the centroid of wet zones (snapped toward nearest exterior edge)
        if water_fixtures:
            avg_x = sum(f["x"] for f in water_fixtures) / len(water_fixtures)
            avg_y = sum(f["y"] for f in water_fixtures) / len(water_fixtures)
            oht = (round(max_x - 0.25 if (max_x - avg_x) < (avg_x - min_x) else min_x + 0.25, 3), round(avg_y, 3))
        else:
            oht = (round(max_x - 0.25, 3), round((min_y + max_y) / 2.0, 3))

        water_pipes = []
        for f in water_fixtures:
            water_pipes.append(
                {
                    "kind": "cold",
                    "diameter_mm": 20,
                    "points": _ortho_path(oht, (f["x"], f["y"]), horiz_first=False),
                }
            )
            if f["hot"]:
                water_pipes.append(
                    {
                        "kind": "hot",
                        "diameter_mm": 15,
                        "points": _ortho_path((f["x"] - 0.12, f["y"] - 0.12), (f["x"], f["y"]), horiz_first=True),
                    }
                )

        # ------------------------------------------------------------------
        # 2. DRAINAGE & SEWAGE (Greywater + Blackwater to exterior ICs)
        # ------------------------------------------------------------------
        offset = 0.75
        if road_side == "North":
            main_outlet = (round(max_x + offset, 3), round(max_y + offset, 3))
        elif road_side == "South":
            main_outlet = (round(max_x + offset, 3), round(min_y - offset, 3))
        elif road_side == "West":
            main_outlet = (round(min_x - offset, 3), round(max_y + offset, 3))
        else:
            main_outlet = (round(max_x + offset, 3), round((min_y + max_y) / 2.0, 3))

        chambers: List[Dict[str, Any]] = []
        drain_pipes: List[Dict[str, Any]] = []

        for idx, f in enumerate(water_fixtures):
            fx, fy = f["x"], f["y"]
            # Snap inspection chamber just outside the nearest exterior wall
            dists = [
                (abs(fx - min_x), (min_x - offset, fy)),
                (abs(max_x - fx), (max_x + offset, fy)),
                (abs(fy - min_y), (fx, min_y - offset)),
                (abs(max_y - fy), (fx, max_y + offset)),
            ]
            _, ic_pos = min(dists, key=lambda t: t[0])

            # Reuse nearby chamber within 2.5 m
            matched_ic = None
            for ic in chambers:
                if math.hypot(ic["x"] - ic_pos[0], ic["y"] - ic_pos[1]) <= 2.5:
                    matched_ic = ic
                    break
            if matched_ic is None:
                matched_ic = {
                    "tag": f"IC-{len(chambers) + 1}",
                    "x": round(ic_pos[0], 3),
                    "y": round(ic_pos[1], 3),
                }
                chambers.append(matched_ic)

            is_soil = "WC" in f["kind"]
            drain_pipes.append(
                {
                    "kind": "soil" if is_soil else "greywater",
                    "diameter_mm": 110 if is_soil else 75,
                    "points": _ortho_path((fx, fy), (matched_ic["x"], matched_ic["y"]), horiz_first=True),
                }
            )

        # Link exterior chambers to main municipal / septic outlet
        for ic in chambers:
            drain_pipes.append(
                {
                    "kind": "main_drain",
                    "diameter_mm": 150,
                    "points": _ortho_path((ic["x"], ic["y"]), main_outlet, horiz_first=False),
                }
            )

        # ------------------------------------------------------------------
        # 3. ELECTRICAL LAYOUT (DB Board, Lights, Fans, AC, 16A Power, Switchboards)
        # ------------------------------------------------------------------
        foyer = next((r for r in rooms if r["preset"] in ("foyer", "living_hall")), None)
        if foyer:
            db_pos = (round(foyer["x"] + 0.25, 3), round(foyer["y"] + foyer["h"] - 0.25, 3))
        else:
            db_pos = (round(min_x + 0.4, 3), round(max_y - 0.4, 3))

        elec_points: List[Dict[str, Any]] = []
        elec_circuits: List[Dict[str, Any]] = []

        for r in rooms:
            p = r["preset"]
            if p == "empty":
                continue

            # Ceiling lights (grid for large halls, 1-2 for rooms)
            if p == "living_hall" and r["area"] >= 18.0:
                for fx in (0.28, 0.72):
                    for fy in (0.28, 0.72):
                        elec_points.append({"room": r["name"], "kind": "light", "x": round(r["x"] + r["w"] * fx, 3), "y": round(r["y"] + r["h"] * fy, 3)})
            elif r["area"] >= 10.0 and p != "courtyard":
                elec_points.append({"room": r["name"], "kind": "light", "x": round(r["x"] + r["w"] * 0.30, 3), "y": round(r["cy"], 3)})
                elec_points.append({"room": r["name"], "kind": "light", "x": round(r["x"] + r["w"] * 0.70, 3), "y": round(r["cy"], 3)})
            else:
                elec_points.append({"room": r["name"], "kind": "light", "x": round(r["cx"], 3), "y": round(r["cy"], 3)})

            # Ceiling fans
            if p in ("bedroom", "living_hall", "dining", "study"):
                elec_points.append({"room": r["name"], "kind": "fan", "x": round(r["cx"], 3), "y": round(r["cy"], 3)})

            # Split AC points
            if p in ("bedroom", "living_hall"):
                elec_points.append({"room": r["name"], "kind": "ac", "x": round(r["cx"], 3), "y": round(r["y"] + r["h"] - 0.22, 3)})

            # Heavy 16A power points (geyser / kitchen appliances)
            if p == "kitchen":
                elec_points.append({"room": r["name"], "kind": "power_16a", "x": round(r["x"] + r["w"] * 0.25, 3), "y": round(r["y"] + r["h"] - 0.25, 3)})
                elec_points.append({"room": r["name"], "kind": "power_16a", "x": round(r["x"] + r["w"] * 0.75, 3), "y": round(r["y"] + r["h"] - 0.25, 3)})
            elif p == "bathroom":
                elec_points.append({"room": r["name"], "kind": "power_16a", "x": round(r["x"] + 0.30, 3), "y": round(r["y"] + r["h"] - 0.25, 3)})

            # Switchboard near closest door or room corner
            sb_x, sb_y = r["x"] + 0.25, r["y"] + 0.25
            best_d = 999.0
            for dr in doors:
                dx, dy = float(dr.get("x", -99)), float(dr.get("y", -99))
                if (r["x"] - 0.4) <= dx <= (r["x"] + r["w"] + 0.4) and (r["y"] - 0.4) <= dy <= (r["y"] + r["h"] + 0.4):
                    dist = math.hypot(dx - r["cx"], dy - r["cy"])
                    if dist < best_d:
                        best_d = dist
                        sb_x = max(r["x"] + 0.2, min(r["x"] + r["w"] - 0.2, dx))
                        sb_y = max(r["y"] + 0.2, min(r["y"] + r["h"] - 0.2, dy))
            elec_points.append({"room": r["name"], "kind": "switchboard", "x": round(sb_x, 3), "y": round(sb_y, 3)})
            elec_circuits.append({"room": r["name"], "points": _ortho_path(db_pos, (sb_x, sb_y), horiz_first=True)})

        summary = {
            "water_fixtures": len(water_fixtures),
            "inspection_chambers": len(chambers),
            "lights": sum(1 for p in elec_points if p["kind"] == "light"),
            "fans": sum(1 for p in elec_points if p["kind"] == "fan"),
            "ac_points": sum(1 for p in elec_points if p["kind"] == "ac"),
            "power_16a": sum(1 for p in elec_points if p["kind"] == "power_16a"),
            "switchboards": sum(1 for p in elec_points if p["kind"] == "switchboard"),
        }

        return {
            "road_side": road_side,
            "water": {"oht_riser": list(oht), "fixtures": water_fixtures, "pipes": water_pipes},
            "drainage": {"main_outlet": list(main_outlet), "chambers": chambers, "pipes": drain_pipes},
            "electrical": {"db_board": list(db_pos), "points": elec_points, "circuits": elec_circuits},
            "summary": summary,
        }
