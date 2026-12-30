# 🏠 Sami Home Designer AI

An AI-powered **9-step architectural studio** built with **Streamlit**, **Blender 5.3+ (headless)**, and a **multi-provider LLM router** (Google Gemini, Groq, Cohere, NVIDIA NIM, plus any future OpenAI-compatible API). Upload a 2D floor plan image and generate a parametric 3D `.blend`/`.glb` building model, dimensioned A3 PDF architectural drawings, furnished room interiors, schematic MEP layouts, an editable INR material & cost BOQ, 4-side colorful 3D renders, and a packaged handover ZIP archive.

---

## ✨ 9-Step Studio Workflow

| Step | Stage | Output Artifacts |
| :---: | :--- | :--- |
| **1** | **Start / Resume Project** | Isolated workspace under `output/projects/<project_slug>/project.json` |
| **2** | **Upload 2D Floor Plan** | AI vision extraction of rooms, walls, doors, and windows (`plan_data.json`) |
| **3** | **Plan Summary & Options** | Executive layout analysis + 3 selectable build tiers (`design_options.json`) |
| **4** | **3D Shell & PDF Drawings** | `house_model.blend`, optional `.glb`, and 4-sheet A3 PDF (`architectural_drawings.pdf`) |
| **5** | **Room-by-Room Interiors** | Parametric furniture & fixture placement (`house_model_interiors.blend`, `interiors.json`) |
| **6** | **Schematic MEP Layouts** | 3-sheet A3 PDF (`mep_layouts.pdf`): Fresh Water (`M-01`), Drainage (`M-02`), Electrical (`M-03`) |
| **7** | **Material & Cost Estimate** | Deterministic BOQ takeoff with live-editable INR rates (`boq_estimate.csv` / `.json`) |
| **8** | **4-Side Colourful 3D Views** | Headless CPU Cycles renders (`North`, `South`, `East`, `West`, and `Aerial` PNGs) |
| **9** | **Complete & Close Project** | Deliverable audit, `PROJECT_SUMMARY.md`, and one-click `<project>_complete.zip` archive |

---

## 📋 Prerequisites

Before running this project, install:

