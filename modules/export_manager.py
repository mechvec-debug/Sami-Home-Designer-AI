import subprocess
from config.settings import Settings

class ExportManager:
    def __init__(self):
        self.blender_path = Settings.BLENDER_EXECUTABLE

    def export_to_obj(self, blend_file, output_path):
        """
        Exports the .blend file to .obj format.
        """
        command = [
            self.blender_path,
            "--background",
            blend_file,
            "--python-expr",
            f"import bpy; bpy.ops.export_scene.obj(filepath='{output_path}')"
        ]
        
        try:
            subprocess.run(command, check=True, capture_output=True, text=True)
            print(f"Exported to OBJ: {output_path}")
            return True
        except Exception as e:
            print(f"Export failed: {e}")
            return False

    def export_to_glb(self, blend_file, output_path):
        """
        Exports the .blend file to .glb format.
        """
        command = [
            self.blender_path,
            "--background",
            blend_file,
            "--python-expr",
            f"import bpy; bpy.ops.export_scene.gltf(filepath='{output_path}', export_format='GLB')"
        ]
        
        try:
            subprocess.run(command, check=True, capture_output=True, text=True)
            print(f"Exported to GLB: {output_path}")
            return True
        except Exception as e:
            print(f"Export failed: {e}")
            return False