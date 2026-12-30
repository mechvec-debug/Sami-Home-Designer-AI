import json
import math
from pathlib import Path
from typing import Dict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, Polygon, Rectangle

from scripts.generate_drawings import (
    SHEET_SIZE_A3_IN,
    add_title_block,
    get_bounds,
    prepare_walls,
)


def _draw_base_plan(ax, walls, floors, bounds):
    min_x, max_x, min_y, max_y = bounds
    for idx, f in enumerate(floors):
        ax.add_patch(
            Rectangle(
                (f["x"], f["y"]), f["width"], f["height"],
                facecolor="#FAF9F6", edgecolor="#DDDDDD", linewidth=0.5, zorder=1
            )
        )
        ax.text(
            f["x"] + f["width"] / 2.0,
            f["y"] + f["height"] / 2.0,
            f.get("name", f"Room {idx + 1}"),
            ha="center", va="center", fontsize=6.5, color="#8A8A8A", zorder=2,
        )

    for w in walls:
        ht = w["thickness"] / 2.0
        ext = ht if w["kind"] == "exterior" else 0.0
        x1, y1 = w["x1"] - w["ux"] * ext, w["y1"] - w["uy"] * ext
        x2, y2 = w["x2"] + w["ux"] * ext, w["y2"] + w["uy"] * ext
        pts = [
            (x1 - w["nx"] * ht, y1 - w["ny"] * ht),
            (x2 - w["nx"] * ht, y2 - w["ny"] * ht),
            (x2 + w["nx"] * ht, y2 + w["ny"] * ht),
            (x1 + w["nx"] * ht, y1 + w["ny"] * ht),
        ]
        fill = "#555555" if w["kind"] == "exterior" else "#999999"
        ax.add_patch(Polygon(pts, closed=True, facecolor=fill, edgecolor="#444444", linewidth=0.4, zorder=3))

    pad = 2.0
    ax.set_xlim(min_x - pad, max_x + pad)
    ax.set_ylim(min_y - pad, max_y + pad)
    ax.set_aspect("equal", adjustable="box")
    ax.axis("off")


def _plot_polyline(ax, pts, **kwargs):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    ax.plot(xs, ys, **kwargs)


def _render_water_sheet(walls, floors, bounds, mep, pdf, png_path: Path):
    fig = plt.figure(figsize=SHEET_SIZE_A3_IN)
    ax = fig.add_axes([0.04, 0.12, 0.92, 0.82])
    _draw_base_plan(ax, walls, floors, bounds)

    water = mep["water"]
    ox, oy = water["oht_riser"]
    ax.add_patch(Circle((ox, oy), 0.35, facecolor="#0B5394", edgecolor="white", linewidth=1.2, zorder=7))
    ax.text(ox, oy + 0.50, "OHT RISER\n(Ø25mm)", ha="center", va="bottom", fontsize=7, fontweight="bold", color="#0B5394", zorder=8)

    for pipe in water["pipes"]:
        if pipe["kind"] == "cold":
            _plot_polyline(ax, pipe["points"], color="#1E88E5", linewidth=1.8, zorder=5)
        else:
            _plot_polyline(ax, pipe["points"], color="#E53935", linewidth=1.2, linestyle="--", zorder=5)

    for fix in water["fixtures"]:
        ax.scatter([fix["x"]], [fix["y"]], s=42, c="#0D47A1", edgecolors="white", linewidths=0.8, zorder=6)
        ax.text(fix["x"], fix["y"] - 0.25, fix["kind"], ha="center", va="top", fontsize=6, color="#0D47A1", zorder=8)

    legend = [
        Line2D([0], [0], color="#1E88E5", lw=2, label="Cold Water Supply (20 mm CPVC)"),
        Line2D([0], [0], color="#E53935", lw=1.5, ls="--", label="Hot Water Branch (15 mm CPVC)"),
        Line2D([0], [0], marker="o", color="w", markerfacecolor="#0B5394", markersize=8, label="OHT Down-Take Riser"),
    ]
    ax.legend(handles=legend, loc="upper right", fontsize=8, frameon=True, facecolor="white")

    add_title_block(
        fig, "M-01", "Schematic Fresh Water Supply Layout",
        note="Schematic concept routing only — verify pipe sizing, pump pressure, and municipal connection with a licensed plumber."
    )
    fig.savefig(png_path, dpi=130)
    pdf.savefig(fig)
    plt.close(fig)


