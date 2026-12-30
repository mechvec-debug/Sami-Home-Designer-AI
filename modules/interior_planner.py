import json
import math
from typing import Any, Dict, List, Optional, Tuple

from engine.model_router import ModelRouter

ROOM_PRESETS = [
    "bedroom",
    "living_hall",
    "kitchen",
    "bathroom",
    "courtyard",
    "staircase",
    "foyer",
    "dining",
    "study",
    "empty",
]

INTERIOR_THEMES: Dict[str, Dict[str, List[float]]] = {
    "Warm Modern": {
        "wood": [0.46, 0.28, 0.15, 1.0],
        "fabric": [0.76, 0.72, 0.65, 1.0],
        "accent": [0.22, 0.42, 0.48, 1.0],
        "stone": [0.85, 0.83, 0.79, 1.0],
        "metal": [0.20, 0.22, 0.24, 1.0],
        "rug": [0.68, 0.56, 0.44, 1.0],
        "ceramic": [0.94, 0.94, 0.93, 1.0],
        "water": [0.20, 0.62, 0.78, 0.85],
        "foliage": [0.20, 0.46, 0.22, 1.0],
    },
    "Heritage Brick & Wood": {
        "wood": [0.32, 0.17, 0.09, 1.0],
        "fabric": [0.80, 0.73, 0.60, 1.0],
        "accent": [0.72, 0.54, 0.20, 1.0],  # Warm brass / gold accent
        "stone": [0.78, 0.72, 0.63, 1.0],
        "metal": [0.68, 0.52, 0.22, 1.0],
        "rug": [0.56, 0.22, 0.18, 1.0],     # Heritage crimson rug
        "ceramic": [0.95, 0.93, 0.89, 1.0],
        "water": [0.16, 0.56, 0.72, 0.85],
        "foliage": [0.18, 0.42, 0.18, 1.0],
    },
    "Minimalist Light": {
        "wood": [0.68, 0.56, 0.42, 1.0],
        "fabric": [0.84, 0.84, 0.82, 1.0],
        "accent": [0.35, 0.45, 0.40, 1.0],
        "stone": [0.90, 0.90, 0.89, 1.0],
        "metal": [0.30, 0.31, 0.33, 1.0],
        "rug": [0.75, 0.74, 0.70, 1.0],
        "ceramic": [0.96, 0.96, 0.96, 1.0],
        "water": [0.28, 0.68, 0.82, 0.85],
        "foliage": [0.26, 0.50, 0.28, 1.0],
    },
}


def classify_room(name: str) -> str:
    n = (name or "").lower()
    if any(k in n for k in ("courtyard", "sahn", "atrium", "patio", "garden")):
        return "courtyard"
    if any(k in n for k in ("stair", "elevator", "lift")):
        return "staircase"
    if any(k in n for k in ("bath", "ensuite", "toilet", "wc", "washroom", "powder")):
        return "bathroom"
    if any(k in n for k in ("kitchen", "pantry", "utility")):
        return "kitchen"
    if any(k in n for k in ("bed", "suite", "master", "guest")):
        return "bedroom"
    if any(k in n for k in ("dining", "dinning")):
        return "dining"
    if any(k in n for k in ("foyer", "entrance", "entry", "porch", "lobby")):
        return "foyer"
    if any(k in n for k in ("hall", "living", "lounge", "family", "ibadath", "drawing")):
        return "living_hall"
    if any(k in n for k in ("study", "office", "library", "work")):
        return "study"
    return "living_hall"


def _boxes_overlap(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float], pad: float = 0.05) -> bool:
    return (a[0] < b[2] + pad and a[2] > b[0] - pad and a[1] < b[3] + pad and a[3] > b[1] - pad)


def _best_free_zone(
    room_box: Tuple[float, float, float, float],
    blockers: List[Tuple[float, float, float, float]],
) -> Tuple[float, float, float, float]:
    """If a courtyard sits inside a larger hall, pick the largest clear sub-rectangle."""
    x1, y1, x2, y2 = room_box
    candidates = [room_box]
    for bx1, by1, bx2, by2 in blockers:
        next_cands = []
        for cx1, cy1, cx2, cy2 in candidates:
            if not _boxes_overlap((cx1, cy1, cx2, cy2), (bx1, by1, bx2, by2), pad=0.0):
                next_cands.append((cx1, cy1, cx2, cy2))
                continue
            if cx1 < bx1:
                next_cands.append((cx1, cy1, bx1, cy2))
            if cx2 > bx2:
                next_cands.append((bx2, cy1, cx2, cy2))
            if cy1 < by1:
                next_cands.append((cx1, cy1, cx2, by1))
            if cy2 > by2:
                next_cands.append((cx1, by2, cx2, cy2))
        candidates = [c for c in next_cands if (c[2] - c[0]) >= 1.2 and (c[3] - c[1]) >= 1.2]
    if not candidates:
        return room_box
    return max(candidates, key=lambda c: (c[2] - c[0]) * (c[3] - c[1]))


