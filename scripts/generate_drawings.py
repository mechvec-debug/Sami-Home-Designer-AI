#!/usr/bin/env python3
"""
Sami Home Designer - 2D Architectural Drawing Sheet Generator (A3 PDF)

Usage:
    python scripts/generate_drawings.py
    python scripts/generate_drawings.py --input ./output/house_geometry.json --output ./output/architectural_drawings.pdf
"""

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import Arc, Polygon, Rectangle

SQFT_PER_SQM = 10.7639
SHEET_SIZE_A3_IN = (16.54, 11.69)  # Landscape A3 in inches


def prepare_walls(raw_walls):
    walls = []
    for idx, w in enumerate(raw_walls):
        s, e = w["start"], w["end"]
        x1, y1 = float(s[0]), float(s[1])
        z1 = float(s[2]) if len(s) > 2 else 0.0
        x2, y2 = float(e[0]), float(e[1])
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length <= 1e-4:
            continue
        walls.append(
            {
                "idx": idx,
                "x1": x1,
                "y1": y1,
                "z1": z1,
                "x2": x2,
                "y2": y2,
                "length": length,
                "ux": dx / length,
                "uy": dy / length,
                "nx": -dy / length,
                "ny": dx / length,
                "angle": math.atan2(dy, dx),
                "height": float(w.get("height", 3.0)),
                "thickness": float(w.get("thickness", 0.2)),
                "kind": w.get("kind", "wall"),
                "openings": [],
            }
        )
    return walls


def snap_opening(opening, walls, op_kind, idx, snap_tol=1.0, window_sill=1.0, min_gap=0.05):
    ox = float(opening.get("x", 0.0))
    oy = float(opening.get("y", 0.0))
    op_w = float(opening.get("width", 0.9 if op_kind == "door" else 1.2))
    op_h = float(opening.get("height", 2.1 if op_kind == "door" else 1.5))
    if op_w <= 0.1 or op_h <= 0.2:
        return None

    candidates = []
    for wall in walls:
        t_raw = (ox - wall["x1"]) * wall["ux"] + (oy - wall["y1"]) * wall["uy"]
        t_clamped = max(0.0, min(wall["length"], t_raw))
        px = wall["x1"] + t_clamped * wall["ux"]
        py = wall["y1"] + t_clamped * wall["uy"]
        dist = math.hypot(ox - px, oy - py)
        if dist > snap_tol:
            continue
        fits_penalty = 0 if wall["length"] >= op_w + 0.04 else 1
        kind_penalty = 0 if (op_kind != "window" or wall["kind"] == "exterior") else 1
        end_clearance = min(t_clamped, wall["length"] - t_clamped)
        dist_bucket = round(dist / (0.1 if op_kind == "window" else 0.02))
        score = (fits_penalty, kind_penalty, dist_bucket, -end_clearance)
        candidates.append((score, t_clamped, wall))

    if not candidates:
        return None

    candidates.sort(key=lambda item: item[0])
    _, t_clamped, wall = candidates[0]
    if wall["length"] < op_w + 0.04:
        return None

    margin = min(0.15, (wall["length"] - op_w) / 2.0)
    t_center = max(op_w / 2.0 + margin, min(wall["length"] - op_w / 2.0 - margin, t_clamped))
    t0, t1 = t_center - op_w / 2.0, t_center + op_w / 2.0

    for ex in wall["openings"]:
        if t0 < ex["t1"] + min_gap and t1 > ex["t0"] - min_gap:
            return None

    z1 = wall["z1"]
    wall_top = z1 + wall["height"]
    if op_kind == "door":
        zb, zt = z1, min(wall_top - 0.05, z1 + op_h)
    else:
        zb = max(z1 + 0.1, min(wall_top - 0.3, z1 + window_sill))
        zt = min(wall_top - 0.05, zb + op_h)

    if zt - zb < 0.2:
        return None

    op = {
        "kind": op_kind,
        "idx": idx,
        "t0": t0,
        "t1": t1,
        "width": round(t1 - t0, 2),
        "height": round(zt - zb, 2),
        "zb": round(zb, 2),
        "zt": round(zt, 2),
        "p0": (wall["x1"] + t0 * wall["ux"], wall["y1"] + t0 * wall["uy"]),
        "p1": (wall["x1"] + t1 * wall["ux"], wall["y1"] + t1 * wall["uy"]),
        "wall": wall,
        "tag": "",
    }
    wall["openings"].append(op)
    return op


