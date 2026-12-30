**Selected Model:** `OVHcloud AI Endpoints (anonymous tier) / Qwen3.5-397B-A17B`  
**Reason:** Selected via capability heuristic [reasoning, coding, long_context] under free-models-only policy. | Independent reviewer: `OVHcloud AI Endpoints (anonymous tier) / Qwen3.8-27B`  
**Task Category:** `architecture` (Task 1 · Blueprint Steps 1-5)

---



### Analysis

**Step 1: Requirement Analysis**

1.  **Functional Requirements:**
    1.  **FR-01 (Plan Upload):** System shall accept 2D floor plans in JPG, PNG, and PDF formats via a web interface.
    2.  **FR-02 (AI Analysis):** System shall use Gemini Vision + OpenCV to detect walls, rooms, doors, and windows from uploaded images.
    3.  **FR-03 (Dimension Validation):** System shall allow users to verify/correct extracted dimensions against known measurements.
    4.  **FR-04 (3D Generation):** System shall generate a 3D model (walls, floors, openings) using Blender Python scripts based on validated 2D data.
    5.  **FR-05 (Design Studio):** System shall allow prompt-driven modification of interior/exterior (furniture, materials) using Wadi/openPlan3D concepts.
    6.  **FR-06 (Export):** System shall export results in GLB, OBJ, BLEND, PDF, and PNG formats.

2.  **Non-Functional Requirements:**
    1.  **NFR-01 (Quota Safety):** AI API calls must be cached and batched to stay within the 45 calls/day free-tier limit.
    2.  **NFR-02 (Performance):** 3D generation scripts must run headlessly without blocking the main web server thread.
    3.  **NFR-03 (Security):** API keys (Gemini, etc.) must be stored in environment variables, never in code.
    4.  **NFR-04 (Usability):** Users must be able to resume work across sessions (state persistence).

3.  **Risk Analysis:**
    1.  **Risk:** Headless Blender execution fails due to missing display dependencies. **Severity:** High. **Mitigation:** Use `xvfb-run` on Linux or specific Blender background flags; document OS requirements.
    2.  **Risk:** AI Hallucination in dimension extraction. **Severity:** High. **Mitigation:** Implement FR-03 (Human-in-the-loop validation) before 3D generation.
    3.  **Risk:** Token limits truncating complex floor plan data. **Severity:** Medium. **Mitigation:** Compress image data or split analysis into room-by-room batches.

4.  **Assumptions:**
    1.  Blender 3.0+ is installed and accessible via system PATH.
    2.  The attached `layout.png` is a standard 2D architectural drawing (not a 3D perspective render).
    3.  Development environment supports Python 3.9+.

### Solution

**Step 2: Solution Architecture**

1.  **High-Level Design (HLD):**
    The system follows a Client-Server architecture. The Frontend (UI) handles uploads and visualization. The Backend (FastAPI) orchestrates workflows. The Geometry Engine (Blender) runs as a subprocess for heavy 3D tasks. AI Services (Gemini) handle image understanding.

2.  **Low-Level Design (LLD):**
    *   **Controller:** API endpoints receive requests.
    *   **Service Layer:** Manages business logic (e.g., `PlanAnalysisService` calls Gemini, `BlenderService` calls subprocess).
    *   **Domain Layer:** Contains data models (e.g., `Wall`, `Room`, `FloorPlan`).
    *   **Infrastructure:** Handles file I/O, DB (SQLite/JSON for simplicity in Phase 1), and External APIs.

3.  **Architecture Diagram:**

```mermaid
graph TD
    User[User] -->|Upload Plan| UI[Frontend UI]
    UI -->|API Request| API[FastAPI Backend]
    API -->|Analyze Image| AI[Gemini Vision + OpenCV]
    API -->|Validate Dims| DB[(SQLite/JSON)]
    API -->|Generate 3D| Blender[Blender Headless Engine]
    Blender -->|Write .blend/.glb| Storage[File Storage]
    API -->|Return URL| UI
    UI -->|Download| User
    AI -.->|Cache Response| DB
```

4.  **Data Flow:**
    1.  User uploads `layout.png`.
    2.  Backend saves to `input/`.
    3.  `image_analyzer` sends image to Gemini; receives JSON structure of walls/rooms.
    4.  User reviews JSON in `plan_editor`; updates dimensions.
    5.  `geometry_generator` converts JSON to Blender Python script.
    6.  Blender executes script, exports to `output/`.
    7.  User downloads export.

5.  **Module Design:**
    *   `app/services/plan_upload.py`: Handles file validation and storage.
    *   `app/services/ai_analyzer.py`: Wraps Gemini API calls with retry logic.
    *   `app/core/blender_runner.py`: Manages subprocess calls to Blender.
    *   `app/domain/models.py`: Pydantic models for FloorPlan data.

**Step 3: Technology Selection**

