import json
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple



from engine.model_router import ModelRouter

DELIVERABLE_MANIFEST: List[Tuple[int, str, str]] = [
    (2, "2D Floor Plan Image", "floorplan.*"),
    (2, "Extracted Plan Data (JSON)", "plan_data.json"),
    (3, "Design Options & Summary (JSON)", "design_options.json"),
    (4, "3D Geometry Definition (JSON)", "house_geometry.json"),
    (4, "3D Shell Model (Blender)", "house_model.blend"),
    (4, "Architectural Drawings (4-Sheet A3 PDF)", "architectural_drawings.pdf"),
    (4, "3D Web Model (GLB - Optional)", "house_model.glb"),
    (5, "Furnished 3D Model (Blender)", "house_model_interiors.blend"),
    (5, "Interior Layout Spec (JSON)", "interiors.json"),
    (6, "MEP Schematic Layouts (3-Sheet A3 PDF)", "mep_layouts.pdf"),
    (6, "MEP Routing Data (JSON)", "mep_data.json"),
    (7, "Material & Cost BOQ (JSON)", "boq_estimate.json"),
    (7, "Material & Cost BOQ (CSV)", "boq_estimate.csv"),
    (8, "4-Side + Aerial 3D Renders", "renders/*.png"),
]


def _fmt_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