def assign_schedule_tags(openings):
    type_map = {"door": {}, "window": {}}
    grouped = defaultdict(list)

    for op in sorted(openings, key=lambda o: (o["kind"], -o["width"], -o["height"], o["zb"])):
        key = (op["width"], op["height"], op["zb"])
        prefix = "D" if op["kind"] == "door" else "W"
        if key not in type_map[op["kind"]]:
            type_map[op["kind"]][key] = f"{prefix}{len(type_map[op['kind']]) + 1}"
        op["tag"] = type_map[op["kind"]][key]
        grouped[(op["kind"], op["tag"], key)].append(op)

    schedule = []
    for (kind, tag, (w, h, zb)), items in sorted(
        grouped.items(), key=lambda kv: (0 if kv[0][0] == "door" else 1, kv[0][1])
    ):
        schedule.append(
            {
                "tag": tag,
                "type": "Door" if kind == "door" else "Window",
                "width": w,
                "height": h,
                "sill": zb,
                "lintel": round(zb + h, 2),
                "qty": len(items),
            }
        )
    return schedule


def get_bounds(walls, floors):
    xs, ys = [], []
    for w in walls:
        xs.extend([w["x1"], w["x2"]])
        ys.extend([w["y1"], w["y2"]])
    for f in floors:
        xs.extend([f["x"], f["x"] + f["width"]])
        ys.extend([f["y"], f["y"] + f["height"]])
    return min(xs), max(xs), min(ys), max(ys)


def add_title_block(fig, sheet_no, sheet_title, project_name="Sami Home Designer AI", note=""):
    # Subtle outer sheet border
    border = Rectangle(
        (0.015, 0.02), 0.97, 0.96, transform=fig.transFigure,
        fill=False, edgecolor="#333333", linewidth=1.2
    )
    fig.patches.append(border)

    # Bottom title strip
    strip = Rectangle(
        (0.015, 0.02), 0.97, 0.075, transform=fig.transFigure,
        facecolor="#F4F4F1", edgecolor="#333333", linewidth=1.0
    )
    fig.patches.append(strip)

    fig.text(0.03, 0.062, f"{project_name.upper()}  |  {sheet_title.upper()}",
             fontsize=11, fontweight="bold", color="#1E1E1E")
    subtitle = note or "Preliminary concept drawing from 2D AI extraction — verify dimensions before construction"
    fig.text(0.03, 0.036, subtitle, fontsize=7.5, color="#555555")
    fig.text(0.86, 0.056, f"SHEET {sheet_no}", fontsize=11, fontweight="bold", color="#1E1E1E")
    fig.text(0.86, 0.035, "UNITS: METERS (ft² noted)", fontsize=7.5, color="#444444")


def draw_dim_h(ax, x0, x1, y, text, color="#333333"):
    ax.annotate(
        "", xy=(x0, y), xytext=(x1, y),
        arrowprops=dict(arrowstyle="<|-|>", color=color, lw=0.8),
        annotation_clip=False,
    )
    ax.text((x0 + x1) / 2, y + 0.14, text, ha="center", va="bottom", fontsize=7.5, color=color)


def draw_dim_v(ax, y0, y1, x, text, color="#333333"):
    ax.annotate(
        "", xy=(x, y0), xytext=(x, y1),
        arrowprops=dict(arrowstyle="<|-|>", color=color, lw=0.8),
        annotation_clip=False,
    )
    ax.text(x - 0.18, (y0 + y1) / 2, text, ha="right", va="center", rotation=90, fontsize=7.5, color=color)


