import os
import subprocess
from pathlib import Path

import streamlit as st

from config.settings import Settings
from engine.blender_engine import BlenderEngine
from engine.model_router import ModelRouter
from modules.concept_planner import ConceptPlanner
from modules.export_manager import ExportManager
from modules.geometry_generator import GeometryGenerator
from modules.image_analyzer import ImageAnalyzer
from modules.project_store import ProjectStore
from scripts.generate_drawings import generate_drawings
from modules.interior_planner import INTERIOR_THEMES, ROOM_PRESETS, InteriorPlanner
import pandas as pd
from modules.boq_estimator import BOQEstimator
from modules.mep_generator import MEPGenerator
from scripts.generate_mep_sheets import generate_mep_sheets
from datetime import datetime
from modules.project_packager import ProjectPackager



STEPS = [
    (1, "Start Project"),
    (2, "Upload 2D Floorplan"),
    (3, "Plan Summary & Options"),
    (4, "3D Blend & PDF Drawings"),
    (5, "Room Interiors"),
    (6, "MEP Layouts (Water/Drain/Elec)"),
    (7, "Material & Cost Estimate"),
    (8, "4-Side Colourful 3D Views"),
    (9, "Complete & Close Project"),
]

st.set_page_config(page_title="Sami Home Designer AI", page_icon="🏠", layout="wide")


def get_store() -> ProjectStore:
    return ProjectStore()


def get_router() -> ModelRouter:
    return ModelRouter()
from dotenv import load_dotenv

def get_router() -> ModelRouter:
    load_dotenv(override=True)
    return ModelRouter()

def render_sidebar(store: ProjectStore, router: ModelRouter):
    st.sidebar.title("🏠 Sami Home Designer")

    # Active project status
    active_id = st.session_state.get("active_project_id")
    state = None
    if active_id:
        try:
            state = store.load_state(active_id)
        except FileNotFoundError:
            st.session_state.pop("active_project_id", None)

    if state:
        st.sidebar.success(f"**Project:** {state['name']}\n\nStatus: `{state['status']}`")
        st.sidebar.markdown("### Workflow Progress")
        completed = set(state.get("completed_steps", []))
        current = st.session_state.get("nav_step", state.get("current_step", 1))

        for num, label in STEPS:
            icon = "✅" if num in completed else ("▶️" if num == current else "⬜")
            if st.sidebar.button(
                f"{icon} {num}. {label}",
                key=f"nav_btn_{num}",
                use_container_width=True,
                type="primary" if num == current else "secondary",
            ):
                st.session_state["nav_step"] = num
                st.rerun()
    else:
        st.sidebar.info("Create or resume a project in Step 1 to begin.")

    st.sidebar.divider()
    st.sidebar.markdown("### 🤖 Multi-Model Router")

    providers = router.get_providers()
    configured = router.configured_providers()

    for pid, pinfo in providers.items():
        status = "✅ Ready" if pid in configured else "⚠️ Missing key"
        st.sidebar.caption(f"{status} — **{pinfo['label']}** (`{pinfo.get('api_key_env', 'local')}`)")

    provider_choices = ["auto"] + configured
    chosen_provider = st.sidebar.selectbox(
        "Planning / Text Provider",
        options=provider_choices,
        index=0,
        help="'auto' tries Groq → Cohere → NVIDIA NIM → Gemini in order.",
    )
    chosen_model = None
    if chosen_provider != "auto":
        model_list = providers[chosen_provider].get("models", [])
        chosen_model = st.sidebar.selectbox("Model ID", options=model_list, index=0)
        if st.sidebar.button("Fetch Live Models", use_container_width=True):
            try:
                live = router.list_live_models(chosen_provider)
                providers[chosen_provider]["models"] = live[:30]
                router.save_config()
                st.sidebar.success(f"Loaded {len(live)} models.")
                st.rerun()
            except Exception as exc:
                st.sidebar.error(f"Could not list models: {exc}")

    st.session_state["planning_provider"] = chosen_provider
    st.session_state["planning_model"] = chosen_model

    with st.sidebar.expander("➕ Add Future Provider"):
        with st.form("add_provider_form"):
            new_id = st.text_input("Provider ID (e.g. openrouter, ollama)")
            new_label = st.text_input("Display Name")
            new_url = st.text_input("OpenAI-Compatible Base URL", placeholder="https://openrouter.ai/api/v1")
            new_env = st.text_input("API Key Env Var (blank for local)", placeholder="OPENROUTER_API_KEY")
            new_model = st.text_input("Default Model ID")
            if st.form_submit_button("Save to providers.json"):
                if new_id and new_url and new_model:
                    router.register_provider(new_id, new_label or new_id, new_url, new_env, new_model)
                    st.success(f"Added provider '{new_id}'. Add {new_env} to .env and reload.")
                    st.rerun()
                else:
                    st.error("Provider ID, Base URL, and Default Model ID are required.")

    return state


def step_1_start_project(store: ProjectStore):
    st.header("Step 1: Start or Resume a Project")
    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Create New Project")
        with st.form("create_project_form"):
            name = st.text_input("Project Name", placeholder="e.g., Bellary Courtyard Villa")
            location = st.text_input("City / Location", value="Bengaluru, Karnataka")
            plot_note = st.text_input("Plot Size / Facing (optional)", placeholder="e.g., 50x51 ft North-East Corner")
            submitted = st.form_submit_button("Create & Continue →", type="primary")
            if submitted:
                if not name.strip():
                    st.error("Please enter a project name.")
                else:
                    state = store.create_project(name, location, plot_note)
                    st.session_state["active_project_id"] = state["id"]
                    st.session_state["nav_step"] = 2
                    st.rerun()

    with col2:
        st.subheader("Resume Existing Project")
        existing = store.list_projects()
        if not existing:
            st.caption("No saved projects yet.")
        for proj in existing:
            with st.container(border=True):
                st.markdown(f"**{proj['name']}** — `{proj['status']}`")
                st.caption(
                    f"Location: {proj.get('location') or '-'} | "
                    f"Completed steps: {len(proj.get('completed_steps', []))}/9 | "
                    f"Updated: {proj.get('updated_at', '')}"
                )
                if st.button("Open Project", key=f"open_{proj['id']}"):
                    st.session_state["active_project_id"] = proj["id"]
                    st.session_state["nav_step"] = proj.get("current_step", 2)
                    st.rerun()


def step_2_upload_floorplan(store: ProjectStore, state: dict):
    st.header("Step 2: Upload 2D Floor Plan & Extract Geometry")
    pdir = store.project_dir(state["id"])

    uploaded = st.file_uploader("Upload 2D Floor Plan (PNG / JPG)", type=["png", "jpg", "jpeg", "webp"])
    saved_plan_rel = state.get("artifacts", {}).get("floorplan_image")
    plan_path = pdir / saved_plan_rel if saved_plan_rel else None

    if uploaded is not None:
        ext = Path(uploaded.name).suffix.lower() or ".png"
        plan_path = pdir / f"floorplan{ext}"
        plan_path.write_bytes(uploaded.getvalue())
        state["artifacts"]["floorplan_image"] = plan_path.name
        store.save_state(state)

    col_img, col_act = st.columns([1.2, 1])
    with col_img:
        if plan_path and plan_path.exists():
            st.image(str(plan_path), caption=f"Active Floor Plan: {plan_path.name}", use_container_width=True)
        else:
            st.info("Upload a clear 2D floor plan image to continue.")

    with col_act:
        st.subheader("AI Vision Extraction")
        st.caption(f"Primary Vision Model (from `.env`): `{Settings.GEMINI_MODEL}`")
        if plan_path and plan_path.exists():
            if st.button("🔍 Analyze Floor Plan", type="primary", use_container_width=True):
                with st.spinner("Analyzing rooms, walls, doors, and windows..."):
                    try:
                        analyzer = ImageAnalyzer()
                        analyzer.output_dir = pdir
                        plan_data = analyzer.extract_plan_data(str(plan_path))
                    except Exception as exc:
                        st.error(f"Analysis failed: {exc}")
                        plan_data = None

                if plan_data:
                    store.save_json(state["id"], "plan_data.json", plan_data)
                    state["artifacts"]["plan_data"] = "plan_data.json"
                    store.mark_step_complete(state, step=2, next_step=3)
                    st.success("Floor plan analyzed successfully!")
                    st.rerun()
                else:
                    st.error("Failed to extract plan data. Check console logs or API key.")

        existing_plan = store.load_json(state["id"], "plan_data.json")
        if existing_plan:
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Rooms", len(existing_plan.get("rooms", [])))
            m2.metric("Walls", len(existing_plan.get("walls", [])))
            m3.metric("Doors", len(existing_plan.get("doors", [])))
            m4.metric("Windows", len(existing_plan.get("windows", [])))
            with st.expander("View Extracted Plan JSON"):
                st.json(existing_plan)
            if st.button("Proceed to Step 3: Plan Summary & Options →", type="primary"):
                st.session_state["nav_step"] = 3
                st.rerun()


