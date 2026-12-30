import json
import math
import os
from typing import Any, Dict, List, Optional, Tuple

from config.settings import Settings


def _safe_float(value: Any, default: float) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return default


def _merge_intervals(
    intervals: List[Tuple[float, float]], gap_tol: float = 0.05
) -> List[Tuple[float, float]]:
    if not intervals:
        return []
    ordered = sorted(intervals, key=lambda t: (t[0], t[1]))
    merged = [ordered[0]]
    for s, e in ordered[1:]:
        prev_s, prev_e = merged[-1]
        if s <= prev_e + gap_tol:
            merged[-1] = (prev_s, max(prev_e, e))
        else:
            merged.append((s, e))
    return merged


def _subtract_intervals(
    start: float,
    end: float,
    blockers: List[Tuple[float, float]],
    min_len: float = 0.2,
) -> List[Tuple[float, float]]:
    pieces = [(start, end)]
    for b_start, b_end in blockers:
        next_pieces: List[Tuple[float, float]] = []
        for s, e in pieces:
            if b_end <= s or b_start >= e:
                next_pieces.append((s, e))
            else:
                if s < b_start:
                    next_pieces.append((s, b_start))
                if e > b_end:
                    next_pieces.append((b_end, e))
        pieces = next_pieces
    return [(s, e) for s, e in pieces if (e - s) >= min_len]


