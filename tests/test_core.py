import os
import json
import tempfile
import pytest
from unittest.mock import patch, MagicMock, mock_open
from pathlib import Path
from datetime import datetime

from app.core.config import Settings
from app.domain.models import FloorPlan, DesignSpec, floor_plan_from_dict
from app.data.repository import FloorPlanRepository, RepositoryError
from app.services.plan_upload import PlanUploadService
from app.services.ai_analyzer import AIAnalyzerService
from app.services.dimension_validator import DimensionValidatorService
from app.services.geometry_generator import GeometryGeneratorService
from app.services.export_manager import ExportManagerService


# ---------------------------------------------------------------------------
# Configuration & Settings Tests
# ---------------------------------------------------------------------------
class TestSettings:
    def test_default_settings(self):
        s = Settings()
        assert s.APP_ENV == "development"
        assert s.MAX_UPLOAD_SIZE == 10 * 1024 * 1024
        assert s.BLENDER_PATH == "blender"

    def test_custom_env_settings(self):
        with patch.dict(os.environ, {"APP_ENV": "production", "GEMINI_API_KEY": "test-key"}):
            s = Settings()
            assert s.APP_ENV == "production"
            assert s.GEMINI_API_KEY == "test-key"


# ---------------------------------------------------------------------------
# Domain Model Tests
# ---------------------------------------------------------------------------
class TestFloorPlanModel:
    def test_floorplan_to_dict(self):
        fp = FloorPlan(name="Test House", rooms=[], walls=[], doors=[], windows=[])
        d = fp.to_dict()
        assert isinstance(d, dict)
        assert d["name"] == "Test House"
        assert "rooms" in d

    def test_floorplan_from_dict(self):
        data = {
            "name": "Sample Plan",
            "rooms": [{"id": "r1", "name": "Living Room", "area": 25.0}],
            "walls": [],
            "doors": [],
            "windows": [],
            "metadata": {}
        }
        fp = floor_plan_from_dict(data)
        assert fp.name == "Sample Plan"
        assert len(fp.rooms) == 1
        assert fp.rooms[0].name == "Living Room"


# ---------------------------------------------------------------------------
# Repository Tests
# ---------------------------------------------------------------------------
class TestFloorPlanRepository:
    @pytest.fixture
    def repo(self, tmp_path):
        return FloorPlanRepository(base_dir=str(tmp_path / "floorplans"))

    def test_create_and_get(self, repo):
        fp = FloorPlan(name="New Plan", rooms=[], walls=[], doors=[], windows=[])
        fid = repo.create(fp)
        assert fid is not None
        retrieved = repo.get(fid)
        assert retrieved is not None
        assert retrieved.name == "New Plan"

    def test_update(self, repo):
        fp = FloorPlan(name="Old Name", rooms=[], walls=[], doors=[], windows=[])
        fid = repo.create(fp)
        updated_fp = FloorPlan(name="New Name", rooms=[], walls=[], doors=[], windows=[])
        assert repo.update(fid, updated_fp) is True
        retrieved = repo.get(fid)
        assert retrieved.name == "New Name"

    def test_delete(self, repo):
        fp = FloorPlan(name="Delete Me", rooms=[], walls=[], doors=[], windows=[])
        fid = repo.create(fp)
        assert repo.delete(fid) is True
        assert repo.get(fid) is None

    def test_list_all(self, repo):
        fp1 = FloorPlan(name="Plan 1", rooms=[], walls=[], doors=[], windows=[])
        fp2 = FloorPlan(name="Plan 2", rooms=[], walls=[], doors=[], windows=[])
        repo.create(fp1)
        repo.create(fp2)
        items = repo.list_all()
        assert len(items) == 2
        names = [i["name"] for i in items]
        assert "Plan 1" in names
        assert "Plan 2" in names

    def test_save_with_source_image(self, repo, tmp_path):
        fp = FloorPlan(name="Image Plan", rooms=[], walls=[], doors=[], windows=[])
        fid = repo.create(fp)
        src_img = tmp_path / "test.png"
        src_img.write_bytes(b"fake image data")
        dest = repo.save_with_source_image(fid, str(src_img))
        assert Path(dest).exists()
        assert Path(dest).suffix == ".png"