def draw_sheet_floor_plan(pdf, walls, floors, openings, bounds):
    min_x, max_x, min_y, max_y = bounds
    cx_b, cy_b = (min_x + max_x) / 2.0, (min_y + max_y) / 2.0
    y_cut = cy_b

    fig = plt.figure(figsize=SHEET_SIZE_A3_IN)
    ax = fig.add_axes([0.05, 0.12, 0.90, 0.82])
    ax.set_aspect("equal", adjustable="box")
    ax.axis("off")

    room_palette = ["#F9F7F2", "#F1F5F8", "#F4F6F0", "#F9F3EE", "#F3F2F8"]

    # 1. Room fills & labels
    for idx, f in enumerate(floors):
        rect = Rectangle(
            (f["x"], f["y"]), f["width"], f["height"],
            facecolor=room_palette[idx % len(room_palette)],
            edgecolor="#CCCCCC", linewidth=0.6, zorder=1
        )
        ax.add_patch(rect)
        area_m2 = f["width"] * f["height"]
        area_ft2 = area_m2 * SQFT_PER_SQM
        label = f.get("name", f"Room {idx + 1}")
        ax.text(
            f["x"] + f["width"] / 2.0,
            f["y"] + f["height"] / 2.0,
            f"{label}\n{f['width']:.2f} × {f['height']:.2f} m\n{area_m2:.1f} m² ({area_ft2:.0f} ft²)",
            ha="center", va="center", fontsize=6.8, color="#2C2C2C", zorder=5,
        )

    # 2. Walls (extend exterior ends by thickness/2 so corners close cleanly)
    for w in walls:
        ht = w["thickness"] / 2.0
        ext = ht if w["kind"] == "exterior" else 0.0
        x1 = w["x1"] - w["ux"] * ext
        y1 = w["y1"] - w["uy"] * ext
        x2 = w["x2"] + w["ux"] * ext
        y2 = w["y2"] + w["uy"] * ext
        pts = [
            (x1 - w["nx"] * ht, y1 - w["ny"] * ht),
            (x2 - w["nx"] * ht, y2 - w["ny"] * ht),
            (x2 + w["nx"] * ht, y2 + w["ny"] * ht),
            (x1 + w["nx"] * ht, y1 + w["ny"] * ht),
        ]
        fill = "#2B2B2B" if w["kind"] == "exterior" else "#646464"
        ax.add_patch(Polygon(pts, closed=True, facecolor=fill, edgecolor="#111111", linewidth=0.5, zorder=2))

    # 3. Openings (white mask + door swing / window glass + tag)
    for op in openings:
        w = op["wall"]
        ht = w["thickness"] / 2.0 + 0.025
        px0, py0 = op["p0"]
        px1, py1 = op["p1"]
        mask_pts = [
            (px0 - w["nx"] * ht, py0 - w["ny"] * ht),
            (px1 - w["nx"] * ht, py1 - w["ny"] * ht),
            (px1 + w["nx"] * ht, py1 + w["ny"] * ht),
            (px0 + w["nx"] * ht, py0 + w["ny"] * ht),
        ]
        ax.add_patch(Polygon(mask_pts, closed=True, facecolor="white", edgecolor="#111111", linewidth=0.5, zorder=3))

        mx, my = (px0 + px1) / 2.0, (py0 + py1) / 2.0
        deg = math.degrees(w["angle"])
        if op["kind"] == "door":
            r = op["width"]
            dot = (cx_b - mx) * w["nx"] + (cy_b - my) * w["ny"]
            sign = 1.0 if dot >= 0 else -1.0
            lx, ly = px0 + sign * w["nx"] * r, py0 + sign * w["ny"] * r
            ax.plot([px0, lx], [py0, ly], color="#7A4B2A", linewidth=1.3, zorder=4)
            t1, t2 = (deg, deg + 90) if sign > 0 else (deg - 90, deg)
            ax.add_patch(Arc((px0, py0), 2 * r, 2 * r, angle=0, theta1=t1, theta2=t2,
                             color="#7A4B2A", linewidth=0.8, linestyle="--", zorder=4))
            ax.text(mx + sign * w["nx"] * 0.35, my + sign * w["ny"] * 0.35,
                    op["tag"], ha="center", va="center", fontsize=6.5, fontweight="bold",
                    color="#7A4B2A", zorder=6)
        else:
            for frac in (-0.3, 0.3):
                ox, oy = w["nx"] * (w["thickness"] * frac), w["ny"] * (w["thickness"] * frac)
                ax.plot([px0 + ox, px1 + ox], [py0 + oy, py1 + oy],
                        color="#2A6F97", linewidth=1.0, zorder=4)
            # Place window tag slightly outside building
            out_sign = -1.0 if ((cx_b - mx) * w["nx"] + (cy_b - my) * w["ny"]) >= 0 else 1.0
            ax.text(mx + out_sign * w["nx"] * 0.45, my + out_sign * w["ny"] * 0.45,
                    op["tag"], ha="center", va="center", fontsize=6.5, fontweight="bold",
                    color="#1E4E6E", zorder=6)

    # 4. Section A-A cut line
    ax.plot([min_x - 1.1, max_x + 1.1], [y_cut, y_cut],
            color="#B03A2E", linewidth=0.9, linestyle=(0, (6, 3, 1.5, 3)), zorder=6)
    for tx in (min_x - 1.25, max_x + 1.25):
        ax.text(tx, y_cut, "A", ha="center", va="center", fontsize=9, fontweight="bold",
                color="#B03A2E", bbox=dict(boxstyle="circle,pad=0.25", fc="white", ec="#B03A2E"))

    # 5. Overall dimensions & extension lines
    dim_y = min_y - 0.9
    ax.plot([min_x, min_x], [min_y - 0.15, dim_y - 0.1], color="#777777", lw=0.5)
    ax.plot([max_x, max_x], [min_y - 0.15, dim_y - 0.1], color="#777777", lw=0.5)
    draw_dim_h(ax, min_x, max_x, dim_y, f"Overall Width: {max_x - min_x:.2f} m ({(max_x - min_x) * 3.28084:.1f} ft)")

    dim_x = min_x - 0.9
    ax.plot([min_x - 0.15, dim_x - 0.1], [min_y, min_y], color="#777777", lw=0.5)
    ax.plot([min_x - 0.15, dim_x - 0.1], [max_y, max_y], color="#777777", lw=0.5)
    draw_dim_v(ax, min_y, max_y, dim_x, f"Overall Depth: {max_y - min_y:.2f} m ({(max_y - min_y) * 3.28084:.1f} ft)")

    # 6. North arrow
    nx, ny = max_x + 1.35, max_y - 0.2
    ax.annotate("", xy=(nx, ny + 0.9), xytext=(nx, ny - 0.2),
                arrowprops=dict(arrowstyle="-|>", color="#1E1E1E", lw=1.6))
    ax.text(nx, ny + 1.05, "N", ha="center", va="bottom", fontsize=10, fontweight="bold")

    pad = 2.0
    ax.set_xlim(min_x - pad, max_x + pad)
    ax.set_ylim(min_y - pad, max_y + pad)

    add_title_block(fig, "A-01", "Dimensioned Floor Plan")
    pdf.savefig(fig)
    plt.close(fig)


