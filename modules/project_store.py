import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from config.settings import Settings


class ProjectStore:
    def __init__(self, base_dir: Optional[Path] = None) -> None:
        self.base_dir = Path(base_dir or Path(Settings.OUTPUT_DIR) / "projects")
        self.base_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _slugify(name: str) -> str:
        slug = re.sub(r"[^a-zA-Z0-9]+", "_", name.strip()).strip("_").lower()
        return slug or "untitled_house"

    def list_projects(self) -> List[Dict[str, Any]]:
        projects = []
        for meta_file in sorted(self.base_dir.glob("*/project.json"), reverse=True):
            try:
                projects.append(json.loads(meta_file.read_text(encoding="utf-8")))
            except Exception:
                continue
        projects.sort(key=lambda p: p.get("updated_at", ""), reverse=True)
        return projects

    def create_project(
        self,
        name: str,
        location: str = "Bengaluru, Karnataka",
        plot_note: str = "",
    ) -> Dict[str, Any]:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        slug = f"{self._slugify(name)}_{ts}"
        project_dir = self.base_dir / slug
        project_dir.mkdir(parents=True, exist_ok=True)
        (project_dir / "renders").mkdir(exist_ok=True)

        now = datetime.now().isoformat(timespec="seconds")
        state: Dict[str, Any] = {
            "id": slug,
            "name": name.strip() or "Untitled House",
            "location": location.strip(),
            "plot_note": plot_note.strip(),
            "status": "active",
            "current_step": 2,
            "completed_steps": [1],
            "selected_option_id": None,
            "artifacts": {},
            "created_at": now,
            "updated_at": now,
        }
        self.save_state(state)
        return state

    def project_dir(self, project_id: str) -> Path:
        return self.base_dir / project_id

    def load_state(self, project_id: str) -> Dict[str, Any]:
        meta_file = self.project_dir(project_id) / "project.json"
        if not meta_file.exists():
            raise FileNotFoundError(f"Project not found: {project_id}")
        return json.loads(meta_file.read_text(encoding="utf-8"))

    def save_state(self, state: Dict[str, Any]) -> Dict[str, Any]:
        state["updated_at"] = datetime.now().isoformat(timespec="seconds")
        meta_file = self.project_dir(state["id"]) / "project.json"
        meta_file.parent.mkdir(parents=True, exist_ok=True)
        meta_file.write_text(json.dumps(state, indent=2), encoding="utf-8")
        return state

    def mark_step_complete(self, state: Dict[str, Any], step: int, next_step: Optional[int] = None) -> Dict[str, Any]:
        done = set(state.get("completed_steps", []))
        done.add(step)
        state["completed_steps"] = sorted(done)
        if next_step is not None:
            state["current_step"] = next_step
        return self.save_state(state)

    def save_json(self, project_id: str, filename: str, data: Any) -> Path:
        path = self.project_dir(project_id) / filename
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return path

    def load_json(self, project_id: str, filename: str) -> Optional[Any]:
        path = self.project_dir(project_id) / filename
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
