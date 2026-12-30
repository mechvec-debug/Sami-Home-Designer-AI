import os
import sys
import json
import argparse
from config.settings import Settings
from modules.image_analyzer import ImageAnalyzer
from modules.geometry_generator import GeometryGenerator
from engine.blender_engine import BlenderEngine
from modules.export_manager import ExportManager
from scripts.generate_drawings import generate_drawings

def main():
    parser = argparse.ArgumentParser(description="Sami Home Designer - AI House Generator")
    parser.add_argument("input_image", help="Path to the floor plan image (PNG/JPG)")
    parser.add_argument("--output", default="house_model", help="Base name for output files")
    parser.add_argument("--export-format", default="blend", choices=["blend", "obj", "glb"], help="Export format")
    
    args = parser.parse_args()

    # Validate input
    if not os.path.exists(args.input_image):
        print(f"Error: Input image not found: {args.input_image}")
        sys.exit(1)

    print("Starting Sami Home Designer...")
    print(f"Input: {args.input_image}")

    # 1. Analyze Image
    print("Step 1: Analyzing floor plan...")
    analyzer = ImageAnalyzer()
    plan_data = analyzer.extract_plan_data(args.input_image)
    
    if not plan_data:
        print("Failed to extract plan data. Please check your image and API key.")
        sys.exit(1)
    
    print("Plan data extracted successfully.")
    print(json.dumps(plan_data, indent=2))

    # 2. Generate Geometry
    print("Step 2: Generating 3D geometry...")
    generator = GeometryGenerator()
    geometry = generator.generate_3d_definition(plan_data)
    
    if not geometry:
        print("Failed to generate geometry.")
        sys.exit(1)
    
    geometry_file = generator.save_geometry(geometry)
    print(f"Geometry saved to: {geometry_file}")

    # 3. Generate 3D Model with Blender
    print("Step 3: Generating 3D model with Blender...")
    blender_engine = BlenderEngine()
    output_blend = os.path.join(Settings.OUTPUT_DIR, f"{args.output}.blend")
    
    success = blender_engine.run_blender(geometry_file, output_blend)
    
    if not success:
        print("Blender generation failed.")
        sys.exit(1)
    
    print(f"3D Model saved to: {output_blend}")

    # 4. Export
    print("Step 4: Exporting...")
    exporter = ExportManager()
    
    if args.export_format == "obj":
        output_path = os.path.join(Settings.OUTPUT_DIR, f"{args.output}.obj")
        exporter.export_to_obj(output_blend, output_path)
    elif args.export_format == "glb":
        output_path = os.path.join(Settings.OUTPUT_DIR, f"{args.output}.glb")
        exporter.export_to_glb(output_blend, output_path)
    else:
        print(f"Model saved as .blend: {output_blend}")
    print("Step 5: Generating architectural drawings (PDF)...")
    drawings_pdf = os.path.join(Settings.OUTPUT_DIR, f"{args.output}_drawings.pdf")
    generate_drawings(geometry_file, drawings_pdf)

    print("Process completed successfully!")

if __name__ == "__main__":
    main()