def draw_sheet_elevations(pdf, walls, openings, bounds, slab_t):
    min_x, max_x, min_y, max_y = bounds
    wall_h = max((w["height"] for w in walls), default=3.0)
    tol = 0.65

    views = [
        ("SOUTH (FRONT) ELEVATION", "south", max_x - min_x),
        ("NORTH (REAR) ELEVATION", "north", max_x - min_x),
        ("WEST (LEFT) ELEVATION", "west", max_y - min_y),
        ("EAST (RIGHT) ELEVATION", "east", max_y - min_y),
    ]

    fig, axes = plt.subplots(2, 2, figsize=SHEET_SIZE_A3_IN)
    fig.subplots_adjust(left=0.06, right=0.96, top=0.91, bottom=0.14, wspace=0.18, hspace=0.35)

    for ax, (title, face, span) in zip(axes.flat, views):
        ax.set_aspect("equal", adjustable="box")
        # Ground line, plinth/floor slab, exterior wall facade, roof slab line
        ax.plot([-1.0, span + 1.0], [-slab_t, -slab_t], color="#333333", lw=1.2)
        ax.add_patch(Rectangle((0, -slab_t), span, slab_t, facecolor="#CCCCCC", edgecolor="#333333", lw=0.7))
        ax.add_patch(Rectangle((0, 0), span, wall_h, facecolor="#F5F3EE", edgecolor="#222222", lw=1.1))
        ax.add_patch(Rectangle((-0.2, wall_h), span + 0.4, 0.15, facecolor="#D6D3CB", edgecolor="#222222", lw=0.9))

        for op in openings:
            w = op["wall"]
            if w["kind"] != "exterior":
                continue
            mid_x, mid_y = (w["x1"] + w["x2"]) / 2.0, (w["y1"] + w["y2"]) / 2.0
            (x0, y0), (x1, y1) = op["p0"], op["p1"]

            if face == "south" and abs(w["uy"]) < 0.3 and abs(mid_y - min_y) <= tol:
                u0, u1 = x0 - min_x, x1 - min_x
            elif face == "north" and abs(w["uy"]) < 0.3 and abs(mid_y - max_y) <= tol:
                u0, u1 = max_x - x0, max_x - x1
            elif face == "west" and abs(w["ux"]) < 0.3 and abs(mid_x - min_x) <= tol:
                u0, u1 = max_y - y0, max_y - y1
            elif face == "east" and abs(w["ux"]) < 0.3 and abs(mid_x - max_x) <= tol:
                u0, u1 = y0 - min_y, y1 - min_y
            else:
                continue

            lo, hi = min(u0, u1), max(u0, u1)
            if op["kind"] == "door":
                ax.add_patch(Rectangle((lo, op["zb"]), hi - lo, op["height"],
                                       facecolor="#9D7452", edgecolor="#3B2514", lw=1.1))
                ax.plot([(lo + hi) / 2, (lo + hi) / 2], [op["zb"], op["zt"]], color="#3B2514", lw=0.7)
            else:
                ax.add_patch(Rectangle((lo, op["zb"]), hi - lo, op["height"],
                                       facecolor="#B8D9EC", edgecolor="#2A343B", lw=1.1))
                ax.plot([(lo + hi) / 2, (lo + hi) / 2], [op["zb"], op["zt"]], color="#2A343B", lw=0.7)
                ax.plot([lo, hi], [(op["zb"] + op["zt"]) / 2, (op["zb"] + op["zt"]) / 2], color="#2A343B", lw=0.7)

            ax.text((lo + hi) / 2, op["zt"] + 0.12, op["tag"], ha="center", va="bottom",
                    fontsize=6.5, fontweight="bold", color="#222222")

        # Level markers on right side
        for lvl, lbl in [(0.0, "FFL ±0.00"), (wall_h, f"TOF +{wall_h:.2f} m")]:
            ax.plot([span + 0.25, span + 0.75], [lvl, lvl], color="#666666", lw=0.6, ls="--")
            ax.text(span + 0.8, lvl, lbl, va="center", fontsize=6.2, color="#444444")

        ax.set_title(title, fontsize=9, fontweight="bold", pad=8)
        ax.set_xlim(-1.0, span + 2.8)
        ax.set_ylim(-0.6, wall_h + 0.7)
        ax.set_xlabel("Width (m)", fontsize=7.5)
        ax.set_ylabel("Height (m)", fontsize=7.5)
        ax.tick_params(labelsize=7)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    add_title_block(fig, "A-02", "Exterior Elevations (South, North, West, East)")
    pdf.savefig(fig)
    plt.close(fig)


