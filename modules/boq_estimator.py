import math
from typing import Any, Dict, List, Optional

SQFT_PER_SQM = 10.7639
CUFT_PER_CUM = 35.3147

TIER_MULTIPLIERS = {
    "Economy": {"finish": 0.85, "mep": 0.90, "openings": 0.85, "labor": 0.90},
    "Standard": {"finish": 1.00, "mep": 1.00, "openings": 1.00, "labor": 1.00},
    "Premium": {"finish": 1.38, "mep": 1.25, "openings": 1.45, "labor": 1.18},
}


class BOQEstimator:
    def estimate(
        self,
        geometry: Dict[str, Any],
        mep_data: Optional[Dict[str, Any]] = None,
        finish_tier: str = "Standard",
        contingency_pct: float = 10.0,
    ) -> Dict[str, Any]:
        walls = geometry.get("walls", [])
        floors = geometry.get("floors", [])
        doors = geometry.get("doors", [])
        windows = geometry.get("windows", [])

        mult = TIER_MULTIPLIERS.get(finish_tier, TIER_MULTIPLIERS["Standard"])

        # 1. Footprint / Built-up Area
        xs, ys = [], []
        for w in walls:
            xs.extend([float(w["start"][0]), float(w["end"][0])])
            ys.extend([float(w["start"][1]), float(w["end"][1])])
        if xs and ys:
            footprint_m2 = (max(xs) - min(xs)) * (max(ys) - min(ys))
        else:
            footprint_m2 = sum(float(f.get("width", 0)) * float(f.get("height", 0)) for f in floors)
        footprint_m2 = max(footprint_m2, 1.0)
        footprint_sqft = footprint_m2 * SQFT_PER_SQM

        # 2. Openings Area
        door_area_m2 = sum(float(d.get("width", 0.9)) * float(d.get("height", 2.1)) for d in doors)
        win_area_m2 = sum(float(w.get("width", 1.2)) * float(w.get("height", 1.5)) for w in windows)
        total_openings_m2 = door_area_m2 + win_area_m2

        # 3. Wall Areas & Masonry Volume (net of openings)
        ext_wall_area = 0.0
        ext_wall_vol = 0.0
        int_wall_area = 0.0
        int_wall_vol = 0.0

        for w in walls:
            length = float(w.get("length", 0))
            if length <= 0:
                s, e = w["start"], w["end"]
                length = math.hypot(float(e[0]) - float(s[0]), float(e[1]) - float(s[1]))
            h = float(w.get("height", 3.0))
            t = float(w.get("thickness", 0.2))
            area = length * h
            if w.get("kind", "exterior") == "exterior":
                ext_wall_area += area
                ext_wall_vol += area * t
            else:
                int_wall_area += area
                int_wall_vol += area * t

        # Subtract window area from exterior walls and split doors across walls
        net_ext_area = max(0.0, ext_wall_area - win_area_m2 - door_area_m2 * 0.4)
        net_int_area = max(0.0, int_wall_area - door_area_m2 * 0.6)
        avg_ext_t = (ext_wall_vol / ext_wall_area) if ext_wall_area > 0 else 0.23
        avg_int_t = (int_wall_vol / int_wall_area) if int_wall_area > 0 else 0.12
        net_masonry_m3 = net_ext_area * avg_ext_t + net_int_area * avg_int_t

        # 4. Structural Concrete (Footing + Plinth + Columns/Beams + Roof Slab approx. 0.42 m³/m² built-up)
        slab_t = max((float(f.get("thickness", 0.15)) for f in floors), default=0.15)
        concrete_m3 = footprint_m2 * (slab_t + 0.28)

        # 5. Material Quantities (Thumb-rule Indian residential engineering ratios)
        cement_bags = round(concrete_m3 * 7.5 + net_masonry_m3 * 1.6 + (net_ext_area + net_int_area) * 2 * 0.12)
        steel_kg = round(footprint_sqft * 3.8)                          # ~3.8 kg/sq.ft residential RCC
        bricks_nos = round(net_masonry_m3 * 480)                        # ~480 standard clay bricks/m³
        sand_cuft = round((concrete_m3 * 0.45 + net_masonry_m3 * 0.28) * CUFT_PER_CUM)
        aggregate_cuft = round((concrete_m3 * 0.85) * CUFT_PER_CUM)

        tile_sqft = round(footprint_sqft * 1.12)                        # 12% skirting + wastage
        paint_sqft = round((2 * (net_ext_area + net_int_area) + footprint_m2) * SQFT_PER_SQM)
        paint_liters = round(paint_sqft / 95.0)                         # ~95 sq.ft/L (2 coats)

        mep_summary = (mep_data or {}).get("summary", {})
        plumbing_pts = int(mep_summary.get("water_fixtures", max(6, len(floors))))
        elec_pts = int(
            mep_summary.get("lights", 0)
            + mep_summary.get("fans", 0)
            + mep_summary.get("ac_points", 0)
            + mep_summary.get("power_16a", 0)
            + mep_summary.get("switchboards", 0)
        ) or max(25, len(floors) * 4)

        items: List[Dict[str, Any]] = [
            {"Category": "Structure", "Item": "OPC/PPC Cement (50 kg bag)", "Qty": cement_bags, "Unit": "Bags", "Rate_INR": 395.0},
            {"Category": "Structure", "Item": "Fe-550D TMT Steel", "Qty": steel_kg, "Unit": "kg", "Rate_INR": 66.0},
            {"Category": "Masonry", "Item": "Red Clay Bricks / Blocks (equiv.)", "Qty": bricks_nos, "Unit": "Nos", "Rate_INR": round(10.5 * (1.2 if finish_tier == "Premium" else 1.0), 1)},
            {"Category": "Structure", "Item": "M-Sand / Plastering Sand", "Qty": sand_cuft, "Unit": "cu.ft", "Rate_INR": 68.0},
            {"Category": "Structure", "Item": "20mm & 40mm Coarse Aggregate", "Qty": aggregate_cuft, "Unit": "cu.ft", "Rate_INR": 52.0},
            {"Category": "Finishes", "Item": "Flooring Tiles / Stone + Adhesive", "Qty": tile_sqft, "Unit": "sq.ft", "Rate_INR": round(115.0 * mult["finish"], 0)},
            {"Category": "Finishes", "Item": "Interior & Exterior Paint + Putty", "Qty": paint_liters, "Unit": "Liters", "Rate_INR": round(340.0 * mult["finish"], 0)},
            {"Category": "Openings", "Item": "Doors (Frames, Shutters & Hardware)", "Qty": max(1, len(doors)), "Unit": "Nos", "Rate_INR": round(18500.0 * mult["openings"], 0)},
            {"Category": "Openings", "Item": "Windows (Frames, Glass & Grills)", "Qty": round(max(1.0, win_area_m2 * SQFT_PER_SQM), 1), "Unit": "sq.ft", "Rate_INR": round(680.0 * mult["openings"], 0)},
            {"Category": "MEP", "Item": "Plumbing & Sanitary Package (CPVC/PVC + Fixtures)", "Qty": plumbing_pts, "Unit": "Points", "Rate_INR": round(14500.0 * mult["mep"], 0)},
            {"Category": "MEP", "Item": "Electrical Wiring, Conduits, DB & Switches", "Qty": elec_pts, "Unit": "Points", "Rate_INR": round(2400.0 * mult["mep"], 0)},
            {"Category": "Labor", "Item": "Civil, Masonry, Plastering & Finishing Labor", "Qty": round(footprint_sqft, 1), "Unit": "sq.ft", "Rate_INR": round(460.0 * mult["labor"], 0)},
        ]

        for row in items:
            row["Amount_INR"] = round(float(row["Qty"]) * float(row["Rate_INR"]), 0)

        subtotal = sum(r["Amount_INR"] for r in items)
        contingency = round(subtotal * (contingency_pct / 100.0), 0)
        grand_total = subtotal + contingency

        return {
            "finish_tier": finish_tier,
            "footprint_m2": round(footprint_m2, 2),
            "footprint_sqft": round(footprint_sqft, 1),
            "net_masonry_m3": round(net_masonry_m3, 2),
            "concrete_m3": round(concrete_m3, 2),
            "contingency_pct": contingency_pct,
            "subtotal_inr": subtotal,
            "contingency_inr": contingency,
            "grand_total_inr": grand_total,
            "rate_per_sqft_inr": round(grand_total / footprint_sqft, 0),
            "items": items,
        }