1. **Python 3.10+** (tested on Python 3.13)
2. **Blender 5.3+** (download from [blender.org/download](https://www.blender.org/download/)) — used headlessly via `blender --background` for 3D mesh generation, interiors, and CPU Cycles rendering
3. **Git** (optional, if cloning from GitHub instead of downloading ZIP)
4. **At least one AI API key** — **Google Gemini** is required for Step 2 (2D floor plan vision); **Groq**, **Cohere**, and **NVIDIA NIM** are optional for multi-model routing and automatic failover

---

## 🚀 Quick Start (For Anyone Cloning or Downloading)

### Step 1: Clone or Download the Repository

**Option A — Clone via Git:**
```bash
git clone [https://github.com/mechvec-debug/](https://github.com/mechvec-debug/)<YOUR_REPO_NAME>.git
cd <YOUR_REPO_NAME>
```

**Option B — Download ZIP:**
1. Click the green **Code** button on GitHub → **Download ZIP**.
2. Extract the folder and open a terminal inside it.

---

### Step 2: Create a Virtual Environment & Install Dependencies

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

> **Note:** Do **not** install `bpy` into `.venv`. All Blender scripts inside `scripts/` execute using Blender's own bundled Python runtime.

---

### Step 3: Get Your API Keys

This project never ships with hardcoded keys. Create your own free/developer keys from the providers you want to enable:

| Provider | Required? | Used For | Where to Create a Key | Env Variable |
| :--- | :---: | :--- | :--- | :--- |
| **Google Gemini** | **Required** | Step 2 (2D floor plan vision) + fallback text | [Google AI Studio — API Keys](https://aistudio.google.com/api-keys) | `GEMINI_API_KEY` |
| **Groq** | Optional | Fast Step 3 options, Step 5 & 9 summaries | [Groq Console — API Keys](https://console.groq.com/keys) | `GROQ_API_KEY` |
| **Cohere** | Optional | Executive summaries & handover briefs | [Cohere Dashboard](https://dashboard.cohere.com) *(auto-creates a trial key)* | `COHERE_API_KEY` |
| **NVIDIA NIM** | Optional | Open-weight LLM routing & vision backup | [NVIDIA Build — API Keys](https://build.nvidia.com/settings/api-keys) | `NVIDIA_API_KEY` |

> **Tip:** Newly created Google AI Studio auth keys can take up to 1 minute to activate. If an initial call returns `401`, wait 60 seconds and retry.

---

### Step 4: Configure `.env`

Copy `.env.example` to `.env`:

**Windows (PowerShell):**
```powershell
Copy-Item .env.example .env
```

**macOS / Linux:**
```bash
cp .env.example .env
```

Open `.env` and fill in your real keys and your local Blender executable path (leave unused optional provider keys **blank** — do not leave `your_...` placeholders or duplicate variable lines):

```env
# Required for Step 2 Vision Extraction
GEMINI_API_KEY=paste_your_gemini_key_here
GEMINI_MODEL=gemini-3.1-flash-lite
GEMINI_FALLBACK_MODELS=gemini-3.6-flash,gemini-3.8-flash

# Optional Multi-Model Router Providers (leave blank if unused)
GROQ_API_KEY=
COHERE_API_KEY=
NVIDIA_API_KEY=

# Local Blender 5.3+ Executable Path
# Windows example:
BLENDER_PATH="C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"
# macOS example:   BLENDER_PATH="/Applications/Blender.app/Contents/MacOS/Blender"
# Linux example:   BLENDER_PATH="/usr/bin/blender"

OUTPUT_DIR=output
```

---

### Step 5: Run the Studio Health Check (`doctor.py`)

Before launching the UI, run the built-in diagnostic script to verify Python packages, `.env` hygiene, live API authentication, and headless Blender execution:

```bash
python doctor.py --fix --live
```

Wait until you see **`Status: READY - launch with: streamlit run app.py`**.

---

### Step 6: Launch the Streamlit Studio

```bash
streamlit run app.py
```

Open the local URL shown in your terminal (default: `http://localhost:8501`):
1. **Step 1:** Enter a project name, location, and optional plot notes, then click **Create & Continue**.
2. **Step 2:** Upload a clear 2D floor plan (`PNG` / `JPG`) and click **Analyze Floor Plan**.
3. **Step 3:** Choose a provider (`auto`, `groq`, `cohere`, `nvidia`, or `gemini`) in the left sidebar, click **Generate Plan Summary & 3 Options**, pick your preferred option, and click **Develop Building**.
4. **Step 4:** Build `house_model.blend` (plus optional `.glb`) and download the 4-sheet A3 `architectural_drawings.pdf`.
5. **Steps 5–8:** Customize room furniture presets, generate schematic Fresh Water/Drainage/Electrical PDFs, edit INR BOQ rates, and render all 4 sides + aerial view.
6. **Step 9:** Audit deliverables, optionally generate an AI handover brief, build `<project>_complete.zip`, and close the project.

---

## 💻 Optional: CLI Mode (Headless Terminal Run)

To run Steps 1–4 directly from the command line without Streamlit:

```bash
python cli.py "floorplan.png" --output test_house --export-format blend
# Supported formats: blend, obj, glb
```

---

## 🤖 Adding Any Future AI Model or Provider

You can add **OpenRouter**, **DeepSeek**, **Cerebras**, **Mistral**, or a **local Ollama** server with zero code changes:
1. Open the left sidebar in Streamlit → **➕ Add Future Provider**.
2. Enter a Provider ID, OpenAI-compatible Base URL (e.g., `https://openrouter.ai/api/v1` or `http://localhost:11434/v1`), API key environment variable name (leave blank for local Ollama), and default model ID.
3. Add the corresponding API key to `.env` (if required) and click **Fetch Live Models** in the sidebar.

Provider definitions are stored in `config/providers.json`.

---

## 🗂️ Project Structure

```text
├── app.py                        # Streamlit 9-step studio UI (primary entry point)
├── cli.py                        # Standalone CLI pipeline backup
├── doctor.py                     # Environment, API & Blender health checker
├── requirements.txt              # Python dependencies
├── .env.example                  # Environment variable template (safe to commit)
├── config/
│   ├── settings.py               # App configuration loader
│   └── providers.json            # Multi-provider registry & task routing order
├── engine/
│   ├── blender_engine.py         # Headless Blender subprocess wrapper
│   └── model_router.py           # Unified Gemini + OpenAI-compatible router
├── modules/
│   ├── project_store.py          # Per-project state persistence (output/projects/)
│   ├── image_analyzer.py         # Step 2: 2D floor plan vision → JSON
│   ├── concept_planner.py        # Step 3: Plan summary & 3 build options
│   ├── geometry_generator.py     # Step 4: Wall/room clamping & interior partitions
│   ├── interior_planner.py       # Step 5: Courtyard-safe furniture layout math
│   ├── mep_generator.py          # Step 6: Schematic water, drainage & electrical routing
│   ├── boq_estimator.py          # Step 7: Deterministic quantity takeoff & INR BOQ
│   ├── export_manager.py         # .obj / .glb conversion
│   └── project_packager.py       # Step 9: Deliverable audit, Markdown report & ZIP
├── scripts/
│   ├── blender_script.py         # Blender 3D walls, floors & door/window cutouts
│   ├── blender_interiors.py      # Blender parametric furniture generator
│   ├── blender_render_4sides.py  # Blender 4-side + aerial CPU Cycles renderer
│   ├── generate_drawings.py      # 4-sheet A3 architectural PDF generator
│   └── generate_mep_sheets.py    # 3-sheet A3 MEP schematic PDF generator
└── output/                       # Local generated workspaces (gitignored)
```

---

## 🛠️ Troubleshooting

* **`API_KEY_INVALID` or provider shows missing:** Run `python doctor.py --live` to check for duplicate lines or leftover `your_...` values in `.env`, then restart Streamlit (`Ctrl + C` and `streamlit run app.py`).
* **Blender not found:** Verify the exact path to `blender.exe` / `blender` in `BLENDER_PATH` inside `.env` and confirm with `python doctor.py`.
* **GPU / Vulkan warnings on older laptops:** Step 8 renders via **Cycles CPU with denoising**, so integrated GPUs (e.g., Intel HD Graphics) work reliably without Vulkan support.
* **PyCharm shows red squiggles on `import bpy` / `import bmesh`:** Expected—those scripts run inside Blender's bundled Python, not `.venv`.

---

## ⚠️ Architectural & Engineering Disclaimer

All 2D drawings, 3D models, MEP layouts, and BOQ cost estimates produced by this studio are **preliminary concept outputs** intended for visualization, early budgeting, and design iteration. Structural calculations, soil testing, foundation/beam reinforcement, plumbing gradients, electrical load/earthing specs, and municipal setback approvals must be verified and signed off by licensed architects and engineers before site construction.