def draw_sheet_section(pdf, walls, floors, bounds, slab_t):
    min_x, max_x, min_y, max_y = bounds
    y_cut = (min_y + max_y) / 2.0
    wall_h = max((w["height"] for w in walls), default=3.0)

    fig = plt.figure(figsize=SHEET_SIZE_A3_IN)
    ax = fig.add_axes([0.07, 0.20, 0.86, 0.66])
    ax.set_aspect("equal", adjustable="box")

    # Floor slab & reference roof slab
    ax.add_patch(Rectangle((min_x - 0.15, -slab_t), (max_x - min_x) + 0.3, slab_t,
                           facecolor="#D9D6CE", edgecolor="#222222", hatch="///", lw=0.9))
    ax.add_patch(Rectangle((min_x - 0.25, wall_h), (max_x - min_x) + 0.5, 0.15,
                           facecolor="#E6E3DC", edgecolor="#222222", hatch="...", lw=0.9))

    # Cut walls crossing y_cut
    for w in walls:
        ht = w["thickness"] / 2.0
        wy_min, wy_max = min(w["y1"], w["y2"]), max(w["y1"], w["y2"])
        if wy_min - ht <= y_cut <= wy_max + ht and abs(w["uy"]) > 0.3:
            dy = w["y2"] - w["y1"]
            t = (y_cut - w["y1"]) / dy if abs(dy) > 1e-4 else 0.5
            x_hit = w["x1"] + t * (w["x2"] - w["x1"])
            ax.add_patch(Rectangle((x_hit - ht, 0), w["thickness"], w["height"],
                                   facecolor="#3D3D3D", edgecolor="#111111", lw=0.8, zorder=3))

    # Room labels spanned by cut line
    for idx, f in enumerate(floors):
        if f["y"] <= y_cut <= f["y"] + f["height"]:
            ax.text(f["x"] + f["width"] / 2.0, wall_h * 0.45,
                    f"{f.get('name', f'Room {idx + 1}')}\nClear H: {wall_h:.2f} m",
                    ha="center", va="center", fontsize=7.5, color="#333333")

    # Ground line + level datums
    ax.plot([min_x - 1.0, max_x + 1.0], [-slab_t, -slab_t], color="#222222", lw=1.2)
    for lvl, lbl in [(-slab_t, f"Bottom Slab -{slab_t:.2f} m"), (0.0, "FFL ±0.00 m"),
                     (wall_h, f"Ceiling +{wall_h:.2f} m"), (wall_h + 0.15, f"Roof Top +{wall_h + 0.15:.2f} m")]:
        ax.plot([max_x + 0.3, max_x + 0.9], [lvl, lvl], color="#666666", lw=0.6, ls="--")
        ax.text(max_x + 0.95, lvl, lbl, va="center", fontsize=7.2, color="#333333")

    ax.set_title(f"SECTION A–A (cut at Y = {y_cut:.2f} m, looking North)", fontsize=11, fontweight="bold", pad=12)
    ax.set_xlim(min_x - 1.0, max_x + 3.2)
    ax.set_ylim(-0.7, wall_h + 0.9)
    ax.set_xlabel("X Position (m)", fontsize=8.5)
    ax.set_ylabel("Elevation (m)", fontsize=8.5)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    add_title_block(
        fig, "A-03", "Building Cross-Section A–A",
        note="Schematic architectural section only — structural beams, footings, and reinforcement require an engineer."
    )
    pdf.savefig(fig)
    plt.close(fig)


