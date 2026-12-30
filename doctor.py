#!/usr/bin/env python3
"""
Sami Home Designer AI - Full 9-Step Studio Health Check (doctor.py)

Usage:
    python doctor.py            # Standard offline audit
    python doctor.py --fix      # Auto-creates missing output/project directories
    python doctor.py --live     # Also tests live API auth against configured providers
    python doctor.py --strict   # Exits with code 1 on warnings as well as failures
"""

import argparse
import glob
import importlib
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class DoctorReport:
    def __init__(self) -> None:
        self.passed = 0
        self.warned = 0
        self.failed = 0

    def ok(self, title: str, detail: str = "") -> None:
        self.passed += 1
        print(f"  [PASS] {title}" + (f" - {detail}" if detail else ""))

    def warn(self, title: str, detail: str = "") -> None:
        self.warned += 1
        print(f"  [WARN] {title}" + (f" - {detail}" if detail else ""))

    def fail(self, title: str, detail: str = "") -> None:
        self.failed += 1
        print(f"  [FAIL] {title}" + (f" - {detail}" if detail else ""))


def section(name: str) -> None:
    print(f"\n=== {name} ===")


def check_python_env(report: DoctorReport) -> None:
    section("1. Python Environment")
    ver = sys.version_info
    ver_str = f"{ver.major}.{ver.minor}.{ver.micro}"
    if ver >= (3, 10):
        report.ok("Python version", f"{ver_str} ({sys.executable})")
    else:
        report.fail("Python version", f"{ver_str} is too old; use Python 3.10+")

    in_venv = (
        hasattr(sys, "real_prefix")
        or (hasattr(sys, "base_prefix") and sys.base_prefix != sys.prefix)
        or bool(os.environ.get("CONDA_DEFAULT_ENV"))
    )
    if in_venv:
        report.ok("Virtual environment", f"Active ({sys.prefix})")
    else:
        report.warn("Virtual environment", "Running on global Python; activate .venv")


def check_project_structure(report: DoctorReport) -> None:
    section("2. Project Structure (Steps 1-9)")
    expected_files = [
        "app.py",
        "config/settings.py",
        "config/providers.json",
        "engine/blender_engine.py",
        "engine/model_router.py",
        "modules/project_store.py",
        "modules/image_analyzer.py",
        "modules/concept_planner.py",
        "modules/geometry_generator.py",
        "modules/interior_planner.py",
        "modules/mep_generator.py",
        "modules/boq_estimator.py",
        "modules/export_manager.py",
        "modules/project_packager.py",
        "scripts/blender_script.py",
        "scripts/blender_interiors.py",
        "scripts/blender_render_4sides.py",
        "scripts/generate_drawings.py",
        "scripts/generate_mep_sheets.py",
    ]
    missing = [rel for rel in expected_files if not (PROJECT_ROOT / rel).exists()]
    if not missing:
        report.ok("Studio source files", f"All {len(expected_files)} required files present")
    else:
        for rel in missing:
            report.fail(rel, "Missing")

    if (PROJECT_ROOT / "cli.py").exists():
        report.ok("cli.py", "Standalone CLI backup present")
    else:
        report.warn("cli.py", "Not found (optional; Streamlit app.py is primary)")

    # Flag legacy conflicts that cause import shadowing
    legacy_paths = ["app", "main.py", "engine/gemini_client.py", "modules/plan_upload.py"]
    leftover = [p for p in legacy_paths if (PROJECT_ROOT / p).exists()]
    if leftover:
        report.warn(
            "Legacy conflicting paths",
            f"Found {', '.join(leftover)} (remove to avoid import shadowing with app.py)",
        )
    else:
        report.ok("Clean layout", "No conflicting legacy app/ folder or duplicate scripts")


def check_dependencies(report: DoctorReport) -> None:
    section("3. Python Packages")
    required_pkgs = [
        ("streamlit", "streamlit"),
        ("google-genai", "google.genai"),
        ("openai", "openai"),
        ("python-dotenv", "dotenv"),
        ("opencv-python", "cv2"),
        ("numpy", "numpy"),
        ("matplotlib", "matplotlib"),
        ("pandas", "pandas"),
    ]
    missing = []
    for dist_name, import_name in required_pkgs:
        try:
            importlib.import_module(import_name)
        except Exception:
            missing.append(dist_name)

    if not missing:
        report.ok("Core studio packages", f"All {len(required_pkgs)} core packages importable")
    else:
        report.fail(
            "Missing core packages",
            f"{', '.join(missing)} (run: pip install {' '.join(missing)})",
        )

    # Warn if archived legacy SDK is still installed
    try:
        old_ver = importlib.metadata.version("google-generativeai")
        report.warn(
            "Legacy SDK detected",
            f"google-generativeai {old_ver} is deprecated; run: pip uninstall google-generativeai",
        )
    except importlib.metadata.PackageNotFoundError:
        report.ok("Gemini SDK hygiene", "Only modern google-genai SDK installed")


