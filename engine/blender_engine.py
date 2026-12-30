import subprocess
import os
from config.settings import Settings

class BlenderEngine:
    def __init__(self):
        self.blender_path = Settings.BLENDER_EXECUTABLE
        self.script_path = os.path.join(Settings.SCRIPTS_DIR, "blender_script.py")

    def run_blender(self, geometry_file_path, output_blend_path):
        """
        Runs Blender headlessly to generate the 3D model.
        """
        if not os.path.exists(self.script_path):
            raise FileNotFoundError(f"Blender script not found: {self.script_path}")
        
        command = [
            self.blender_path,
            "--background",
            "--python", self.script_path,
            "--",
            geometry_file_path,
            output_blend_path
        ]

        print(f"Running Blender: {' '.join(command)}")
        
        try:
            result = subprocess.run(command, check=True, capture_output=True, text=True)
            print("Blender output:", result.stdout)
            if result.stderr:
                print("Blender errors:", result.stderr)
            return True
        except subprocess.CalledProcessError as e:
            print(f"Blender execution failed: {e}")
            print(f"Stdout: {e.stdout}")
            print(f"Stderr: {e.stderr}")
            return False
        except FileNotFoundError:
            print(f"Blender executable not found at: {self.blender_path}")
            print("Please install Blender and ensure it is in your PATH or set BLENDER_PATH in .env")
            return False