class ProjectPackager:
    def __init__(self, router: Optional[ModelRouter] = None) -> None:
        self.router = router

    def audit_deliverables(self, project_dir: Path) -> List[Dict[str, Any]]:
        """Scans the project directory and reports status and size of each deliverable."""
        rows: List[Dict[str, Any]] = []
        for step_num, label, pattern in DELIVERABLE_MANIFEST:
            matches = sorted(project_dir.glob(pattern))
            matches = [p for p in matches if p.is_file()]
            if matches:
                total_size = sum(p.stat().st_size for p in matches)
                file_display = (
                    matches[0].name
                    if len(matches) == 1
                    else f"{len(matches)} files ({matches[0].parent.name}/)"
                )
                rows.append(
                    {
                        "Step": step_num,
                        "Deliverable": label,
                        "Status": "Ready",
                        "Files": file_display,
                        "Size": _fmt_size(total_size),
                    }
                )
            else:
                rows.append(
                    {
                        "Step": step_num,
                        "Deliverable": label,
                        "Status": "Missing",
                        "Files": "-",
                        "Size": "-",
                    }
                )
        return rows

    def generate_ai_handover_brief(
        self,
        state: Dict[str, Any],
        project_dir: Path,
        provider_id: Optional[str] = None,
        model: Optional[str] = None,
    ) -> Tuple[str, str]:
        """Generates a concise client-ready handover note using ModelRouter."""
        router = self.router or ModelRouter()
        snapshot = self._build_snapshot(state, project_dir)
        prompt = (
            "Write a concise, professional residential project handover brief based on this JSON snapshot.\n"
            f"{json.dumps(snapshot, indent=2)}\n\n"
            "Include:\n"
            "1. Project Overview (location, built-up area, chosen design tier & ceiling height)\n"
            "2. Key Highlights (interiors, MEP summary, and estimated budget range in INR Lakhs)\n"
            "3. Recommended Next Steps before site construction (structural sign-off, soil test, municipal approvals).\n"
            "Keep the entire brief under 220 words in clean Markdown."
        )
        text, pid, mdl = router.generate_text(
            prompt=prompt,
            system_prompt="You are a senior residential architect preparing a concise client handover sheet.",
            task="summary",
            provider_id=provider_id,
            model=model,
        )
        return text, f"{pid} / {mdl}"

    def write_summary_markdown(
        self,
        state: Dict[str, Any],
        project_dir: Path,
        ai_brief: str = "",
        ai_source: str = "",
    ) -> Path:
        """Writes PROJECT_SUMMARY.md consolidating metrics, BOQ totals, and file inventory."""
        snap = self._build_snapshot(state, project_dir)
        audit = self.audit_deliverables(project_dir)

        lines: List[str] = [
            f"# {state.get('name', 'Untitled House')} — Project Handover Summary",
            "",
            f"- **Project ID:** `{state.get('id')}`",
            f"- **Location:** {state.get('location') or '-'}",
            f"- **Plot Note:** {state.get('plot_note') or '-'}",
            f"- **Status:** `{state.get('status', 'active')}`",
            f"- **Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M')}",
            "",
        ]

        if ai_brief.strip():
            lines.extend(
                [
                    f"## Executive Handover Brief *(via {ai_source or 'AI'})*",
                    "",
                    ai_brief.strip(),
                    "",
                ]
            )

        lines.extend(
            [
                "## Key Project Metrics",
                "",
                "| Metric | Value |",
                "| :--- | :--- |",
                f"| Selected Design Option | {snap.get('selected_option', 'Not selected')} |",
                f"| Built-up Footprint | {snap.get('footprint_sqft', '-')} sq.ft ({snap.get('footprint_m2', '-')} m²) |",
                f"| Rooms / Doors / Windows | {snap.get('rooms', 0)} rooms / {snap.get('doors', 0)} doors / {snap.get('windows', 0)} windows |",
                f"| Interior Items Placed | {snap.get('interior_items', 0)} ({snap.get('interior_theme', '-')}) |",
                f"| MEP Fixtures & Points | {snap.get('mep_summary', '-')} |",
                f"| Approximate BOQ Total | {snap.get('boq_total', 'Not calculated')} |",
                "",
                "## Deliverable Inventory",
                "",
                "| Step | Deliverable | Status | Files | Size |",
                "| :---: | :--- | :---: | :--- | :---: |",
            ]
        )

        for row in audit:
            lines.append(
                f"| {row['Step']} | {row['Deliverable']} | {row['Status']} | {row['Files']} | {row['Size']} |"
            )

        lines.extend(
            [
                "",
                "---",
                "*Disclaimer: All drawings, MEP layouts, and cost estimates are schematic concept outputs. "
                "Structural design, soil investigation, electrical earthing/load calculations, and statutory approvals "
                "must be verified and signed off by licensed professionals prior to construction.*",
                "",
            ]
        )

        summary_path = project_dir / "PROJECT_SUMMARY.md"
        summary_path.write_text("\n".join(lines), encoding="utf-8")
        return summary_path

    def create_archive(self, state: Dict[str, Any], project_dir: Path) -> Tuple[Path, int]:
        """Packages all non-ZIP project files into <project_id>_complete.zip. Returns (zip_path, file_count)."""
        zip_name = f"{state['id']}_complete.zip"
        zip_path = project_dir / zip_name
        file_count = 0

        with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(project_dir.rglob("*")):
                if not item.is_file():
                    continue
                # Skip existing ZIP archives and temp files
                if item.suffix.lower() == ".zip" or item.name.startswith("."):
                    continue
                rel_path = item.relative_to(project_dir)
                zf.write(item, arcname=str(Path(state["id"]) / rel_path))
                file_count += 1

        return zip_path, file_count

    @staticmethod
    def _load_optional_json(path: Path) -> Dict[str, Any]:
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _build_snapshot(self, state: Dict[str, Any], project_dir: Path) -> Dict[str, Any]:
        geom = self._load_optional_json(project_dir / "house_geometry.json")
        proposals = self._load_optional_json(project_dir / "design_options.json")
        interiors = self._load_optional_json(project_dir / "interiors.json")
        mep = self._load_optional_json(project_dir / "mep_data.json")
        boq = self._load_optional_json(project_dir / "boq_estimate.json")

        selected_opt = "Not selected"
        if proposals and state.get("selected_option_id"):
            opt = next(
                (o for o in proposals.get("options", []) if o.get("id") == state["selected_option_id"]),
                None,
            )
            if opt:
                selected_opt = f"{opt.get('title')} ({opt.get('wall_height_m', 3.0)} m ceiling)"

        mep_s = mep.get("summary", {})
        mep_str = (
            f"{mep_s.get('water_fixtures', 0)} water, {mep_s.get('inspection_chambers', 0)} ICs, "
            f"{mep_s.get('lights', 0)} lights, {mep_s.get('fans', 0)} fans, {mep_s.get('ac_points', 0)} ACs"
            if mep_s
            else "Not generated"
        )

        boq_str = "Not calculated"
        if boq.get("grand_total_inr"):
            gt = float(boq["grand_total_inr"])
            rate = float(boq.get("rate_per_sqft_inr", 0))
            boq_str = f"₹{gt / 1e5:.2f} Lakhs (₹{rate:,.0f}/sq.ft, {boq.get('finish_tier', 'Standard')} tier)"

        return {
            "project_name": state.get("name"),
            "location": state.get("location"),
            "plot_note": state.get("plot_note"),
            "selected_option": selected_opt,
            "footprint_m2": boq.get("footprint_m2", "-"),
            "footprint_sqft": boq.get("footprint_sqft", "-"),
            "rooms": len(geom.get("floors", [])),
            "doors": len(geom.get("doors", [])),
            "windows": len(geom.get("windows", [])),
            "interior_items": len(interiors.get("items", [])),
            "interior_theme": interiors.get("theme", "-"),
            "mep_summary": mep_str,
            "boq_total": boq_str,
        }
