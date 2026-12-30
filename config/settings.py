import os
from dotenv import load_dotenv

# Load environment variables from .env file if it exists
load_dotenv()

def _parse_extensions(value):
    return [
        ext.strip().lower().lstrip(".")
        for ext in str(value).split(",")
        if ext.strip()
    ]


def _parse_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class Settings:
    # API Configuration
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "YOUR_GEMINI_API_KEY_HERE")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-1.5-pro")

    # Paths
    INPUT_DIR = os.getenv("INPUT_DIR", "input")
    OUTPUT_DIR = os.getenv("OUTPUT_DIR", "output")
    ASSETS_DIR = os.getenv("ASSETS_DIR", "assets")
    SCRIPTS_DIR = os.getenv("SCRIPTS_DIR", "scripts")

    # File upload configuration (used by modules/plan_upload.py)
    ALLOWED_EXTENSIONS = _parse_extensions(
        os.getenv("ALLOWED_EXTENSIONS", "png,jpg,jpeg,pdf")
    )
    MAX_UPLOAD_SIZE = _parse_int(
        os.getenv("MAX_UPLOAD_SIZE"), 10 * 1024 * 1024
    )
    IMAGE_MAX_SIZE = (4096, 4096)

    # Blender Configuration
    BLENDER_EXECUTABLE = os.getenv("BLENDER_PATH", "blender").strip().strip('"').strip("'")


    # Ensure directories exist
    @staticmethod
    def init_dirs():
        for d in [Settings.INPUT_DIR, Settings.OUTPUT_DIR, Settings.ASSETS_DIR, Settings.SCRIPTS_DIR]:
            os.makedirs(d, exist_ok=True)


# Initialize directories on import
Settings.init_dirs()