def draw_sheet_schedules(pdf, schedule, floors, bounds):
    min_x, max_x, min_y, max_y = bounds
    footprint_m2 = (max_x - min_x) * (max_y - min_y)

    fig = plt.figure(figsize=SHEET_SIZE_A3_IN)
    ax_op = fig.add_axes([0.05, 0.50, 0.90, 0.39])
    ax_op.axis("off")
    ax_op.set_title("DOOR & WINDOW SCHEDULE", loc="left", fontsize=11, fontweight="bold", pad=10)

    if schedule:
        rows = [
            [r["tag"], r["type"], f"{r['width']:.2f}", f"{r['height']:.2f}",
             f"{r['sill']:.2f}", f"{r['lintel']:.2f}", str(r["qty"])]
            for r in schedule
        ]
    else:
        rows = [["-", "No snapped openings", "-", "-", "-", "-", "0"]]

    tbl1 = ax_op.table(
        cellText=rows,
        colLabels=["Tag", "Type", "Width (m)", "Height (m)", "Sill (m)", "Lintel (m)", "Qty"],
        colWidths=[0.09, 0.14, 0.14, 0.14, 0.13, 0.13, 0.08],
        cellLoc="center",
        loc="upper left",
    )
    tbl1.auto_set_font_size(False)
    tbl1.set_fontsize(8.5)
    tbl1.scale(1.0, 1.55)
    for (r, c), cell in tbl1.get_celld().items():
        cell.set_edgecolor("#CCCCCC")
        if r == 0:
            cell.set_facecolor("#2C3E50")
            cell.set_text_props(color="white", fontweight="bold")
        elif r % 2 == 0:
            cell.set_facecolor("#F6F6F3")

    ax_rm = fig.add_axes([0.05, 0.12, 0.90, 0.35])
    ax_rm.axis("off")
    ax_rm.set_title("ROOM AREA SCHEDULE", loc="left", fontsize=11, fontweight="bold", pad=10)

    rm_rows = []
    total_room_m2 = 0.0
    for idx, f in enumerate(floors):
        area = f["width"] * f["height"]
        total_room_m2 += area
        rm_rows.append([
            f.get("name", f"Room {idx + 1}"),
            f"{f['width']:.2f}",
            f"{f['height']:.2f}",
            f"{area:.2f}",
            f"{area * SQFT_PER_SQM:.1f}",
        ])
    rm_rows.append([
        "Sum of Room Boxes", "-", "-",
        f"{total_room_m2:.2f}", f"{total_room_m2 * SQFT_PER_SQM:.1f}"
    ])
    rm_rows.append([
        "Exterior Footprint", f"{max_x - min_x:.2f}", f"{max_y - min_y:.2f}",
        f"{footprint_m2:.2f}", f"{footprint_m2 * SQFT_PER_SQM:.1f}"
    ])

    tbl2 = ax_rm.table(
        cellText=rm_rows,
        colLabels=["Room Name", "Width (m)", "Depth (m)", "Area (m²)", "Area (sq.ft)"],
        colWidths=[0.36, 0.14, 0.14, 0.14, 0.14],
        cellLoc="center",
        loc="upper left",
    )
    tbl2.auto_set_font_size(False)
    tbl2.set_fontsize(8.5)
    tbl2.scale(1.0, 1.45)
    last_idx = len(rm_rows)
    for (r, c), cell in tbl2.get_celld().items():
        cell.set_edgecolor("#CCCCCC")
        if r == 0:
            cell.set_facecolor("#2C3E50")
            cell.set_text_props(color="white", fontweight="bold")
        elif r >= last_idx - 1:
            cell.set_facecolor("#EAECE8")
            cell.set_text_props(fontweight="bold")
        elif r % 2 == 0:
            cell.set_facecolor("#F6F6F3")
        if c == 0 and r > 0:
            cell._loc = "left"

    add_title_block(fig, "A-04", "Door, Window & Room Area Schedules")
    pdf.savefig(fig)
    plt.close(fig)