def check_module_contracts(report: DoctorReport):
    section("4. Module Imports & Contracts")
    contracts: List[Tuple[str, str, List[str]]] = [
        ("config.settings", "Settings", ["OUTPUT_DIR", "BLENDER_EXECUTABLE"]),
        ("engine.blender_engine", "BlenderEngine", ["run_blender"]),
        ("engine.model_router", "ModelRouter", ["generate_text", "generate_json", "list_live_models"]),
        ("modules.project_store", "ProjectStore", ["create_project", "load_state", "save_state"]),
        ("modules.image_analyzer", "ImageAnalyzer", ["extract_plan_data"]),
        ("modules.concept_planner", "ConceptPlanner", ["generate_proposals"]),
        ("modules.geometry_generator", "GeometryGenerator", ["generate_3d_definition", "save_geometry"]),
        ("modules.interior_planner", "InteriorPlanner", ["generate_interior_plan"]),
        ("modules.mep_generator", "MEPGenerator", ["generate_mep"]),
        ("modules.boq_estimator", "BOQEstimator", ["estimate"]),
        ("modules.export_manager", "ExportManager", ["export_to_obj", "export_to_glb"]),
        ("modules.project_packager", "ProjectPackager", ["audit_deliverables", "create_archive"]),
        ("scripts.generate_drawings", "generate_drawings", []),
        ("scripts.generate_mep_sheets", "generate_mep_sheets", []),
    ]

    settings_cls = None
    router_cls = None

    for mod_name, symbol_name, attrs in contracts:
        try:
            mod = importlib.import_module(mod_name)
        except Exception as exc:
            report.fail(mod_name, f"Import error: {type(exc).__name__}: {exc}")
            continue

        if not hasattr(mod, symbol_name):
            report.fail(f"{mod_name}.{symbol_name}", "Symbol not found")
            continue

        obj = getattr(mod, symbol_name)
        if mod_name == "config.settings":
            settings_cls = obj
        elif mod_name == "engine.model_router":
            router_cls = obj

        missing_attrs = [a for a in attrs if not hasattr(obj, a)]
        if missing_attrs:
            report.fail(f"{mod_name}.{symbol_name}", f"Missing: {', '.join(missing_attrs)}")
        else:
            report.ok(f"{mod_name}.{symbol_name}", "OK")

    return settings_cls, router_cls