class GeometryGenerator:
    def __init__(self) -> None:
        self.wall_height = 3.0            # Default wall height (meters)
        self.wall_thickness = 0.2         # Default exterior wall thickness (meters)
        self.interior_wall_thickness = 0.12  # Default interior partition thickness (meters)
        self.floor_thickness = 0.15       # Default floor slab thickness (meters)

    def generate_3d_definition(
        self, plan_data: Dict[str, Any], auto_interior_walls: bool = True
    ) -> Optional[Dict[str, Any]]:
        """Converts 2D plan data into a 3D geometry definition suitable for Blender."""
        if not plan_data:
            return None

        geometry: Dict[str, List[Dict[str, Any]]] = {
            "walls": [],
            "floors": [],
            "roofs": [],
            "doors": [],
            "windows": [],
        }

        # 1. Input walls (typically exterior perimeter)
        for wall in plan_data.get("walls", []):
            start = wall.get("start", [0, 0])
            end = wall.get("end", [0, 0])
            x1, y1 = _safe_float(start[0], 0.0), _safe_float(start[1], 0.0)
            x2, y2 = _safe_float(end[0], 0.0), _safe_float(end[1], 0.0)

            length = math.hypot(x2 - x1, y2 - y1)
            if length <= 1e-6:
                continue

            thickness = _safe_float(wall.get("thickness"), self.wall_thickness)
            if thickness <= 0:
                thickness = self.wall_thickness

            geometry["walls"].append(
                {
                    "start": [round(x1, 3), round(y1, 3), 0],
                    "end": [round(x2, 3), round(y2, 3), 0],
                    "length": round(length, 3),
                    "height": self.wall_height,
                    "thickness": round(thickness, 3),
                    "kind": "exterior",
                }
            )

        bounds = self._get_outer_bounds(geometry["walls"])

        # 2. Floors (bottom-left corner [x, y], clamped to exterior wall bounds)
        clamped_count = 0
        for idx, room in enumerate(plan_data.get("rooms", [])):
            pos = room.get("position", [0, 0])
            x = _safe_float(pos[0], 0.0)
            y = _safe_float(pos[1], 0.0)
            w = _safe_float(room.get("width"), 0.0)
            h = _safe_float(room.get("height"), 0.0)
            name = str(room.get("name") or f"Room_{idx + 1}")

            if w <= 0 or h <= 0:
                print(f"[WARN] Skipping room '{name}' with non-positive size ({w} x {h}).")
                continue

            x1, y1, x2, y2 = x, y, x + w, y + h

            if bounds is not None:
                min_x, max_x, min_y, max_y = bounds
                cx1 = max(min_x, min(x1, max_x))
                cy1 = max(min_y, min(y1, max_y))
                cx2 = max(min_x, min(x2, max_x))
                cy2 = max(min_y, min(y2, max_y))
                if (cx1, cy1, cx2, cy2) != (x1, y1, x2, y2):
                    clamped_count += 1
                    print(
                        f"[WARN] Clamped '{name}' to outer wall bounds: "
                        f"x=[{x1:.2f}..{x2:.2f}]->[{cx1:.2f}..{cx2:.2f}], "
                        f"y=[{y1:.2f}..{y2:.2f}]->[{cy1:.2f}..{cy2:.2f}]"
                    )
                x1, y1, x2, y2 = cx1, cy1, cx2, cy2

            cw, ch = x2 - x1, y2 - y1
            if cw <= 0.1 or ch <= 0.1:
                print(f"[WARN] Skipping '{name}' (collapsed outside outer walls).")
                continue

            geometry["floors"].append(
                {
                    "name": name,
                    "x": round(x1, 3),
                    "y": round(y1, 3),
                    "width": round(cw, 3),
                    "height": round(ch, 3),
                    "thickness": self.floor_thickness,
                }
            )

        if clamped_count:
            print(f"[INFO] Clamped {clamped_count} room(s) to fit inside outer walls.")

        self._warn_floor_overlaps(geometry["floors"])

        # 3. Auto-generate interior partition walls from room edges if missing
        if auto_interior_walls and geometry["floors"]:
            if not self._has_interior_walls(geometry["walls"], bounds):
                interior_walls = self._derive_interior_walls(
                    geometry["floors"], geometry["walls"]
                )
                geometry["walls"].extend(interior_walls)
                print(
                    f"[INFO] Generated {len(interior_walls)} interior partition wall(s) from room boundaries."
                )

        # 4. Doors (unchanged placeholders for Fix #2)
        for door in plan_data.get("doors", []):
            pos = door.get("position", [0, 0])
            geometry["doors"].append(
                {
                    "x": _safe_float(pos[0], 0.0),
                    "y": _safe_float(pos[1], 0.0),
                    "width": _safe_float(door.get("width"), 0.9),
                    "height": 2.1,
                }
            )

        # 5. Windows (unchanged placeholders for Fix #2)
        for window in plan_data.get("windows", []):
            pos = window.get("position", [0, 0])
            geometry["windows"].append(
                {
                    "x": _safe_float(pos[0], 0.0),
                    "y": _safe_float(pos[1], 0.0),
                    "width": _safe_float(window.get("width"), 1.2),
                    "height": 1.5,
                }
            )

        return geometry

    @staticmethod
    def _get_outer_bounds(
        walls: List[Dict[str, Any]],
    ) -> Optional[Tuple[float, float, float, float]]:
        if not walls:
            return None
        xs: List[float] = []
        ys: List[float] = []
        for w in walls:
            xs.extend([w["start"][0], w["end"][0]])
            ys.extend([w["start"][1], w["end"][1]])
        return min(xs), max(xs), min(ys), max(ys)

    @staticmethod
    def _has_interior_walls(
        walls: List[Dict[str, Any]],
        bounds: Optional[Tuple[float, float, float, float]],
        tol: float = 0.25,
    ) -> bool:
        if bounds is None:
            return False
        min_x, max_x, min_y, max_y = bounds
        for w in walls:
            x1, y1 = w["start"][0], w["start"][1]
            x2, y2 = w["end"][0], w["end"][1]
            mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
            for px, py in ((x1, y1), (x2, y2), (mx, my)):
                if (min_x + tol) < px < (max_x - tol) and (min_y + tol) < py < (
                    max_y - tol
                ):
                    return True
        return False

    @staticmethod
    def _warn_floor_overlaps(
        floors: List[Dict[str, Any]], tol: float = 0.05
    ) -> None:
        overlaps = 0
        for i in range(len(floors)):
            a = floors[i]
            ax1, ay1 = a["x"], a["y"]
            ax2, ay2 = ax1 + a["width"], ay1 + a["height"]
            for j in range(i + 1, len(floors)):
                b = floors[j]
                bx1, by1 = b["x"], b["y"]
                bx2, by2 = bx1 + b["width"], by1 + b["height"]
                ox = min(ax2, bx2) - max(ax1, bx1)
                oy = min(ay2, by2) - max(ay1, by1)
                if ox > tol and oy > tol:
                    overlaps += 1
                    print(
                        f"[WARN] Room overlap: '{a['name']}' & '{b['name']}' "
                        f"({ox:.2f}m x {oy:.2f}m)"
                    )
        if overlaps:
            print(
                f"[WARN] {overlaps} overlapping room pair(s) detected. "
                "Partitions follow room boxes as returned by Step 1."
            )

    def _derive_interior_walls(
        self,
        floors: List[Dict[str, Any]],
        exterior_walls: List[Dict[str, Any]],
        min_len: float = 0.2,
        ext_tol: float = 0.25,
        cluster_tol: float = 0.15,
        gap_tol: float = 0.05,
    ) -> List[Dict[str, Any]]:
        ext_lines: Dict[str, List[Tuple[float, float, float]]] = {"H": [], "V": []}
        for w in exterior_walls:
            x1, y1 = w["start"][0], w["start"][1]
            x2, y2 = w["end"][0], w["end"][1]
            if abs(y2 - y1) <= 0.05:
                ext_lines["H"].append(((y1 + y2) / 2.0, min(x1, x2), max(x1, x2)))
            elif abs(x2 - x1) <= 0.05:
                ext_lines["V"].append(((x1 + x2) / 2.0, min(y1, y2), max(y1, y2)))

        candidates: Dict[str, List[Tuple[float, float, float]]] = {"H": [], "V": []}
        for f in floors:
            x1, y1 = f["x"], f["y"]
            x2, y2 = x1 + f["width"], y1 + f["height"]
            candidates["H"].append((y1, x1, x2))
            candidates["H"].append((y2, x1, x2))
            candidates["V"].append((x1, y1, y2))
            candidates["V"].append((x2, y1, y2))

        interior_walls: List[Dict[str, Any]] = []

        for orient in ("H", "V"):
            remaining: List[Tuple[float, float, float]] = []
            for coord, s, e in candidates[orient]:
                blockers = [
                    (bs, be)
                    for ec, bs, be in ext_lines[orient]
                    if abs(coord - ec) <= ext_tol
                ]
                for ps, pe in _subtract_intervals(s, e, blockers, min_len=min_len):
                    remaining.append((coord, ps, pe))

            # Group nearly collinear interior segments so shared edges become one wall
            remaining.sort(key=lambda item: item[0])
            clusters: List[List[Any]] = []
            for coord, s, e in remaining:
                if clusters and abs(coord - clusters[-1][0]) <= cluster_tol:
                    clusters[-1][1].append((s, e))
                else:
                    clusters.append([coord, [(s, e)]])

            for coord, intervals in clusters:
                for s, e in _merge_intervals(intervals, gap_tol=gap_tol):
                    length = e - s
                    if length < min_len:
                        continue
                    if orient == "H":
                        start = [round(s, 3), round(coord, 3), 0]
                        end = [round(e, 3), round(coord, 3), 0]
                    else:
                        start = [round(coord, 3), round(s, 3), 0]
                        end = [round(coord, 3), round(e, 3), 0]
                    interior_walls.append(
                        {
                            "start": start,
                            "end": end,
                            "length": round(length, 3),
                            "height": self.wall_height,
                            "thickness": self.interior_wall_thickness,
                            "kind": "interior",
                        }
                    )

        return interior_walls

    def save_geometry(
        self, geometry: Dict[str, Any], filename: str = "house_geometry.json"
    ) -> str:
        os.makedirs(Settings.OUTPUT_DIR, exist_ok=True)
        output_path = os.path.join(Settings.OUTPUT_DIR, filename)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(geometry, f, indent=2)
        return output_path