def generate_drawings(geometry_path: str, output_pdf: str) -> str:
    with open(geometry_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    walls = prepare_walls(data.get("walls", []))
    floors = data.get("floors", [])
    slab_t = max((float(fl.get("thickness", 0.15)) for fl in floors), default=0.15)

    openings = []
    for idx, d in enumerate(data.get("doors", [])):
        op = snap_opening(d, walls, "door", idx)
        if op:
            openings.append(op)
    for idx, win in enumerate(data.get("windows", [])):
        op = snap_opening(win, walls, "window", idx)
        if op:
            openings.append(op)

    schedule = assign_schedule_tags(openings)
    bounds = get_bounds(walls, floors)

    out_path = Path(output_pdf)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with PdfPages(out_path) as pdf:
        draw_sheet_floor_plan(pdf, walls, floors, openings, bounds)
        draw_sheet_elevations(pdf, walls, openings, bounds, slab_t)
        draw_sheet_section(pdf, walls, floors, bounds, slab_t)
        draw_sheet_schedules(pdf, schedule, floors, bounds)

    print(f"Architectural drawing set saved to: {out_path}")
    return str(out_path)


def main():
    parser = argparse.ArgumentParser(description="Generate 2D architectural drawings PDF from house_geometry.json")
    parser.add_argument("--input", default="./output/house_geometry.json", help="Path to geometry JSON")
    parser.add_argument("--output", default="./output/architectural_drawings.pdf", help="Output PDF path")
    args = parser.parse_args()
    generate_drawings(args.input, args.output)


if __name__ == "__main__":
    main()