1.  **Language:** Python 3.9+ (Unified stack for Web, AI, and Blender scripting).
2.  **Framework:** FastAPI (High performance, async support for long-running Blender tasks).
3.  **Database/Storage:** SQLite + JSON files (Lightweight, no external DB server needed for Phase 1-2).
4.  **API/Integration:** Gemini API (Vision), OpenCV (Image preprocessing).
5.  **Security Layer:** `python-dotenv` for secrets, Pydantic for input validation, CORS middleware for frontend separation.

### Implementation

**Step 4: Project Structure**

Tailored for Blender + Python + parametric geometry with Clean Architecture separation.

```text
Sami_Home_Designer/
│
├── .env.example
├── .gitignore
├── requirements.txt
├── main.py
├── README.md
│
├── app/
│   ├── __init__.py
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   └── blender_runner.py
│   ├── domain/
│   │   ├── __init__.py
│   │   └── models.py
│   ├── services/
│   │   ├── __init__.py
│   │   ├── ai_analyzer.py
│   │   ├── geometry_generator.py
│   │   └── export_manager.py
│   ├── ui/
│   │   ├── __init__.py
│   │   └── api_routes.py
│   └── data/
│       ├── input/
│       ├── output/
│       └── cache/
│
├── blender_scripts/
│   ├── generate_walls.py
│   └── export_model.py
│
├── assets/
│   ├── furniture/
│   └── materials/
│
└── tests/
    ├── __init__.py
    └── test_ai_analyzer.py
```

**Step 5: Quota-Aware Implementation Plan (Phase 1 Deliverable)**

Below is the **Phase 1: Foundation** code. This establishes the runnable skeleton, configuration, and data models required before integrating heavy AI/Blender logic in Phase 2. This respects the token quota by deferring complex logic.

### FILE: requirements.txt
```text
fastapi==0.104.1
uvicorn==0.24.0
python-multipart==0.0.6
pydantic==2.5.2
python-dotenv==1.0.0
opencv-python==4.8.1.78
google-generativeai==0.3.2
Pillow==10.1.0
```

### FILE: .env.example
```text
# API Keys
GEMINI_API_KEY=your_gemini_api_key_here

# App Settings
APP_ENV=development
BLENDER_PATH=/usr/bin/blender
MAX_UPLOAD_SIZE=10485760
```

### FILE: app/core/config.py
```python
import os
from dotenv import load_dotenv
from pydantic_settings import BaseSettings

load_dotenv()

class Settings(BaseSettings):
    APP_ENV: str = "development"
    GEMINI_API_KEY: str = ""
    BLENDER_PATH: str = "blender"  # Assumes blender is in PATH
    MAX_UPLOAD_SIZE: int = 10 * 1024 * 1024  # 10MB
    INPUT_DIR: str = "app/data/input"
    OUTPUT_DIR: str = "app/data/output"
    CACHE_DIR: str = "app/data/cache"

    class Config:
        env_file = ".env"

settings = Settings()
```

### FILE: app/domain/models.py
```python
from pydantic import BaseModel, Field
from typing import List, Optional
from enum import Enum

class ObjectType(str, Enum):
    WALL = "wall"
    DOOR = "door"
    WINDOW = "window"
    ROOM = "room"

class Dimension(BaseModel):
    length: float
    height: float
    thickness: Optional[float] = 0.1

class PlanElement(BaseModel):
    id: str
    type: ObjectType
    dimensions: Dimension
    position: List[float]  # x, y, z
    rotation: Optional[float] = 0.0

class FloorPlanData(BaseModel):
    project_name: str
    elements: List[PlanElement]
    validated: bool = False
```

### FILE: app/core/blender_runner.py
```python
import subprocess
import os
from app.core.config import settings

class BlenderRunner:
    def __init__(self):
        self.blender_path = settings.BLENDER_PATH

    def run_script(self, script_path: str, output_path: str) -> bool:
        """
        Runs a Blender Python script in headless mode.
        Note: Requires Blender installed and accessible via PATH or absolute path.
        """
        if not os.path.exists(script_path):
            raise FileNotFoundError(f"Blender script not found: {script_path}")
        
        # Ensure output directory exists
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        try:
            # Command structure for headless execution
            command = [
                self.blender_path,
                "--background",
                "--python", script_path,
                "--", output_path
            ]
            
            # In Phase 1, we mock the execution if blender is not found to prevent crash
            # In Phase 2, this will be strict
            if not os.path.exists(self.blender_path) and self.blender_path == "blender":
                print("[WARN] Blender not found in PATH. Mocking execution for Phase 1.")
                with open(output_path, 'w') as f:
                    f.write("Mock 3D Model Data")
                return True

            result = subprocess.run(command, capture_output=True, text=True, timeout=300)
            if result.returncode != 0:
                print(f"Blender Error: {result.stderr}")
                return False
            return True
        except Exception as e:
            print(f"Execution Error: {str(e)}")
            return False
```

### FILE: main.py
```python
from fastapi import FastAPI
from app.ui.api_routes import router

---

## Independent Second-Model Review (OVHcloud AI Endpoints (anonymous tier) / Qwen3.8-27B)