class InteriorPlanner:
    def __init__(self, router: Optional[ModelRouter] = None) -> None:
        self.router = router

    def build_default_room_config(self, geometry: Dict[str, Any]) -> List[Dict[str, Any]]:
        configs = []
        for idx, fl in enumerate(geometry.get("floors", [])):
            name = fl.get("name") or f"Room_{idx + 1}"
            configs.append(
                {
                    "index": idx,
                    "name": name,
                    "preset": classify_room(name),
                    "density": "Standard",
                    "width": round(float(fl.get("width", 0)), 2),
                    "height": round(float(fl.get("height", 0)), 2),
                }
            )
        return configs

    def generate_interior_plan(
        self,
        geometry: Dict[str, Any],
        room_configs: List[Dict[str, Any]],
        theme: str = "Warm Modern",
    ) -> Dict[str, Any]:
        floors = geometry.get("floors", [])
        doors = geometry.get("doors", [])
        preset_map = {cfg["index"]: cfg for cfg in room_configs}

        # Collect courtyard footprints so surrounding halls never place sofas in the fountain
        courtyard_boxes: List[Tuple[float, float, float, float]] = []
        for idx, fl in enumerate(floors):
            cfg = preset_map.get(idx, {})
            if cfg.get("preset", classify_room(fl.get("name", ""))) == "courtyard":
                x, y = float(fl["x"]), float(fl["y"])
                courtyard_boxes.append((x, y, x + float(fl["width"]), y + float(fl["height"])))

        items: List[Dict[str, Any]] = []
        room_summaries: List[Dict[str, Any]] = []

        for idx, fl in enumerate(floors):
            cfg = preset_map.get(idx, {})
            name = cfg.get("name") or fl.get("name") or f"Room_{idx + 1}"
            preset = cfg.get("preset") or classify_room(name)
            density = cfg.get("density", "Standard")

            if preset == "empty":
                room_summaries.append({"room": name, "preset": preset, "items": 0})
                continue

            x = float(fl["x"])
            y = float(fl["y"])
            w = float(fl["width"])
            d = float(fl["height"])
            z0 = float(fl.get("thickness", 0.15))

            zone = (x, y, x + w, y + d)
            if preset != "courtyard" and courtyard_boxes:
                zone = _best_free_zone(zone, courtyard_boxes)

            # Inner margin so furniture clears walls cleanly
            margin = 0.28
            zx1, zy1, zx2, zy2 = zone[0] + margin, zone[1] + margin, zone[2] - margin, zone[3] - margin
            zw, zd = zx2 - zx1, zy2 - zy1
            if zw < 0.8 or zd < 0.8:
                room_summaries.append({"room": name, "preset": preset, "items": 0})
                continue

            room_items = self._layout_room(name, preset, density, zx1, zy1, zw, zd, z0)

            # Drop items colliding directly with door clearance zones
            filtered = []
            for it in room_items:
                if it["type"] in ("rug", "stairs", "fountain"):
                    filtered.append(it)
                    continue
                if self._hits_door(it, doors):
                    continue
                filtered.append(it)

            items.extend(filtered)
            room_summaries.append({"room": name, "preset": preset, "items": len(filtered)})

        return {
            "theme": theme,
            "palette": INTERIOR_THEMES.get(theme, INTERIOR_THEMES["Warm Modern"]),
            "room_summaries": room_summaries,
            "items": items,
        }

    @staticmethod
    def _hits_door(item: Dict[str, Any], doors: List[Dict[str, Any]], clearance: float = 0.55) -> bool:
        ix, iy = item["x"], item["y"]
        hw, hd = item["w"] / 2.0, item["d"] / 2.0
        for dr in doors:
            dx, dy = float(dr.get("x", -999)), float(dr.get("y", -999))
            if (ix - hw - clearance) <= dx <= (ix + hw + clearance) and (iy - hd - clearance) <= dy <= (iy + hd + clearance):
                return True
        return False

    @staticmethod
    def _item(
        room: str,
        item_type: str,
        label: str,
        x: float,
        y: float,
        z: float,
        w: float,
        d: float,
        h: float,
        angle: float = 0.0,
    ) -> Dict[str, Any]:
        return {
            "room": room,
            "type": item_type,
            "label": label,
            "x": round(x, 3),
            "y": round(y, 3),
            "z": round(z, 3),
            "w": round(max(0.2, w), 3),
            "d": round(max(0.2, d), 3),
            "h": round(max(0.02, h), 3),
            "angle": round(angle, 4),
        }

    def _layout_room(
        self,
        name: str,
        preset: str,
        density: str,
        x1: float,
        y1: float,
        w: float,
        d: float,
        z0: float,
    ) -> List[Dict[str, Any]]:
        cx, cy = x1 + w / 2.0, y1 + d / 2.0
        out: List[Dict[str, Any]] = []

        if preset == "bedroom":
            bed_w = min(1.85, w * 0.58)
            bed_d = min(2.05, d * 0.62)
            bed_y = y1 + d - bed_d / 2.0 - 0.05
            out.append(self._item(name, "bed", "Bed", cx, bed_y, z0, bed_w, bed_d, 0.55, 0.0))
            if density != "Minimal" and w >= bed_w + 1.0:
                nt_w = 0.45
                nt_y = y1 + d - 0.28
                out.append(self._item(name, "side_table", "Nightstand L", cx - bed_w / 2.0 - 0.30, nt_y, z0, nt_w, 0.42, 0.52))
                out.append(self._item(name, "side_table", "Nightstand R", cx + bed_w / 2.0 + 0.30, nt_y, z0, nt_w, 0.42, 0.52))
            if d >= 2.8:
                wd_w = min(1.8, w * 0.55)
                out.append(self._item(name, "wardrobe", "Wardrobe", x1 + wd_w / 2.0 + 0.05, y1 + 0.32, z0, wd_w, 0.58, 2.25))
            if density == "Rich":
                out.append(self._item(name, "rug", "Area Rug", cx, bed_y - 0.15, z0, min(bed_w + 0.8, w * 0.85), min(bed_d + 0.5, d * 0.75), 0.02))

        elif preset == "living_hall":
            sofa_w = min(2.6, w * 0.52)
            sofa_d = 0.90
            sofa_y = y1 + d - sofa_d / 2.0 - 0.20
            out.append(self._item(name, "sofa", "Main Sofa", cx, sofa_y, z0, sofa_w, sofa_d, 0.85, 0.0))
            if d >= 2.6:
                ct_w = min(1.3, sofa_w * 0.55)
                ct_y = sofa_y - sofa_d / 2.0 - 0.65
                out.append(self._item(name, "coffee_table", "Coffee Table", cx, ct_y, z0, ct_w, 0.70, 0.42))
                out.append(self._item(name, "rug", "Hall Rug", cx, ct_y + 0.1, z0, min(sofa_w + 0.7, w * 0.75), min(2.2, d * 0.55), 0.02))
            if d >= 3.2:
                tv_w = min(2.0, w * 0.48)
                out.append(self._item(name, "tv_unit", "Media Console", cx, y1 + 0.28, z0, tv_w, 0.45, 0.55))
            if density != "Minimal" and w >= sofa_w + 1.8 and d >= 2.6:
                out.append(self._item(name, "armchair", "Lounge Chair L", cx - sofa_w / 2.0 - 0.65, sofa_y - 0.95, z0, 0.82, 0.82, 0.82, math.pi / 2.0))
                if density == "Rich":
                    out.append(self._item(name, "armchair", "Lounge Chair R", cx + sofa_w / 2.0 + 0.65, sofa_y - 0.95, z0, 0.82, 0.82, 0.82, -math.pi / 2.0))

        elif preset == "kitchen":
            cnt_d = 0.62
            cnt_w = max(1.2, w - 0.10)
            out.append(self._item(name, "counter", "Main Counter & Sink", cx, y1 + d - cnt_d / 2.0, z0, cnt_w, cnt_d, 0.88))
            if d >= 2.2:
                side_d = max(1.0, d - cnt_d - 0.90)
                out.append(self._item(name, "counter", "Side Counter", x1 + w - cnt_d / 2.0, y1 + d - cnt_d - side_d / 2.0, z0, cnt_d, side_d, 0.88))
            if w >= 1.8 and d >= 1.8:
                out.append(self._item(name, "fridge", "Refrigerator", x1 + 0.42, y1 + 0.42, z0, 0.75, 0.72, 1.85))
            if density == "Rich" and w >= 3.0 and d >= 3.0:
                out.append(self._item(name, "island", "Kitchen Island", cx - 0.2, cy - 0.25, z0, min(1.5, w * 0.42), 0.75, 0.88))

        elif preset == "bathroom":
            van_w = min(1.1, w * 0.55)
            out.append(self._item(name, "vanity", "Vanity & Basin", x1 + van_w / 2.0 + 0.05, y1 + d - 0.28, z0, van_w, 0.50, 0.85))
            out.append(self._item(name, "wc", "WC", x1 + w - 0.35, y1 + d - 0.40, z0, 0.42, 0.66, 0.78))
            if d >= 1.7 and w >= 1.4:
                sh_s = min(1.05, w * 0.48, d * 0.48)
                out.append(self._item(name, "shower", "Shower Enclosure", x1 + sh_s / 2.0, y1 + sh_s / 2.0, z0, sh_s, sh_s, 2.05))

        elif preset == "courtyard":
            f_s = min(1.6, w * 0.42, d * 0.42)
            out.append(self._item(name, "fountain", "Central Fountain (Sahn)", cx, cy, z0, f_s, f_s, 0.45))
            if density != "Minimal" and w >= 2.4 and d >= 2.4:
                for px, py, tag in [
                    (x1 + 0.35, y1 + 0.35, "Planter SW"),
                    (x1 + w - 0.35, y1 + 0.35, "Planter SE"),
                    (x1 + 0.35, y1 + d - 0.35, "Planter NW"),
                    (x1 + w - 0.35, y1 + d - 0.35, "Planter NE"),
                ]:
                    out.append(self._item(name, "planter", tag, px, py, z0, 0.55, 0.55, 0.65))

        elif preset == "staircase":
            st_w = min(1.25, w * 0.52)
            st_d = min(2.8, d * 0.82)
            out.append(self._item(name, "stairs", "Stair Flight", x1 + st_w / 2.0 + 0.05, cy, z0, st_w, st_d, 2.8))
            if w >= 2.2:
                el_w = min(1.3, w - st_w - 0.35)
                el_d = min(1.4, d * 0.60)
                if el_w >= 0.85:
                    out.append(self._item(name, "elevator", "Elevator Core", x1 + w - el_w / 2.0 - 0.05, cy, z0, el_w, el_d, 2.85))

        elif preset == "foyer":
            out.append(self._item(name, "console", "Foyer Console", cx, y1 + d - 0.25, z0, min(1.5, w * 0.5), 0.40, 0.85))
            if density != "Minimal" and w >= 2.2:
                out.append(self._item(name, "bench", "Entry Bench", x1 + 0.65, y1 + 0.32, z0, min(1.2, w * 0.35), 0.45, 0.48))
                out.append(self._item(name, "planter", "Entry Plant", x1 + w - 0.35, y1 + d - 0.35, z0, 0.45, 0.45, 0.85))

        elif preset == "dining":
            tw = min(1.8, w * 0.55)
            td = min(1.0, d * 0.45)
            out.append(self._item(name, "dining_table", "Dining Table", cx, cy, z0, tw, td, 0.76))

        elif preset == "study":
            out.append(self._item(name, "desk", "Study Desk", cx, y1 + d - 0.42, z0, min(1.5, w * 0.55), 0.70, 0.75))
            if density != "Minimal":
                out.append(self._item(name, "wardrobe", "Bookshelf", x1 + 0.32, cy, z0, 0.40, min(1.5, d * 0.55), 2.1))

        return out

    def generate_ai_styling_notes(
        self,
        room_configs: List[Dict[str, Any]],
        theme: str,
        provider_id: Optional[str] = None,
        model: Optional[str] = None,
    ) -> Tuple[str, str]:
        """Optional AI interior design specification via ModelRouter."""
        if self.router is None:
            self.router = ModelRouter()
        prompt = (
            f"Create concise, practical room-by-room interior styling notes for a residence in theme '{theme}'.\n"
            f"Rooms: {json.dumps(room_configs)}\n"
            "For each room give 1 line covering flooring, wall paint/accent, and lighting tip. Keep total under 220 words."
        )
        text, pid, mdl = self.router.generate_text(
            prompt=prompt,
            system_prompt="You are a concise residential interior architect. Use clean bullet points.",
            task="summary",
            provider_id=provider_id,
            model=model,
        )
        return text, f"{pid} / {mdl}"