def _render_drainage_sheet(walls, floors, bounds, mep, pdf, png_path: Path):
    fig = plt.figure(figsize=SHEET_SIZE_A3_IN)
    ax = fig.add_axes([0.04, 0.12, 0.92, 0.82])
    _draw_base_plan(ax, walls, floors, bounds)

    dr = mep["drainage"]
    for pipe in dr["pipes"]:
        if pipe["kind"] == "soil":
            _plot_polyline(ax, pipe["points"], color="#6D4C41", linewidth=2.2, zorder=5)
        elif pipe["kind"] == "greywater":
            _plot_polyline(ax, pipe["points"], color="#2E7D32", linewidth=1.6, linestyle="--", zorder=5)
        else:
            _plot_polyline(ax, pipe["points"], color="#4E342E", linewidth=2.8, zorder=4)

    for ic in dr["chambers"]:
        ax.add_patch(Rectangle((ic["x"] - 0.25, ic["y"] - 0.25), 0.50, 0.50, facecolor="#FFF3E0", edgecolor="#5D4037", linewidth=1.4, zorder=6))
        ax.text(ic["x"], ic["y"] + 0.36, ic["tag"], ha="center", va="bottom", fontsize=7, fontweight="bold", color="#5D4037", zorder=8)

    mx, my = dr["main_outlet"]
    ax.add_patch(Circle((mx, my), 0.38, facecolor="#4E342E", edgecolor="white", linewidth=1.2, zorder=7))
    ax.text(mx, my + 0.50, f"MAIN OUTLET\n({mep.get('road_side', 'North')} Road)", ha="center", va="bottom", fontsize=7, fontweight="bold", color="#4E342E", zorder=8)

    legend = [
        Line2D([0], [0], color="#6D4C41", lw=2.2, label="Soil / Blackwater Line (110 mm PVC)"),
        Line2D([0], [0], color="#2E7D32", lw=1.6, ls="--", label="Greywater / Sullage Line (75 mm PVC)"),
        Line2D([0], [0], color="#4E342E", lw=2.8, label="Main Exterior Collector (150 mm, 1:60 slope)"),
        Line2D([0], [0], marker="s", color="w", markerfacecolor="#FFF3E0", markeredgecolor="#5D4037", markersize=8, label="Inspection Chamber (IC)"),
    ]
    ax.legend(handles=legend, loc="upper right", fontsize=8, frameon=True, facecolor="white")

    add_title_block(
        fig, "M-02", "Schematic Drainage & Sewage Layout",
        note="Schematic concept routing only — verify invert levels, 1:60 pipe gradient, traps, and septic/UGD tie-in on site."
    )
    fig.savefig(png_path, dpi=130)
    pdf.savefig(fig)
    plt.close(fig)


def _render_electrical_sheet(walls, floors, bounds, mep, pdf, png_path: Path):
    fig = plt.figure(figsize=SHEET_SIZE_A3_IN)
    ax = fig.add_axes([0.04, 0.12, 0.92, 0.82])
    _draw_base_plan(ax, walls, floors, bounds)

    el = mep["electrical"]
    for circ in el["circuits"]:
        _plot_polyline(ax, circ["points"], color="#F9A825", linewidth=1.1, linestyle=":", zorder=4)

    dx, dy = el["db_board"]
    ax.add_patch(Rectangle((dx - 0.28, dy - 0.20), 0.56, 0.40, facecolor="#C62828", edgecolor="white", linewidth=1.2, zorder=7))
    ax.text(dx, dy, "DB", ha="center", va="center", fontsize=7, fontweight="bold", color="white", zorder=8)

    styles = {
        "light": ("o", "#F57F17", 45),
        "fan": ("*", "#1565C0", 95),
        "ac": ("s", "#00838F", 55),
        "power_16a": ("^", "#AD1457", 55),
        "switchboard": ("D", "#2E7D32", 38),
    }
    for pt in el["points"]:
        mk, col, sz = styles.get(pt["kind"], ("o", "#333333", 40))
        ax.scatter([pt["x"]], [pt["y"]], marker=mk, c=col, s=sz, edgecolors="white", linewidths=0.5, zorder=6)

    s = mep["summary"]
    legend = [
        Line2D([0], [0], marker="s", color="w", markerfacecolor="#C62828", markersize=8, label="Main Distribution Board (DB)"),
        Line2D([0], [0], marker="o", color="w", markerfacecolor="#F57F17", markersize=7, label=f"Ceiling Light ({s['lights']})"),
        Line2D([0], [0], marker="*", color="w", markerfacecolor="#1565C0", markersize=10, label=f"Ceiling Fan ({s['fans']})"),
        Line2D([0], [0], marker="s", color="w", markerfacecolor="#00838F", markersize=7, label=f"Split AC Point ({s['ac_points']})"),
        Line2D([0], [0], marker="^", color="w", markerfacecolor="#AD1457", markersize=7, label=f"16A Heavy Power ({s['power_16a']})"),
        Line2D([0], [0], marker="D", color="w", markerfacecolor="#2E7D32", markersize=6, label=f"Switchboard ({s['switchboards']})"),
    ]
    ax.legend(handles=legend, loc="upper right", fontsize=8, frameon=True, facecolor="white")

    add_title_block(
        fig, "M-03", "Schematic Electrical Lighting & Power Layout",
        note="Schematic concept layout only — load balancing, MCB/RCCB sizing, wire gauge, and earthing require a licensed electrical contractor."
    )
    fig.savefig(png_path, dpi=130)
    pdf.savefig(fig)
    plt.close(fig)


def generate_mep_sheets(geometry_path: str, mep_data: Dict, out_dir: str) -> Dict[str, str]:
    with open(geometry_path, "r", encoding="utf-8") as f:
        geom = json.load(f)

    walls = prepare_walls(geom.get("walls", []))
    floors = geom.get("floors", [])
    bounds = get_bounds(walls, floors)

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    pdf_path = out_path / "mep_layouts.pdf"
    png_water = out_path / "mep_water.png"
    png_drain = out_path / "mep_drainage.png"
    png_elec = out_path / "mep_electrical.png"

    with PdfPages(pdf_path) as pdf:
        _render_water_sheet(walls, floors, bounds, mep_data, pdf, png_water)
        _render_drainage_sheet(walls, floors, bounds, mep_data, pdf, png_drain)
        _render_electrical_sheet(walls, floors, bounds, mep_data, pdf, png_elec)

    return {
        "pdf": str(pdf_path),
        "water_png": str(png_water),
        "drainage_png": str(png_drain),
        "electrical_png": str(png_elec),
    }