def step_3_summary_and_options(store: ProjectStore, router: ModelRouter, state: dict):
    st.header("Step 3: Plan Summary & Building Design Options")
    plan_data = store.load_json(state["id"], "plan_data.json")
    if not plan_data:
        st.warning("Complete Step 2 (Floor Plan Analysis) first.")
        return

    proposals = store.load_json(state["id"], "design_options.json")
    provider_id = st.session_state.get("planning_provider", "auto")
    model_id = st.session_state.get("planning_model")

    btn_label = "✨ Regenerate Design Options" if proposals else "✨ Generate Plan Summary & 3 Options"
    if st.button(btn_label, type="primary"):
        with st.spinner(f"Generating architectural options via {provider_id}..."):
            planner = ConceptPlanner(router)
            proposals, source = planner.generate_proposals(
                plan_data=plan_data,
                project_name=state["name"],
                location=state.get("location", "India"),
                provider_id=provider_id,
                model=model_id,
            )
            proposals["_generated_by"] = source
            store.save_json(state["id"], "design_options.json", proposals)
            state["artifacts"]["design_options"] = "design_options.json"
            store.save_state(state)
            st.rerun()

    if not proposals:
        st.info("Click the button above to summarize your floor plan and compare 3 building options.")
        return

    st.caption(f"Generated by: `{proposals.get('_generated_by', 'Unknown')}`")
    st.subheader("Executive Plan Summary")
    st.write(proposals.get("executive_summary", ""))

    recs = proposals.get("design_recommendations", [])
    if recs:
        st.markdown("**Key Architectural Recommendations:**")
        for r in recs:
            st.markdown(f"- {r}")

    st.divider()
    st.subheader("Compare & Select Building Option")

    area_sqft = float(plan_data.get("total_area", 0) or 0) * 10.7639
    options = proposals.get("options", [])
    cols = st.columns(len(options))
    selected_id = state.get("selected_option_id") or (options[0]["id"] if options else None)

    for col, opt in zip(cols, options):
        with col:
            is_sel = opt["id"] == selected_id
            with st.container(border=True):
                st.markdown(f"### {opt['title']}")
                st.caption(f"Style: **{opt.get('style_tag', '')}** | Tier: **{opt.get('finish_tier', '')}**")
                rate = float(opt.get("estimated_rate_per_sqft_inr", 2200))
                approx_lakhs = (area_sqft * rate) / 100000.0
                st.metric("Approx. Ballpark", f"₹{approx_lakhs:.1f} Lakhs" if area_sqft > 0 else f"₹{rate:.0f}/sq.ft")
                st.markdown(
                    f"- **Ceiling Height:** {opt.get('wall_height_m', 3.0)} m\n"
                    f"- **Ext. Wall:** {opt.get('exterior_wall_thickness_m', 0.23)} m\n"
                    f"- **Palette:** {opt.get('facade_palette', '')}"
                )
                for hi in opt.get("highlights", []):
                    st.markdown(f"✓ {hi}")
                if opt.get("tradeoffs"):
                    st.caption(f"Note: {opt['tradeoffs']}")

                if st.button(
                    "✅ Selected" if is_sel else "Select This Option",
                    key=f"sel_{opt['id']}",
                    type="primary" if is_sel else "secondary",
                    use_container_width=True,
                ):
                    state["selected_option_id"] = opt["id"]
                    store.save_state(state)
                    st.rerun()

    st.divider()
    if state.get("selected_option_id"):
        chosen = next((o for o in options if o["id"] == state["selected_option_id"]), None)
        st.success(f"Selected option ready: **{chosen['title'] if chosen else state['selected_option_id']}**")
        if st.button("🏗️ Develop Building (Go to Step 4) →", type="primary", use_container_width=True):
            store.mark_step_complete(state, step=3, next_step=4)
            st.session_state["nav_step"] = 4
            st.rerun()