def check_env_and_providers(report: DoctorReport, router_cls, live: bool) -> None:
    section("5. .env Hygiene & Multi-Model Router")
    env_file = PROJECT_ROOT / ".env"
    if not env_file.exists():
        report.fail(".env file", f"Missing at {env_file}")
    else:
        seen: Dict[str, List[Tuple[int, str]]] = {}
        for idx, raw in enumerate(env_file.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            seen.setdefault(k, []).append((idx, v))

        dups = [k for k, vals in seen.items() if len(vals) > 1]
        if dups:
            report.fail(
                "Duplicate .env keys",
                f"{', '.join(dups)} appear multiple times (last line overwrites earlier key)",
            )
        else:
            report.ok(".env duplicates", "No duplicate key entries found")

        placeholders = [
            k for k, vals in seen.items()
            if "KEY" in k and vals[-1][1].lower().startswith("your_")
        ]
        if placeholders:
            report.warn(
                "Placeholder API keys",
                f"{', '.join(placeholders)} still set to 'your_...'; replace or leave blank",
            )
        else:
            report.ok(".env placeholders", "No leftover 'your_...' key values")

    # Validate providers.json and configured providers
    prov_file = PROJECT_ROOT / "config" / "providers.json"
    if not prov_file.exists():
        report.fail("config/providers.json", "Missing provider registry")
        return

    try:
        json.loads(prov_file.read_text(encoding="utf-8"))
        report.ok("config/providers.json", "Valid JSON")
    except Exception as exc:
        report.fail("config/providers.json", f"Invalid JSON: {exc}")
        return

    if router_cls is None:
        return

    try:
        from dotenv import load_dotenv
        load_dotenv(override=True)
    except Exception:
        pass

    router = router_cls()
    configured = router.configured_providers()
    all_provs = router.get_providers()

    if not configured:
        report.fail("Configured AI providers", "None configured; add at least GEMINI_API_KEY in .env")
        return

    for pid, pinfo in all_provs.items():
        if pid in configured:
            report.ok(f"Provider: {pinfo['label']}", f"Configured (default: {pinfo.get('default_model')})")
        else:
            report.warn(f"Provider: {pinfo['label']}", f"Not configured ({pinfo.get('api_key_env')})")

    if live:
        section("5b. Live Provider Connectivity (--live)")
        for pid in configured:
            try:
                models = router.list_live_models(pid, limit=5)
                report.ok(f"Live auth: {pid}", f"Authenticated ({len(models)}+ models reachable)")
            except Exception as exc:
                report.fail(f"Live auth: {pid}", str(exc)[:180])


def check_directories(report: DoctorReport, settings_cls, auto_fix: bool) -> None:
    section("6. Output & Project Workspaces")
    if settings_cls is None:
        report.fail("Settings.OUTPUT_DIR", "Settings module unavailable")
        return

    out_dir = Path(getattr(settings_cls, "OUTPUT_DIR", "output"))
    if not out_dir.is_absolute():
        out_dir = PROJECT_ROOT / out_dir

    targets = [
        ("OUTPUT_DIR", out_dir),
        ("PROJECTS_DIR", out_dir / "projects"),
    ]
    for label, dpath in targets:
        if not dpath.exists():
            if auto_fix:
                dpath.mkdir(parents=True, exist_ok=True)
                report.ok(label, f"Created {dpath}")
            else:
                report.warn(label, f"Missing: {dpath} (run: python doctor.py --fix)")
                continue
        try:
            with tempfile.NamedTemporaryFile(dir=dpath, prefix=".doctor_", delete=True):
                pass
            report.ok(label, f"Writable ({dpath})")
        except OSError as exc:
            report.fail(label, f"Not writable ({dpath}): {exc}")


def check_blender(report: DoctorReport, settings_cls) -> None:
    section("7. Blender 3D Engine & Headless Python")
    raw_setting = getattr(settings_cls, "BLENDER_EXECUTABLE", "") if settings_cls else ""
    env_path = os.getenv("BLENDER_PATH", "").strip().strip('"').strip("'")

    # Catch the exact os.getenv mismatch bug where Settings falls back to 'blender' while BLENDER_PATH is set
    if raw_setting == "blender" and env_path and Path(env_path).is_file():
        report.fail(
            "Settings.BLENDER_EXECUTABLE",
            f"Resolved to 'blender' even though BLENDER_PATH is set to {env_path}. Check config/settings.py!",
        )

    blender_exe = ""
    source = ""
    for candidate, src in [
        (raw_setting, "Settings.BLENDER_EXECUTABLE"),
        (env_path, "ENV:BLENDER_PATH"),
        (shutil.which("blender") or "", "System PATH"),
    ]:
        if candidate and Path(candidate).is_file():
            blender_exe, source = candidate, src
            break
        if candidate and shutil.which(candidate):
            blender_exe, source = shutil.which(candidate), f"{src} (PATH)"
            break

    if not blender_exe:
        hint = "Install Blender 5.2+ and set BLENDER_PATH in .env"
        if os.name == "nt":
            found = sorted(
                glob.glob(r"C:\Program Files\Blender Foundation\Blender *\blender.exe"),
                reverse=True,
            )
            if found:
                hint = f"Found on disk at {found[0]} — set BLENDER_PATH in .env"
        report.fail("Blender executable", hint)
        return

    report.ok("Blender executable", f"{source}: {blender_exe}")

    try:
        v_proc = subprocess.run([blender_exe, "--version"], capture_output=True, text=True, timeout=20)
        if v_proc.returncode == 0:
            first_line = (v_proc.stdout.strip().splitlines() or ["Unknown"])[0]
            report.ok("Blender version", first_line)
        else:
            report.fail("Blender version", f"Exit {v_proc.returncode}: {(v_proc.stderr or v_proc.stdout)[:160]}")
            return
    except Exception as exc:
        report.fail("Blender version", str(exc))
        return

    # Verify headless bpy + bmesh + Cycles CPU inside Blender's bundled Python
    try:
        expr = "import bpy, bmesh; print('BPY_OK', bpy.app.version_string)"
        b_proc = subprocess.run(
            [blender_exe, "--background", "--python-expr", expr],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if b_proc.returncode == 0 and "BPY_OK" in b_proc.stdout:
            report.ok("Headless bpy & bmesh", "Verified inside Blender bundled Python")
        else:
            report.fail("Headless bpy & bmesh", (b_proc.stderr or b_proc.stdout).strip()[:180])
    except Exception as exc:
        report.fail("Headless bpy & bmesh", str(exc))


def run_doctor(auto_fix: bool = False, live: bool = False, strict: bool = False) -> int:
    print("==================================================")
    print("  Sami Home Designer AI - Studio Doctor (v2)")
    print("==================================================")
    print(f"Project root: {PROJECT_ROOT}")

    report = DoctorReport()
    check_python_env(report)
    check_project_structure(report)
    check_dependencies(report)
    settings_cls, router_cls = check_module_contracts(report)
    check_env_and_providers(report, router_cls, live=live)
    check_directories(report, settings_cls, auto_fix=auto_fix)
    check_blender(report, settings_cls)

    print("\n==================================================")
    print(f"Summary: {report.passed} passed | {report.warned} warnings | {report.failed} failed")
    print("==================================================")

    if report.failed > 0:
        print("Status: UNHEALTHY - fix the [FAIL] items above before launching Streamlit.")
        return 1
    if strict and report.warned > 0:
        print("Status: WARNINGS PRESENT (--strict enabled).")
        return 1

    print("Status: READY - launch with: streamlit run app.py")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Health check for Sami Home Designer AI Studio")
    parser.add_argument("--fix", action="store_true", help="Create missing output/projects folders")
    parser.add_argument("--live", action="store_true", help="Ping configured AI provider APIs")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if warnings exist")
    args = parser.parse_args()
    sys.exit(run_doctor(auto_fix=args.fix, live=args.live, strict=args.strict))


if __name__ == "__main__":
    main()