# ---------------------------------------------------------------------------
# Service Layer Tests
# ---------------------------------------------------------------------------
class TestPlanUploadService:
    def test_validate_file_type(self):
        svc = PlanUploadService()
        assert svc._is_valid_type("plan.jpg") is True
        assert svc._is_valid_type("plan.png") is True
        assert svc._is_valid_type("plan.pdf") is True
        assert svc._is_valid_type("plan.exe") is False

    def test_check_file_size(self):
        svc = PlanUploadService()
        assert svc._is_valid_size(5 * 1024 * 1024) is True
        assert svc._is_valid_size(15 * 1024 * 1024) is False


class TestAIAnalyzerService:
    @patch("app.services.ai_analyzer.genai.GenerativeModel")
    def test_analyze_plan_success(self, mock_model_cls):
        mock_model = MagicMock()
        mock_model_cls.return_value = mock_model
        mock_response = MagicMock()
        mock_response.text = json.dumps({
            "rooms": [{"id": "r1", "name": "Kitchen", "area": 12.0}],
            "walls": [], "doors": [], "windows": []
        })
        mock_model.generate_content.return_value = mock_response

        svc = AIAnalyzerService()
        result = svc.analyze_plan("dummy_path.png")
        assert result is not None
        assert len(result.rooms) == 1
        assert result.rooms[0].name == "Kitchen"

    @patch("app.services.ai_analyzer.genai.GenerativeModel")
    def test_analyze_plan_api_error(self, mock_model_cls):
        mock_model = MagicMock()
        mock_model_cls.return_value = mock_model
        mock_model.generate_content.side_effect = Exception("API Limit")
        
        svc = AIAnalyzerService()
        with pytest.raises(Exception):
            svc.analyze_plan("dummy_path.png")


class TestDimensionValidatorService:
    def test_validate_dimensions(self):
        svc = DimensionValidatorService()
        fp = FloorPlan(name="Test", rooms=[], walls=[], doors=[], windows=[])
        report = svc.validate(fp)
        assert "valid" in report or "warnings" in report or "errors" in report

    def test_check_area_consistency(self):
        svc = DimensionValidatorService()
        assert svc._check_area_consistency(10.0, 10.5) is True
        assert svc._check_area_consistency(10.0, 20.0) is False


class TestGeometryGeneratorService:
    def test_generate_blender_script(self):
        svc = GeometryGeneratorService()
        fp = FloorPlan(name="Script Test", rooms=[], walls=[], doors=[], windows=[])
        script = svc.generate_script(fp)
        assert isinstance(script, str)
        assert "import bpy" in script or "bpy" in script or "def generate" in script

    def test_export_script_to_file(self, tmp_path):
        svc = GeometryGeneratorService()
        fp = FloorPlan(name="File Test", rooms=[], walls=[], doors=[], windows=[])
        script = svc.generate_script(fp)
        out_path = tmp_path / "gen.py"
        svc.save_script(script, str(out_path))
        assert out_path.exists()
        assert "bpy" in out_path.read_text() or "def generate" in out_path.read_text()


class TestExportManagerService:
    def test_get_export_path(self):
        svc = ExportManagerService()
        path = svc.get_export_path("project1", "glb")
        assert path.endswith(".glb")
        assert "project1" in path

    def test_supported_formats(self):
        svc = ExportManagerService()
        assert "glb" in svc.supported_formats
        assert "obj" in svc.supported_formats
        assert "blend" in svc.supported_formats
        assert "pdf" in svc.supported_formats
        assert "png" in svc.supported_formats