def step_4_build_blend_and_pdf(store: ProjectStore, state: dict):
    st.header("Step 4: Generate 3D Blender Model & Elevated PDF Drawings")
    pdir = store.project_dir(state["id"])
    plan_data = store.load_json(state["id"], "plan_data.json")
    proposals = store.load_json(state["id"], "design_options.json")

    if not plan_data:
        st.warning("Complete Steps 2 and 3 first.")
        return

    chosen_opt = None
    if proposals and state.get("selected_option_id"):
        chosen_opt = next(
            (o for o in proposals.get("options", []) if o["id"] == state["selected_option_id"]),
            None,
        )

    if chosen_opt:
        st.info(
            f"**Building Option:** {chosen_opt['title']} | "
            f"Wall Height: `{chosen_opt.get('wall_height_m', 3.0)} m` | "
            f"Ext Wall: `{chosen_opt.get('exterior_wall_thickness_m', 0.23)} m`"
        )

    export_glb = st.checkbox("Also export .glb (3D Web / Viewer format)", value=False)

    if st.button("🚀 Build .blend + Architectural PDF Sheets", type="primary"):
        with st.spinner("Generating 3D geometry, Blender model, and 4-sheet A3 PDF..."):
            gen = GeometryGenerator()
            if chosen_opt:
                gen.wall_height = float(chosen_opt.get("wall_height_m", 3.0))
                gen.wall_thickness = float(chosen_opt.get("exterior_wall_thickness_m", 0.23))
                gen.interior_wall_thickness = float(chosen_opt.get("interior_wall_thickness_m", 0.12))
                gen.floor_thickness = float(chosen_opt.get("floor_thickness_m", 0.15))

            geometry = gen.generate_3d_definition(plan_data)
            geom_path = store.save_json(state["id"], "house_geometry.json", geometry)

            blend_path = pdir / "house_model.blend"
            blender = BlenderEngine()
            ok = blender.run_blender(str(geom_path), str(blend_path))
            if not ok or not blend_path.exists():
                st.error("Blender generation failed. Check terminal output and BLENDER_PATH in .env.")
                return

            pdf_path = pdir / "architectural_drawings.pdf"
            generate_drawings(str(geom_path), str(pdf_path))

            state["artifacts"]["geometry"] = geom_path.name
            state["artifacts"]["blend"] = blend_path.name
            state["artifacts"]["drawings_pdf"] = pdf_path.name

            if export_glb:
                try:
                    glb_path = pdir / "house_model.glb"
                    ExportManager().export_to_glb(str(blend_path), str(glb_path))
                    if glb_path.exists():
                        state["artifacts"]["glb"] = glb_path.name
                except Exception as exc:
                    st.warning(f"GLB export skipped: {exc}")

            store.mark_step_complete(state, step=4, next_step=5)
            st.success("3D model and 4-sheet architectural drawings generated!")
            st.rerun()

    # Downloads & quick launch
    blend_file = pdir / "house_model.blend"
    pdf_file = pdir / "architectural_drawings.pdf"
    glb_file = pdir / "house_model.glb"

    if blend_file.exists() or pdf_file.exists():
        st.divider()
        st.subheader("Generated Deliverables")
        c1, c2, c3 = st.columns(3)
        if blend_file.exists():
            with c1:
                st.download_button(
                    "⬇️ Download house_model.blend",
                    data=blend_file.read_bytes(),
                    file_name=f"{state['id']}.blend",
                    use_container_width=True,
                )
                if st.button("🖥️ Open in Blender", use_container_width=True):
                    subprocess.Popen([Settings.BLENDER_EXECUTABLE, str(blend_file)])
        if pdf_file.exists():
            with c2:
                st.download_button(
                    "⬇️ Download Architectural PDF (4 Sheets)",
                    data=pdf_file.read_bytes(),
                    file_name=f"{state['id']}_drawings.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                )
        if glb_file.exists():
            with c3:
                st.download_button(
                    "⬇️ Download house_model.glb",
                    data=glb_file.read_bytes(),
                    file_name=f"{state['id']}.glb",
                    use_container_width=True,
                )

def step_5_room_interiors(store: ProjectStore, router: ModelRouter, state: dict):
    st.header("Step 5: Build Room-by-Room Interiors")
    pdir = store.project_dir(state["id"])
    geom = store.load_json(state["id"], "house_geometry.json")
    blend_shell = pdir / "house_model.blend"

    if not geom or not blend_shell.exists():
        st.warning("Complete Step 4 (Build .blend + PDF Drawings) first.")
        return

    planner = InteriorPlanner(router)
    saved_cfg = store.load_json(state["id"], "interior_room_config.json")
    room_configs = saved_cfg if saved_cfg else planner.build_default_room_config(geom)

    col_top1, col_top2 = st.columns([1.2, 1])
    with col_top1:
        theme = st.selectbox(
            "Interior Style Theme",
            options=list(INTERIOR_THEMES.keys()),
            index=list(INTERIOR_THEMES.keys()).index(state.get("interior_theme", "Heritage Brick & Wood"))
            if state.get("interior_theme") in INTERIOR_THEMES else 0,
        )
    with col_top2:
        st.caption("Adjust each room's furniture preset & density below, then click **Build Interiors in Blender**.")

    updated_configs = []
    for cfg in room_configs:
        c1, c2, c3 = st.columns([2.2, 1.4, 1.2])
        with c1:
            st.markdown(f"**{cfg['name']}** (`{cfg['width']} m × {cfg['height']} m`)")
        with c2:
            p_idx = ROOM_PRESETS.index(cfg["preset"]) if cfg["preset"] in ROOM_PRESETS else 0
            preset = st.selectbox(
                "Preset", ROOM_PRESETS, index=p_idx, key=f"preset_{state['id']}_{cfg['index']}", label_visibility="collapsed"
            )
        with c3:
            dens_opts = ["Minimal", "Standard", "Rich"]
            d_idx = dens_opts.index(cfg.get("density", "Standard"))
            density = st.selectbox(
                "Density", dens_opts, index=d_idx, key=f"dens_{state['id']}_{cfg['index']}", label_visibility="collapsed"
            )
        updated_configs.append({**cfg, "preset": preset, "density": density})

    col_b1, col_b2 = st.columns(2)
    with col_b1:
        if st.button("🛋️ Build Interiors in Blender", type="primary", use_container_width=True):
            with st.spinner("Generating parametric furniture & fixtures in Blender..."):
                state["interior_theme"] = theme
                store.save_json(state["id"], "interior_room_config.json", updated_configs)
                interior_plan = planner.generate_interior_plan(geom, updated_configs, theme=theme)
                interiors_json = store.save_json(state["id"], "interiors.json", interior_plan)
                out_blend = pdir / "house_model_interiors.blend"

                cmd = [
                    Settings.BLENDER_EXECUTABLE,
                    "--background",
                    "--python",
                    str(Path("scripts") / "blender_interiors.py"),
                    "--",
                    str(blend_shell),
                    str(interiors_json),
                    str(out_blend),
                ]
                res = subprocess.run(cmd, capture_output=True, text=True)
                if res.returncode != 0 or not out_blend.exists():
                    st.error("Blender interior generation failed.")
                    st.code(res.stderr or res.stdout)
                    return

                state["artifacts"]["interiors_json"] = interiors_json.name
                state["artifacts"]["blend_interiors"] = out_blend.name
                store.mark_step_complete(state, step=5, next_step=6)
                st.success(f"Built {len(interior_plan['items'])} furniture/fixture items!")
                st.rerun()

    with col_b2:
        if st.button("✨ Generate AI Room Decor Notes", use_container_width=True):
            with st.spinner("Generating room-by-room styling tips..."):
                try:
                    notes, src = planner.generate_ai_styling_notes(
                        updated_configs,
                        theme=theme,
                        provider_id=st.session_state.get("planning_provider", "auto"),
                        model=st.session_state.get("planning_model"),
                    )
                    state["interior_notes"] = notes
                    state["interior_notes_src"] = src
                    store.save_state(state)
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not generate styling notes: {exc}")

    if state.get("interior_notes"):
        with st.expander(f"AI Interior Styling Guide ({state.get('interior_notes_src', '')})", expanded=True):
            st.markdown(state["interior_notes"])

    out_blend = pdir / "house_model_interiors.blend"
    interiors_data = store.load_json(state["id"], "interiors.json")
    if out_blend.exists() and interiors_data:
        st.divider()
        st.subheader(f"Furnished Model Ready ({len(interiors_data.get('items', []))} items)")
        c1, c2, c3 = st.columns(3)
        with c1:
            st.download_button(
                "⬇️ Download Furnished .blend",
                data=out_blend.read_bytes(),
                file_name=f"{state['id']}_interiors.blend",
                use_container_width=True,
            )
        with c2:
            if st.button("🖥️ Open Furnished Model in Blender", use_container_width=True):
                subprocess.Popen([Settings.BLENDER_EXECUTABLE, str(out_blend)])
        with c3:
            if st.button("Jump to Step 8: Render 4 Sides →", type="primary", use_container_width=True):
                st.session_state["nav_step"] = 8
                st.rerun()

def step_6_mep_layouts(store: ProjectStore, state: dict):
    st.header("Step 6: Schematic MEP Layouts (Fresh Water / Drainage / Electrical)")
    pdir = store.project_dir(state["id"])
    geom_path = pdir / "house_geometry.json"

    if not geom_path.exists():
        st.warning("Complete Step 4 (Build .blend + PDF Drawings) first.")
        return

    geom = store.load_json(state["id"], "house_geometry.json")
    room_cfg = store.load_json(state["id"], "interior_room_config.json") or []

    c1, c2 = st.columns([1.2, 1])
    with c1:
        road_side = st.selectbox(
            "Municipal Road / Main Sewer Side",
            ["North", "South", "East", "West"],
            index=["North", "South", "East", "West"].index(state.get("mep_road_side", "North")),
        )
    with c2:
        st.caption("Generates 3 color-coded A3 sheets (`M-01` Fresh Water, `M-02` Drainage, `M-03` Electrical).")

    if st.button("⚡ Generate MEP Layouts & PDF", type="primary"):
        with st.spinner("Routing Fresh Water, Drainage, and Electrical layers..."):
            mep_data = MEPGenerator().generate_mep(geom, room_configs=room_cfg, road_side=road_side)
            store.save_json(state["id"], "mep_data.json", mep_data)
            paths = generate_mep_sheets(str(geom_path), mep_data, str(pdir))
            state["mep_road_side"] = road_side
            state["artifacts"]["mep_json"] = "mep_data.json"
            state["artifacts"]["mep_pdf"] = Path(paths["pdf"]).name
            store.mark_step_complete(state, step=6, next_step=7)
            st.success("All 3 schematic MEP sheets generated!")
            st.rerun()

    mep_data = store.load_json(state["id"], "mep_data.json")
    mep_pdf = pdir / "mep_layouts.pdf"
    if mep_data:
        s = mep_data.get("summary", {})
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("Water Fixtures", s.get("water_fixtures", 0))
        m2.metric("Drainage ICs", s.get("inspection_chambers", 0))
        m3.metric("Ceiling Lights", s.get("lights", 0))
        m4.metric("Fans / ACs", f"{s.get('fans', 0)} / {s.get('ac_points', 0)}")
        m5.metric("16A Power Pts", s.get("power_16a", 0))

        t1, t2, t3 = st.tabs(["💧 M-01 Fresh Water", "🚰 M-02 Drainage & Sewage", "⚡ M-03 Electrical"])
        with t1:
            if (pdir / "mep_water.png").exists():
                st.image(str(pdir / "mep_water.png"), use_container_width=True)
        with t2:
            if (pdir / "mep_drainage.png").exists():
                st.image(str(pdir / "mep_drainage.png"), use_container_width=True)
        with t3:
            if (pdir / "mep_electrical.png").exists():
                st.image(str(pdir / "mep_electrical.png"), use_container_width=True)

        st.divider()
        b1, b2 = st.columns(2)
        with b1:
            if mep_pdf.exists():
                st.download_button(
                    "⬇️ Download MEP Layouts PDF (3 A3 Sheets)",
                    data=mep_pdf.read_bytes(),
                    file_name=f"{state['id']}_mep_layouts.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                )
        with b2:
            if st.button("Proceed to Step 7: Material & Cost Estimate →", type="primary", use_container_width=True):
                st.session_state["nav_step"] = 7
                st.rerun()


def step_7_material_cost(store: ProjectStore, state: dict):
    st.header("Step 7: Approximate Material & Cost Estimate (BOQ)")
    pdir = store.project_dir(state["id"])
    geom = store.load_json(state["id"], "house_geometry.json")

    if not geom:
        st.warning("Complete Step 4 (Build .blend + PDF Drawings) first.")
        return

    mep_data = store.load_json(state["id"], "mep_data.json")
    proposals = store.load_json(state["id"], "design_options.json")
    default_tier = "Standard"
    if proposals and state.get("selected_option_id"):
        opt = next((o for o in proposals.get("options", []) if o["id"] == state["selected_option_id"]), None)
        if opt and opt.get("finish_tier") in ("Economy", "Standard", "Premium"):
            default_tier = opt["finish_tier"]

    c1, c2, c3 = st.columns([1.2, 1.2, 1])
    with c1:
        tier = st.selectbox(
            "Finish & Specification Tier",
            ["Economy", "Standard", "Premium"],
            index=["Economy", "Standard", "Premium"].index(state.get("boq_tier", default_tier)),
        )
    with c2:
        contingency = st.slider("Contingency & Escalation (%)", 0, 20, int(state.get("boq_contingency", 10)))
    with c3:
        st.write("")
        recalc = st.button("🧮 Calculate / Reset BOQ", type="primary", use_container_width=True)

    saved_boq = store.load_json(state["id"], "boq_estimate.json")
    if recalc or not saved_boq:
        saved_boq = BOQEstimator().estimate(geom, mep_data=mep_data, finish_tier=tier, contingency_pct=float(contingency))
        state["boq_tier"] = tier
        state["boq_contingency"] = contingency
        store.save_json(state["id"], "boq_estimate.json", saved_boq)
        state["artifacts"]["boq_json"] = "boq_estimate.json"
        store.mark_step_complete(state, step=7, next_step=8)
        if recalc:
            st.rerun()

    st.caption("Edit **Qty** or **Rate_INR** directly in the table below to match local contractor quotes, then click **Save Edited BOQ**.")
    df = pd.DataFrame(saved_boq["items"])
    edited_df = st.data_editor(
        df,
        use_container_width=True,
        hide_index=True,
        disabled=["Category", "Item", "Unit", "Amount_INR"],
        column_config={
            "Qty": st.column_config.NumberColumn("Qty", min_value=0.0, format="%.1f"),
            "Rate_INR": st.column_config.NumberColumn("Unit Rate (₹)", min_value=0.0, format="₹%.1f"),
            "Amount_INR": st.column_config.NumberColumn("Amount (₹)", format="₹%,.0f"),
        },
    )

    # Live recalculation from edited table
    edited_df["Amount_INR"] = (edited_df["Qty"].astype(float) * edited_df["Rate_INR"].astype(float)).round(0)
    subtotal = float(edited_df["Amount_INR"].sum())
    cont_amt = round(subtotal * (contingency / 100.0), 0)
    grand_total = subtotal + cont_amt
    area_sqft = float(saved_boq.get("footprint_sqft", 1.0))

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Built-up Footprint", f"{area_sqft:,.0f} sq.ft")
    k2.metric("Base Cost", f"₹{subtotal / 1e5:.2f} Lakhs")
    k3.metric(f"Contingency ({contingency}%)", f"₹{cont_amt / 1e5:.2f} Lakhs")
    k4.metric("Grand Total", f"₹{grand_total / 1e5:.2f} Lakhs", delta=f"₹{grand_total / area_sqft:,.0f} / sq.ft", delta_color="off")

    b1, b2, b3 = st.columns(3)
    with b1:
        if st.button("💾 Save Edited BOQ", type="primary", use_container_width=True):
            saved_boq["items"] = edited_df.to_dict(orient="records")
            saved_boq["finish_tier"] = tier
            saved_boq["contingency_pct"] = float(contingency)
            saved_boq["subtotal_inr"] = subtotal
            saved_boq["contingency_inr"] = cont_amt
            saved_boq["grand_total_inr"] = grand_total
            saved_boq["rate_per_sqft_inr"] = round(grand_total / area_sqft, 0)
            store.save_json(state["id"], "boq_estimate.json", saved_boq)
            csv_path = pdir / "boq_estimate.csv"
            edited_df.to_csv(csv_path, index=False)
            state["artifacts"]["boq_csv"] = csv_path.name
            store.mark_step_complete(state, step=7, next_step=8)
            st.success("BOQ saved to project folder!")
    with b2:
        st.download_button(
            "⬇️ Download BOQ (.csv)",
            data=edited_df.to_csv(index=False).encode("utf-8"),
            file_name=f"{state['id']}_boq.csv",
            mime="text/csv",
            use_container_width=True,
        )
    with b3:
        if st.button("Go to Step 9: Complete & Close →", use_container_width=True):
            st.session_state["nav_step"] = 9
            st.rerun()

    st.caption("Preliminary ballpark estimate only — site soil depth, compound wall, sump/overhead tank, lift, and municipal approvals are extra.")

def step_8_colourful_renders(store: ProjectStore, state: dict):
    st.header("Step 8: Colourful 3D Views (All 4 Sides + Aerial)")
    pdir = store.project_dir(state["id"])
    geom_path = pdir / "house_geometry.json"
    blend_interiors = pdir / "house_model_interiors.blend"
    blend_shell = pdir / "house_model.blend"
    source_blend = blend_interiors if blend_interiors.exists() else blend_shell

    if not geom_path.exists() or not source_blend.exists():
        st.warning("Complete Step 4 (and optionally Step 5) before rendering.")
        return

    st.caption(f"Rendering source model: `{source_blend.name}` (CPU Cycles with denoising)")

    c1, c2, c3 = st.columns(3)
    with c1:
        palette = st.selectbox(
            "Exterior Colour Palette",
            options=["Heritage Brick & Stone", "Modern Villa", "Warm Terracotta & Cream"],
            index=0,
        )
    with c2:
        add_roof = st.checkbox("Include Roof Slab & Parapet", value=True, help="Uncheck to view furnished rooms clearly from above.")
    with c3:
        quality = st.selectbox("Render Speed / Quality", ["Fast (12 samples)", "Standard (20 samples)", "Crisp (32 samples)"], index=0)
        samples = 12 if "12" in quality else (20 if "20" in quality else 32)

    renders_dir = pdir / "renders"
    if st.button("🎨 Render All 4 Sides + Aerial View", type="primary"):
        with st.spinner("Rendering 5 colourful exterior views in Blender (typically 30–60s on CPU)..."):
            cmd = [
                Settings.BLENDER_EXECUTABLE,
                "--background",
                "--python",
                str(Path("scripts") / "blender_render_4sides.py"),
                "--",
                str(source_blend),
                str(geom_path),
                str(renders_dir),
                palette,
                str(add_roof).lower(),
                str(samples),
            ]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                st.error("Blender rendering failed.")
                st.code(res.stderr or res.stdout)
                return
            state["artifacts"]["renders_dir"] = "renders"
            store.mark_step_complete(state, step=8)
            st.success("All 4 sides + aerial view rendered!")
            st.rerun()

    view_cards = [
        ("South (Front) View", renders_dir / "render_south.png"),
        ("North (Rear) View", renders_dir / "render_north.png"),
        ("East (Right) View", renders_dir / "render_east.png"),
        ("West (Left) View", renders_dir / "render_west.png"),
    ]
    existing_views = [(lbl, p) for lbl, p in view_cards if p.exists()]
    aerial_path = renders_dir / "render_aerial.png"

    if existing_views:
        st.divider()
        r1c1, r1c2 = st.columns(2)
        r2c1, r2c2 = st.columns(2)
        slots = [r1c1, r1c2, r2c1, r2c2]
        for slot, (lbl, img_path) in zip(slots, existing_views):
            with slot:
                st.image(str(img_path), caption=lbl, use_container_width=True)
                st.download_button(
                    f"⬇️ {lbl}", data=img_path.read_bytes(), file_name=img_path.name, mime="image/png", use_container_width=True
                )

    if aerial_path.exists():
        st.subheader("3D Isometric Aerial View")
        st.image(str(aerial_path), caption="Aerial Overview", use_container_width=True)
        st.download_button(
            "⬇️ Download Aerial View", data=aerial_path.read_bytes(), file_name=aerial_path.name, mime="image/png"
        )

def step_9_complete_and_close(store: ProjectStore, router: ModelRouter, state: dict):
    st.header("Step 9: Complete, Package & Close Project")
    pdir = store.project_dir(state["id"])
    packager = ProjectPackager(router)

    is_closed = state.get("status") == "completed"
    if is_closed:
        st.success(
            f"This project was completed and closed on `{state.get('closed_at', '-')}`. "
            "You can still download the final archive below or reopen it for edits."
        )

    # 1. Deliverable readiness audit
    audit_rows = packager.audit_deliverables(pdir)
    ready_count = sum(1 for r in audit_rows if r["Status"] == "Ready")
    total_count = len(audit_rows)

    m1, m2, m3 = st.columns(3)
    m1.metric("Completed Workflow Steps", f"{len(state.get('completed_steps', []))}/9")
    m2.metric("Deliverables Ready", f"{ready_count}/{total_count}")
    m3.metric("Project Status", state.get("status", "active").upper())

    st.subheader("Deliverable Audit")
    st.dataframe(pd.DataFrame(audit_rows), use_container_width=True, hide_index=True)

    # 2. Optional AI Executive Handover Brief
    st.divider()
    st.subheader("Project Handover Brief & Complete ZIP Package")

    c1, c2 = st.columns(2)
    with c1:
        if st.button("📝 Generate AI Handover Brief", use_container_width=True):
            with st.spinner("Drafting handover brief via Multi-Model Router..."):
                try:
                    brief, src = packager.generate_ai_handover_brief(
                        state=state,
                        project_dir=pdir,
                        provider_id=st.session_state.get("planning_provider", "auto"),
                        model=st.session_state.get("planning_model"),
                    )
                    state["handover_brief"] = brief
                    state["handover_brief_src"] = src
                    store.save_state(state)
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not generate AI brief: {exc}")

    with c2:
        if st.button("📦 Build Handover Report & Complete ZIP", type="primary", use_container_width=True):
            with st.spinner("Compiling PROJECT_SUMMARY.md and packaging all deliverables..."):
                summary_path = packager.write_summary_markdown(
                    state=state,
                    project_dir=pdir,
                    ai_brief=state.get("handover_brief", ""),
                    ai_source=state.get("handover_brief_src", ""),
                )
                zip_path, count = packager.create_archive(state, pdir)
                state["artifacts"]["summary_md"] = summary_path.name
                state["artifacts"]["final_zip"] = zip_path.name
                state["last_packaged_files"] = count
                store.save_state(state)
                st.success(f"Packaged {count} files into `{zip_path.name}`!")
                st.rerun()

    if state.get("handover_brief"):
        with st.expander(f"Executive Handover Brief ({state.get('handover_brief_src', '')})", expanded=True):
            st.markdown(state["handover_brief"])

    # 3. Downloads + Close / Reopen controls
    zip_file = pdir / f"{state['id']}_complete.zip"
    summary_file = pdir / "PROJECT_SUMMARY.md"

    if zip_file.exists() or summary_file.exists():
        st.divider()
        d1, d2, d3 = st.columns(3)
        with d1:
            if zip_file.exists():
                size_mb = zip_file.stat().st_size / (1024 * 1024)
                st.download_button(
                    f"⬇️ Download Complete ZIP ({size_mb:.2f} MB)",
                    data=zip_file.read_bytes(),
                    file_name=zip_file.name,
                    mime="application/zip",
                    type="primary",
                    use_container_width=True,
                )
        with d2:
            if summary_file.exists():
                st.download_button(
                    "⬇️ Download PROJECT_SUMMARY.md",
                    data=summary_file.read_bytes(),
                    file_name=f"{state['id']}_SUMMARY.md",
                    mime="text/markdown",
                    use_container_width=True,
                )
        with d3:
            if not is_closed:
                if st.button("✅ Mark Complete & Close Project", use_container_width=True):
                    state["status"] = "completed"
                    state["closed_at"] = datetime.now().isoformat(timespec="seconds")
                    store.mark_step_complete(state, step=9, next_step=9)
                    st.balloons()
                    st.rerun()
            else:
                if st.button("🔓 Reopen Project for Edits", use_container_width=True):
                    state["status"] = "active"
                    store.save_state(state)
                    st.rerun()

    if is_closed:
        st.divider()
        if st.button("🏠 Start a New Project →", type="primary"):
            st.session_state.pop("active_project_id", None)
            st.session_state["nav_step"] = 1
            st.rerun()

import os
import subprocess
from pathlib import Path

import streamlit as st

from config.settings import Settings
from engine.blender_engine import BlenderEngine
from engine.model_router import ModelRouter
from modules.concept_planner import ConceptPlanner
from modules.export_manager import ExportManager
from modules.geometry_generator import GeometryGenerator
from modules.image_analyzer import ImageAnalyzer
from modules.project_store import ProjectStore
from scripts.generate_drawings import generate_drawings

STEPS = [
    (1, "Start Project"),
    (2, "Upload 2D Floorplan"),
    (3, "Plan Summary & Options"),
    (4, "3D Blend & PDF Drawings"),
    (5, "Room Interiors"),
    (6, "MEP Layouts (Water/Drain/Elec)"),
    (7, "Material & Cost Estimate"),
    (8, "4-Side Colourful 3D Views"),
    (9, "Complete & Close Project"),
]

st.set_page_config(page_title="Sami Home Designer AI", page_icon="🏠", layout="wide")


def get_store() -> ProjectStore:
    return ProjectStore()


def get_router() -> ModelRouter:
    return ModelRouter()


def render_sidebar(store: ProjectStore, router: ModelRouter):
    st.sidebar.title("🏠 Sami Home Designer")

    # Active project status
    active_id = st.session_state.get("active_project_id")
    state = None
    if active_id:
        try:
            state = store.load_state(active_id)
        except FileNotFoundError:
            st.session_state.pop("active_project_id", None)

    if state:
        st.sidebar.success(f"**Project:** {state['name']}\n\nStatus: `{state['status']}`")
        st.sidebar.markdown("### Workflow Progress")
        completed = set(state.get("completed_steps", []))
        current = st.session_state.get("nav_step", state.get("current_step", 1))

        for num, label in STEPS:
            icon = "✅" if num in completed else ("▶️" if num == current else "⬜")
            if st.sidebar.button(
                f"{icon} {num}. {label}",
                key=f"nav_btn_{num}",
                use_container_width=True,
                type="primary" if num == current else "secondary",
            ):
                st.session_state["nav_step"] = num
                st.rerun()
    else:
        st.sidebar.info("Create or resume a project in Step 1 to begin.")

    st.sidebar.divider()
    st.sidebar.markdown("### 🤖 Multi-Model Router")

    providers = router.get_providers()
    configured = router.configured_providers()

    for pid, pinfo in providers.items():
        badge = "🟢" if pid in configured else "⚪"
        st.sidebar.caption(f"{badge} **{pinfo['label']}** (`{pinfo.get('api_key_env', 'local')}`)")

    provider_choices = ["auto"] + configured
    chosen_provider = st.sidebar.selectbox(
        "Planning / Text Provider",
        options=provider_choices,
        index=0,
        help="'auto' tries Groq → Cohere → NVIDIA NIM → Gemini in order.",
    )
    chosen_model = None
    if chosen_provider != "auto":
        model_list = providers[chosen_provider].get("models", [])
        chosen_model = st.sidebar.selectbox("Model ID", options=model_list, index=0)
        if st.sidebar.button("Fetch Live Models", use_container_width=True):
            try:
                live = router.list_live_models(chosen_provider)
                providers[chosen_provider]["models"] = live[:30]
                router.save_config()
                st.sidebar.success(f"Loaded {len(live)} models.")
                st.rerun()
            except Exception as exc:
                st.sidebar.error(f"Could not list models: {exc}")

    st.session_state["planning_provider"] = chosen_provider
    st.session_state["planning_model"] = chosen_model

    with st.sidebar.expander("➕ Add Future Provider"):
        with st.form("add_provider_form"):
            new_id = st.text_input("Provider ID (e.g. openrouter, ollama)")
            new_label = st.text_input("Display Name")
            new_url = st.text_input("OpenAI-Compatible Base URL", placeholder="https://openrouter.ai/api/v1")
            new_env = st.text_input("API Key Env Var (blank for local)", placeholder="OPENROUTER_API_KEY")
            new_model = st.text_input("Default Model ID")
            if st.form_submit_button("Save to providers.json"):
                if new_id and new_url and new_model:
                    router.register_provider(new_id, new_label or new_id, new_url, new_env, new_model)
                    st.success(f"Added provider '{new_id}'. Add {new_env} to .env and reload.")
                    st.rerun()
                else:
                    st.error("Provider ID, Base URL, and Default Model ID are required.")

    return state


def step_1_start_project(store: ProjectStore):
    st.header("Step 1: Start or Resume a Project")
    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Create New Project")
        with st.form("create_project_form"):
            name = st.text_input("Project Name", placeholder="e.g., Bellary Courtyard Villa")
            location = st.text_input("City / Location", value="Bengaluru, Karnataka")
            plot_note = st.text_input("Plot Size / Facing (optional)", placeholder="e.g., 50x51 ft North-East Corner")
            submitted = st.form_submit_button("Create & Continue →", type="primary")
            if submitted:
                if not name.strip():
                    st.error("Please enter a project name.")
                else:
                    state = store.create_project(name, location, plot_note)
                    st.session_state["active_project_id"] = state["id"]
                    st.session_state["nav_step"] = 2
                    st.rerun()

    with col2:
        st.subheader("Resume Existing Project")
        existing = store.list_projects()
        if not existing:
            st.caption("No saved projects yet.")
        for proj in existing:
            with st.container(border=True):
                st.markdown(f"**{proj['name']}** — `{proj['status']}`")
                st.caption(
                    f"Location: {proj.get('location') or '-'} | "
                    f"Completed steps: {len(proj.get('completed_steps', []))}/9 | "
                    f"Updated: {proj.get('updated_at', '')}"
                )
                if st.button("Open Project", key=f"open_{proj['id']}"):
                    st.session_state["active_project_id"] = proj["id"]
                    st.session_state["nav_step"] = proj.get("current_step", 2)
                    st.rerun()


def step_2_upload_floorplan(store: ProjectStore, state: dict):
    st.header("Step 2: Upload 2D Floor Plan & Extract Geometry")
    pdir = store.project_dir(state["id"])

    uploaded = st.file_uploader("Upload 2D Floor Plan (PNG / JPG)", type=["png", "jpg", "jpeg", "webp"])
    saved_plan_rel = state.get("artifacts", {}).get("floorplan_image")
    plan_path = pdir / saved_plan_rel if saved_plan_rel else None

    if uploaded is not None:
        ext = Path(uploaded.name).suffix.lower() or ".png"
        plan_path = pdir / f"floorplan{ext}"
        plan_path.write_bytes(uploaded.getvalue())
        state["artifacts"]["floorplan_image"] = plan_path.name
        store.save_state(state)

    col_img, col_act = st.columns([1.2, 1])
    with col_img:
        if plan_path and plan_path.exists():
            st.image(str(plan_path), caption=f"Active Floor Plan: {plan_path.name}", use_container_width=True)
        else:
            st.info("Upload a clear 2D floor plan image to continue.")

    with col_act:
        st.subheader("AI Vision Extraction")
        st.caption(f"Primary Vision Model (from `.env`): `{Settings.GEMINI_MODEL}`")
        if plan_path and plan_path.exists():
            if st.button("🔍 Analyze Floor Plan", type="primary", use_container_width=True):
                with st.spinner("Analyzing rooms, walls, doors, and windows..."):
                    try:
                        analyzer = ImageAnalyzer()
                        analyzer.output_dir = pdir
                        plan_data = analyzer.extract_plan_data(str(plan_path))
                    except Exception as exc:
                        st.error(f"Analysis failed: {exc}")
                        plan_data = None

                if plan_data:
                    store.save_json(state["id"], "plan_data.json", plan_data)
                    state["artifacts"]["plan_data"] = "plan_data.json"
                    store.mark_step_complete(state, step=2, next_step=3)
                    st.success("Floor plan analyzed successfully!")
                    st.rerun()
                else:
                    st.error("Failed to extract plan data. Check console logs or API key.")

        existing_plan = store.load_json(state["id"], "plan_data.json")
        if existing_plan:
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Rooms", len(existing_plan.get("rooms", [])))
            m2.metric("Walls", len(existing_plan.get("walls", [])))
            m3.metric("Doors", len(existing_plan.get("doors", [])))
            m4.metric("Windows", len(existing_plan.get("windows", [])))
            with st.expander("View Extracted Plan JSON"):
                st.json(existing_plan)
            if st.button("Proceed to Step 3: Plan Summary & Options →", type="primary"):
                st.session_state["nav_step"] = 3
                st.rerun()


def step_3_summary_and_options(store: ProjectStore, router: ModelRouter, state: dict):
    st.header("Step 3: Plan Summary & Building Design Options")
    plan_data = store.load_json(state["id"], "plan_data.json")
    if not plan_data:
        st.warning("Complete Step 2 (Floor Plan Analysis) first.")
        return

    proposals = store.load_json(state["id"], "design_options.json")
    provider_id = st.session_state.get("planning_provider", "auto")
    model_id = st.session_state.get("planning_model")

    btn_label = "✨ Regenerate Design Options" if proposals else "✨ Generate Plan Summary & 3 Options"
    if st.button(btn_label, type="primary"):
        with st.spinner(f"Generating architectural options via {provider_id}..."):
            planner = ConceptPlanner(router)
            proposals, source = planner.generate_proposals(
                plan_data=plan_data,
                project_name=state["name"],
                location=state.get("location", "India"),
                provider_id=provider_id,
                model=model_id,
            )
            proposals["_generated_by"] = source
            store.save_json(state["id"], "design_options.json", proposals)
            state["artifacts"]["design_options"] = "design_options.json"
            store.save_state(state)
            st.rerun()

    if not proposals:
        st.info("Click the button above to summarize your floor plan and compare 3 building options.")
        return

    st.caption(f"Generated by: `{proposals.get('_generated_by', 'Unknown')}`")
    st.subheader("Executive Plan Summary")
    st.write(proposals.get("executive_summary", ""))

    recs = proposals.get("design_recommendations", [])
    if recs:
        st.markdown("**Key Architectural Recommendations:**")
        for r in recs:
            st.markdown(f"- {r}")

    st.divider()
    st.subheader("Compare & Select Building Option")

    area_sqft = float(plan_data.get("total_area", 0) or 0) * 10.7639
    options = proposals.get("options", [])
    cols = st.columns(len(options))
    selected_id = state.get("selected_option_id") or (options[0]["id"] if options else None)

    for col, opt in zip(cols, options):
        with col:
            is_sel = opt["id"] == selected_id
            with st.container(border=True):
                st.markdown(f"### {opt['title']}")
                st.caption(f"Style: **{opt.get('style_tag', '')}** | Tier: **{opt.get('finish_tier', '')}**")
                rate = float(opt.get("estimated_rate_per_sqft_inr", 2200))
                approx_lakhs = (area_sqft * rate) / 100000.0
                st.metric("Approx. Ballpark", f"₹{approx_lakhs:.1f} Lakhs" if area_sqft > 0 else f"₹{rate:.0f}/sq.ft")
                st.markdown(
                    f"- **Ceiling Height:** {opt.get('wall_height_m', 3.0)} m\n"
                    f"- **Ext. Wall:** {opt.get('exterior_wall_thickness_m', 0.23)} m\n"
                    f"- **Palette:** {opt.get('facade_palette', '')}"
                )
                for hi in opt.get("highlights", []):
                    st.markdown(f"✓ {hi}")
                if opt.get("tradeoffs"):
                    st.caption(f"Note: {opt['tradeoffs']}")

                if st.button(
                    "✅ Selected" if is_sel else "Select This Option",
                    key=f"sel_{opt['id']}",
                    type="primary" if is_sel else "secondary",
                    use_container_width=True,
                ):
                    state["selected_option_id"] = opt["id"]
                    store.save_state(state)
                    st.rerun()

    st.divider()
    if state.get("selected_option_id"):
        chosen = next((o for o in options if o["id"] == state["selected_option_id"]), None)
        st.success(f"Selected option ready: **{chosen['title'] if chosen else state['selected_option_id']}**")
        if st.button("🏗️ Develop Building (Go to Step 4) →", type="primary", use_container_width=True):
            store.mark_step_complete(state, step=3, next_step=4)
            st.session_state["nav_step"] = 4
            st.rerun()


def step_4_build_blend_and_pdf(store: ProjectStore, state: dict):
    st.header("Step 4: Generate 3D Blender Model & Elevated PDF Drawings")
    pdir = store.project_dir(state["id"])
    plan_data = store.load_json(state["id"], "plan_data.json")
    proposals = store.load_json(state["id"], "design_options.json")

    if not plan_data:
        st.warning("Complete Steps 2 and 3 first.")
        return

    chosen_opt = None
    if proposals and state.get("selected_option_id"):
        chosen_opt = next(
            (o for o in proposals.get("options", []) if o["id"] == state["selected_option_id"]),
            None,
        )

    if chosen_opt:
        st.info(
            f"**Building Option:** {chosen_opt['title']} | "
            f"Wall Height: `{chosen_opt.get('wall_height_m', 3.0)} m` | "
            f"Ext Wall: `{chosen_opt.get('exterior_wall_thickness_m', 0.23)} m`"
        )

    export_glb = st.checkbox("Also export .glb (3D Web / Viewer format)", value=False)

    if st.button("🚀 Build .blend + Architectural PDF Sheets", type="primary"):
        with st.spinner("Generating 3D geometry, Blender model, and 4-sheet A3 PDF..."):
            gen = GeometryGenerator()
            if chosen_opt:
                gen.wall_height = float(chosen_opt.get("wall_height_m", 3.0))
                gen.wall_thickness = float(chosen_opt.get("exterior_wall_thickness_m", 0.23))
                gen.interior_wall_thickness = float(chosen_opt.get("interior_wall_thickness_m", 0.12))
                gen.floor_thickness = float(chosen_opt.get("floor_thickness_m", 0.15))

            geometry = gen.generate_3d_definition(plan_data)
            geom_path = store.save_json(state["id"], "house_geometry.json", geometry)

            blend_path = pdir / "house_model.blend"
            blender = BlenderEngine()
            ok = blender.run_blender(str(geom_path), str(blend_path))
            if not ok or not blend_path.exists():
                st.error("Blender generation failed. Check terminal output and BLENDER_PATH in .env.")
                return

            pdf_path = pdir / "architectural_drawings.pdf"
            generate_drawings(str(geom_path), str(pdf_path))

            state["artifacts"]["geometry"] = geom_path.name
            state["artifacts"]["blend"] = blend_path.name
            state["artifacts"]["drawings_pdf"] = pdf_path.name

            if export_glb:
                try:
                    glb_path = pdir / "house_model.glb"
                    ExportManager().export_to_glb(str(blend_path), str(glb_path))
                    if glb_path.exists():
                        state["artifacts"]["glb"] = glb_path.name
                except Exception as exc:
                    st.warning(f"GLB export skipped: {exc}")

            store.mark_step_complete(state, step=4, next_step=5)
            st.success("3D model and 4-sheet architectural drawings generated!")
            st.rerun()

    # Downloads & quick launch
    blend_file = pdir / "house_model.blend"
    pdf_file = pdir / "architectural_drawings.pdf"
    glb_file = pdir / "house_model.glb"

    if blend_file.exists() or pdf_file.exists():
        st.divider()
        st.subheader("Generated Deliverables")
        c1, c2, c3 = st.columns(3)
        if blend_file.exists():
            with c1:
                st.download_button(
                    "⬇️ Download house_model.blend",
                    data=blend_file.read_bytes(),
                    file_name=f"{state['id']}.blend",
                    use_container_width=True,
                )
                if st.button("🖥️ Open in Blender", use_container_width=True):
                    subprocess.Popen([Settings.BLENDER_EXECUTABLE, str(blend_file)])
        if pdf_file.exists():
            with c2:
                st.download_button(
                    "⬇️ Download Architectural PDF (4 Sheets)",
                    data=pdf_file.read_bytes(),
                    file_name=f"{state['id']}_drawings.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                )
        if glb_file.exists():
            with c3:
                st.download_button(
                    "⬇️ Download house_model.glb",
                    data=glb_file.read_bytes(),
                    file_name=f"{state['id']}.glb",
                    use_container_width=True,
                )

def step_5_room_interiors(store: ProjectStore, router: ModelRouter, state: dict):
    st.header("Step 5: Build Room-by-Room Interiors")
    pdir = store.project_dir(state["id"])
    geom = store.load_json(state["id"], "house_geometry.json")
    blend_shell = pdir / "house_model.blend"

    if not geom or not blend_shell.exists():
        st.warning("Complete Step 4 (Build .blend + PDF Drawings) first.")
        return

    planner = InteriorPlanner(router)
    saved_cfg = store.load_json(state["id"], "interior_room_config.json")
    room_configs = saved_cfg if saved_cfg else planner.build_default_room_config(geom)

    col_top1, col_top2 = st.columns([1.2, 1])
    with col_top1:
        theme = st.selectbox(
            "Interior Style Theme",
            options=list(INTERIOR_THEMES.keys()),
            index=list(INTERIOR_THEMES.keys()).index(state.get("interior_theme", "Heritage Brick & Wood"))
            if state.get("interior_theme") in INTERIOR_THEMES else 0,
        )
    with col_top2:
        st.caption("Adjust each room's furniture preset & density below, then click **Build Interiors in Blender**.")

    updated_configs = []
    for cfg in room_configs:
        c1, c2, c3 = st.columns([2.2, 1.4, 1.2])
        with c1:
            st.markdown(f"**{cfg['name']}** (`{cfg['width']} m × {cfg['height']} m`)")
        with c2:
            p_idx = ROOM_PRESETS.index(cfg["preset"]) if cfg["preset"] in ROOM_PRESETS else 0
            preset = st.selectbox(
                "Preset", ROOM_PRESETS, index=p_idx, key=f"preset_{state['id']}_{cfg['index']}", label_visibility="collapsed"
            )
        with c3:
            dens_opts = ["Minimal", "Standard", "Rich"]
            d_idx = dens_opts.index(cfg.get("density", "Standard"))
            density = st.selectbox(
                "Density", dens_opts, index=d_idx, key=f"dens_{state['id']}_{cfg['index']}", label_visibility="collapsed"
            )
        updated_configs.append({**cfg, "preset": preset, "density": density})

    col_b1, col_b2 = st.columns(2)
    with col_b1:
        if st.button("🛋️ Build Interiors in Blender", type="primary", use_container_width=True):
            with st.spinner("Generating parametric furniture & fixtures in Blender..."):
                state["interior_theme"] = theme
                store.save_json(state["id"], "interior_room_config.json", updated_configs)
                interior_plan = planner.generate_interior_plan(geom, updated_configs, theme=theme)
                interiors_json = store.save_json(state["id"], "interiors.json", interior_plan)
                out_blend = pdir / "house_model_interiors.blend"

                cmd = [
                    Settings.BLENDER_EXECUTABLE,
                    "--background",
                    "--python",
                    str(Path("scripts") / "blender_interiors.py"),
                    "--",
                    str(blend_shell),
                    str(interiors_json),
                    str(out_blend),
                ]
                res = subprocess.run(cmd, capture_output=True, text=True)
                if res.returncode != 0 or not out_blend.exists():
                    st.error("Blender interior generation failed.")
                    st.code(res.stderr or res.stdout)
                    return

                state["artifacts"]["interiors_json"] = interiors_json.name
                state["artifacts"]["blend_interiors"] = out_blend.name
                store.mark_step_complete(state, step=5, next_step=6)
                st.success(f"Built {len(interior_plan['items'])} furniture/fixture items!")
                st.rerun()

    with col_b2:
        if st.button("✨ Generate AI Room Decor Notes", use_container_width=True):
            with st.spinner("Generating room-by-room styling tips..."):
                try:
                    notes, src = planner.generate_ai_styling_notes(
                        updated_configs,
                        theme=theme,
                        provider_id=st.session_state.get("planning_provider", "auto"),
                        model=st.session_state.get("planning_model"),
                    )
                    state["interior_notes"] = notes
                    state["interior_notes_src"] = src
                    store.save_state(state)
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not generate styling notes: {exc}")

    if state.get("interior_notes"):
        with st.expander(f"AI Interior Styling Guide ({state.get('interior_notes_src', '')})", expanded=True):
            st.markdown(state["interior_notes"])

    out_blend = pdir / "house_model_interiors.blend"
    interiors_data = store.load_json(state["id"], "interiors.json")
    if out_blend.exists() and interiors_data:
        st.divider()
        st.subheader(f"Furnished Model Ready ({len(interiors_data.get('items', []))} items)")
        c1, c2, c3 = st.columns(3)
        with c1:
            st.download_button(
                "⬇️ Download Furnished .blend",
                data=out_blend.read_bytes(),
                file_name=f"{state['id']}_interiors.blend",
                use_container_width=True,
            )
        with c2:
            if st.button("🖥️ Open Furnished Model in Blender", use_container_width=True):
                subprocess.Popen([Settings.BLENDER_EXECUTABLE, str(out_blend)])
        with c3:
            if st.button("Jump to Step 8: Render 4 Sides →", type="primary", use_container_width=True):
                st.session_state["nav_step"] = 8
                st.rerun()

def step_6_mep_layouts(store: ProjectStore, state: dict):
    st.header("Step 6: Schematic MEP Layouts (Fresh Water / Drainage / Electrical)")
    pdir = store.project_dir(state["id"])
    geom_path = pdir / "house_geometry.json"

    if not geom_path.exists():
        st.warning("Complete Step 4 (Build .blend + PDF Drawings) first.")
        return

    geom = store.load_json(state["id"], "house_geometry.json")
    room_cfg = store.load_json(state["id"], "interior_room_config.json") or []

    c1, c2 = st.columns([1.2, 1])
    with c1:
        road_side = st.selectbox(
            "Municipal Road / Main Sewer Side",
            ["North", "South", "East", "West"],
            index=["North", "South", "East", "West"].index(state.get("mep_road_side", "North")),
        )
    with c2:
        st.caption("Generates 3 color-coded A3 sheets (`M-01` Fresh Water, `M-02` Drainage, `M-03` Electrical).")

    if st.button("⚡ Generate MEP Layouts & PDF", type="primary"):
        with st.spinner("Routing Fresh Water, Drainage, and Electrical layers..."):
            mep_data = MEPGenerator().generate_mep(geom, room_configs=room_cfg, road_side=road_side)
            store.save_json(state["id"], "mep_data.json", mep_data)
            paths = generate_mep_sheets(str(geom_path), mep_data, str(pdir))
            state["mep_road_side"] = road_side
            state["artifacts"]["mep_json"] = "mep_data.json"
            state["artifacts"]["mep_pdf"] = Path(paths["pdf"]).name
            store.mark_step_complete(state, step=6, next_step=7)
            st.success("All 3 schematic MEP sheets generated!")
            st.rerun()

    mep_data = store.load_json(state["id"], "mep_data.json")
    mep_pdf = pdir / "mep_layouts.pdf"
    if mep_data:
        s = mep_data.get("summary", {})
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("Water Fixtures", s.get("water_fixtures", 0))
        m2.metric("Drainage ICs", s.get("inspection_chambers", 0))
        m3.metric("Ceiling Lights", s.get("lights", 0))
        m4.metric("Fans / ACs", f"{s.get('fans', 0)} / {s.get('ac_points', 0)}")
        m5.metric("16A Power Pts", s.get("power_16a", 0))

        t1, t2, t3 = st.tabs(["💧 M-01 Fresh Water", "🚰 M-02 Drainage & Sewage", "⚡ M-03 Electrical"])
        with t1:
            if (pdir / "mep_water.png").exists():
                st.image(str(pdir / "mep_water.png"), use_container_width=True)
        with t2:
            if (pdir / "mep_drainage.png").exists():
                st.image(str(pdir / "mep_drainage.png"), use_container_width=True)
        with t3:
            if (pdir / "mep_electrical.png").exists():
                st.image(str(pdir / "mep_electrical.png"), use_container_width=True)

        st.divider()
        b1, b2 = st.columns(2)
        with b1:
            if mep_pdf.exists():
                st.download_button(
                    "⬇️ Download MEP Layouts PDF (3 A3 Sheets)",
                    data=mep_pdf.read_bytes(),
                    file_name=f"{state['id']}_mep_layouts.pdf",
                    mime="application/pdf",
                    use_container_width=True,
                )
        with b2:
            if st.button("Proceed to Step 7: Material & Cost Estimate →", type="primary", use_container_width=True):
                st.session_state["nav_step"] = 7
                st.rerun()


def step_7_material_cost(store: ProjectStore, state: dict):
    st.header("Step 7: Approximate Material & Cost Estimate (BOQ)")
    pdir = store.project_dir(state["id"])
    geom = store.load_json(state["id"], "house_geometry.json")

    if not geom:
        st.warning("Complete Step 4 (Build .blend + PDF Drawings) first.")
        return

    mep_data = store.load_json(state["id"], "mep_data.json")
    proposals = store.load_json(state["id"], "design_options.json")
    default_tier = "Standard"
    if proposals and state.get("selected_option_id"):
        opt = next((o for o in proposals.get("options", []) if o["id"] == state["selected_option_id"]), None)
        if opt and opt.get("finish_tier") in ("Economy", "Standard", "Premium"):
            default_tier = opt["finish_tier"]

    c1, c2, c3 = st.columns([1.2, 1.2, 1])
    with c1:
        tier = st.selectbox(
            "Finish & Specification Tier",
            ["Economy", "Standard", "Premium"],
            index=["Economy", "Standard", "Premium"].index(state.get("boq_tier", default_tier)),
        )
    with c2:
        contingency = st.slider("Contingency & Escalation (%)", 0, 20, int(state.get("boq_contingency", 10)))
    with c3:
        st.write("")
        recalc = st.button("🧮 Calculate / Reset BOQ", type="primary", use_container_width=True)

    saved_boq = store.load_json(state["id"], "boq_estimate.json")
    if recalc or not saved_boq:
        saved_boq = BOQEstimator().estimate(geom, mep_data=mep_data, finish_tier=tier, contingency_pct=float(contingency))
        state["boq_tier"] = tier
        state["boq_contingency"] = contingency
        store.save_json(state["id"], "boq_estimate.json", saved_boq)
        state["artifacts"]["boq_json"] = "boq_estimate.json"
        store.mark_step_complete(state, step=7, next_step=8)
        if recalc:
            st.rerun()

    st.caption("Edit **Qty** or **Rate_INR** directly in the table below to match local contractor quotes, then click **Save Edited BOQ**.")
    df = pd.DataFrame(saved_boq["items"])
    edited_df = st.data_editor(
        df,
        use_container_width=True,
        hide_index=True,
        disabled=["Category", "Item", "Unit", "Amount_INR"],
        column_config={
            "Qty": st.column_config.NumberColumn("Qty", min_value=0.0, format="%.1f"),
            "Rate_INR": st.column_config.NumberColumn("Unit Rate (₹)", min_value=0.0, format="₹%.1f"),
            "Amount_INR": st.column_config.NumberColumn("Amount (₹)", format="₹%,.0f"),
        },
    )

    # Live recalculation from edited table
    edited_df["Amount_INR"] = (edited_df["Qty"].astype(float) * edited_df["Rate_INR"].astype(float)).round(0)
    subtotal = float(edited_df["Amount_INR"].sum())
    cont_amt = round(subtotal * (contingency / 100.0), 0)
    grand_total = subtotal + cont_amt
    area_sqft = float(saved_boq.get("footprint_sqft", 1.0))

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Built-up Footprint", f"{area_sqft:,.0f} sq.ft")
    k2.metric("Base Cost", f"₹{subtotal / 1e5:.2f} Lakhs")
    k3.metric(f"Contingency ({contingency}%)", f"₹{cont_amt / 1e5:.2f} Lakhs")
    k4.metric("Grand Total", f"₹{grand_total / 1e5:.2f} Lakhs", delta=f"₹{grand_total / area_sqft:,.0f} / sq.ft", delta_color="off")

    b1, b2, b3 = st.columns(3)
    with b1:
        if st.button("💾 Save Edited BOQ", type="primary", use_container_width=True):
            saved_boq["items"] = edited_df.to_dict(orient="records")
            saved_boq["finish_tier"] = tier
            saved_boq["contingency_pct"] = float(contingency)
            saved_boq["subtotal_inr"] = subtotal
            saved_boq["contingency_inr"] = cont_amt
            saved_boq["grand_total_inr"] = grand_total
            saved_boq["rate_per_sqft_inr"] = round(grand_total / area_sqft, 0)
            store.save_json(state["id"], "boq_estimate.json", saved_boq)
            csv_path = pdir / "boq_estimate.csv"
            edited_df.to_csv(csv_path, index=False)
            state["artifacts"]["boq_csv"] = csv_path.name
            store.mark_step_complete(state, step=7, next_step=8)
            st.success("BOQ saved to project folder!")
    with b2:
        st.download_button(
            "⬇️ Download BOQ (.csv)",
            data=edited_df.to_csv(index=False).encode("utf-8"),
            file_name=f"{state['id']}_boq.csv",
            mime="text/csv",
            use_container_width=True,
        )
    with b3:
        if st.button("Go to Step 9: Complete & Close →", use_container_width=True):
            st.session_state["nav_step"] = 9
            st.rerun()

    st.caption("Preliminary ballpark estimate only — site soil depth, compound wall, sump/overhead tank, lift, and municipal approvals are extra.")

def step_8_colourful_renders(store: ProjectStore, state: dict):
    st.header("Step 8: Colourful 3D Views (All 4 Sides + Aerial)")
    pdir = store.project_dir(state["id"])
    geom_path = pdir / "house_geometry.json"
    blend_interiors = pdir / "house_model_interiors.blend"
    blend_shell = pdir / "house_model.blend"
    source_blend = blend_interiors if blend_interiors.exists() else blend_shell

    if not geom_path.exists() or not source_blend.exists():
        st.warning("Complete Step 4 (and optionally Step 5) before rendering.")
        return

    st.caption(f"Rendering source model: `{source_blend.name}` (CPU Cycles with denoising)")

    c1, c2, c3 = st.columns(3)
    with c1:
        palette = st.selectbox(
            "Exterior Colour Palette",
            options=["Heritage Brick & Stone", "Modern Villa", "Warm Terracotta & Cream"],
            index=0,
        )
    with c2:
        add_roof = st.checkbox("Include Roof Slab & Parapet", value=True, help="Uncheck to view furnished rooms clearly from above.")
    with c3:
        quality = st.selectbox("Render Speed / Quality", ["Fast (12 samples)", "Standard (20 samples)", "Crisp (32 samples)"], index=0)
        samples = 12 if "12" in quality else (20 if "20" in quality else 32)

    renders_dir = pdir / "renders"
    if st.button("🎨 Render All 4 Sides + Aerial View", type="primary"):
        with st.spinner("Rendering 5 colourful exterior views in Blender (typically 30–60s on CPU)..."):
            cmd = [
                Settings.BLENDER_EXECUTABLE,
                "--background",
                "--python",
                str(Path("scripts") / "blender_render_4sides.py"),
                "--",
                str(source_blend),
                str(geom_path),
                str(renders_dir),
                palette,
                str(add_roof).lower(),
                str(samples),
            ]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                st.error("Blender rendering failed.")
                st.code(res.stderr or res.stdout)
                return
            state["artifacts"]["renders_dir"] = "renders"
            store.mark_step_complete(state, step=8)
            st.success("All 4 sides + aerial view rendered!")
            st.rerun()

    view_cards = [
        ("South (Front) View", renders_dir / "render_south.png"),
        ("North (Rear) View", renders_dir / "render_north.png"),
        ("East (Right) View", renders_dir / "render_east.png"),
        ("West (Left) View", renders_dir / "render_west.png"),
    ]
    existing_views = [(lbl, p) for lbl, p in view_cards if p.exists()]
    aerial_path = renders_dir / "render_aerial.png"

    if existing_views:
        st.divider()
        r1c1, r1c2 = st.columns(2)
        r2c1, r2c2 = st.columns(2)
        slots = [r1c1, r1c2, r2c1, r2c2]
        for slot, (lbl, img_path) in zip(slots, existing_views):
            with slot:
                st.image(str(img_path), caption=lbl, use_container_width=True)
                st.download_button(
                    f"⬇️ {lbl}", data=img_path.read_bytes(), file_name=img_path.name, mime="image/png", use_container_width=True
                )

    if aerial_path.exists():
        st.subheader("3D Isometric Aerial View")
        st.image(str(aerial_path), caption="Aerial Overview", use_container_width=True)
        st.download_button(
            "⬇️ Download Aerial View", data=aerial_path.read_bytes(), file_name=aerial_path.name, mime="image/png"
        )

def step_placeholder(step_num: int, title: str, milestone_note: str):
    st.header(f"Step {step_num}: {title}")
    st.info(milestone_note)


def main():
    store = get_store()
    router = get_router()
    state = render_sidebar(store, router)

    nav_step = st.session_state.get("nav_step", 1 if not state else state.get("current_step", 1))
    if not state and nav_step > 1:
        nav_step = 1

    if nav_step == 1:
        step_1_start_project(store)
    elif nav_step == 2:
        step_2_upload_floorplan(store, state)
    elif nav_step == 3:
        step_3_summary_and_options(store, router, state)
    elif nav_step == 4:
        step_4_build_blend_and_pdf(store, state)
    elif nav_step == 5:
        step_5_room_interiors(store, router, state)
    elif nav_step == 6:
        step_6_mep_layouts(store, state)
    elif nav_step == 7:
        step_7_material_cost(store, state)
    elif nav_step == 8:
        step_8_colourful_renders(store, state)
    elif nav_step == 9:
        step_9_complete_and_close(store, router, state)


if __name__ == "__main__":
    main()
