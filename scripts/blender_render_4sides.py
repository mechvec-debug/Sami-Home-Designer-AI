import json
import math
import os
import sys

# noinspection PyUnresolvedReferences
import bmesh
# noinspection PyUnresolvedReferences
import bpy
# noinspection PyUnresolvedReferences
from mathutils import Vector

EXTERIOR_PALETTES = {
    "Heritage Brick & Stone": {
        "wall": (0.58, 0.23, 0.16, 1.0),     # Exposed heritage red brick
        "trim": (0.82, 0.76, 0.65, 1.0),     # Carved limestone parapet/plinth
        "floor": (0.70, 0.63, 0.52, 1.0),
        "door": (0.30, 0.16, 0.08, 1.0),
        "window": (0.68, 0.52, 0.20, 1.0),   # Warm brass/gold frames
        "lawn": (0.22, 0.40, 0.18, 1.0),
        "sky": (0.56, 0.78, 0.96, 1.0),
    },
    "Modern Villa": {
        "wall": (0.90, 0.89, 0.86, 1.0),     # Crisp off-white stucco
        "trim": (0.28, 0.30, 0.33, 1.0),     # Charcoal fascia & plinth
        "floor": (0.68, 0.65, 0.60, 1.0),
        "door": (0.38, 0.22, 0.12, 1.0),
        "window": (0.14, 0.16, 0.19, 1.0),   # Dark aluminum frames
        "lawn": (0.24, 0.44, 0.20, 1.0),
        "sky": (0.52, 0.76, 0.98, 1.0),
    },
    "Warm Terracotta & Cream": {
        "wall": (0.88, 0.78, 0.65, 1.0),
        "trim": (0.62, 0.32, 0.20, 1.0),
        "floor": (0.66, 0.58, 0.48, 1.0),
        "door": (0.34, 0.18, 0.10, 1.0),
        "window": (0.24, 0.20, 0.18, 1.0),
        "lawn": (0.24, 0.42, 0.19, 1.0),
        "sky": (0.60, 0.80, 0.97, 1.0),
    },
}


def _set_mat_color(name, rgba, roughness=0.75, metallic=0.0):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name=name)
    mat.diffuse_color = rgba
    if mat.node_tree is None:
        mat.use_nodes = True
    if mat.node_tree is not None:
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf:
            bsdf.inputs["Base Color"].default_value = rgba
            bsdf.inputs["Roughness"].default_value = roughness
            bsdf.inputs["Metallic"].default_value = metallic
    return mat


def _box(name, cx, cy, cz, sx, sy, sz, col, mat):
    if sx <= 1e-4 or sy <= 1e-4 or sz <= 1e-4:
        return None
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    col.objects.link(obj)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= sx
        v.co.y *= sy
        v.co.z *= sz
    bm.to_mesh(mesh)
    bm.free()
    obj.data.materials.append(mat)
    obj.location = (cx, cy, cz)
    return obj


def _get_bounds(geom):
    xs, ys, hs = [], [], []
    for w in geom.get("walls", []):
        xs.extend([float(w["start"][0]), float(w["end"][0])])
        ys.extend([float(w["start"][1]), float(w["end"][1])])
        hs.append(float(w.get("height", 3.0)))
    return min(xs), max(xs), min(ys), max(ys), max(hs, default=3.0)


def _add_roof_with_courtyard_cutout(col, min_x, max_x, min_y, max_y, wall_h, floors, trim_mat):
    """Builds roof slab + parapet; leaves an open sky well if a Courtyard/Sahn exists."""
    pad = 0.25
    rx1, rx2 = min_x - pad, max_x + pad
    ry1, ry2 = min_y - pad, max_y + pad
    roof_t = 0.18
    roof_z = wall_h + roof_t / 2.0

    courtyard = next(
        (f for f in floors if any(k in str(f.get("name", "")).lower() for k in ("courtyard", "sahn"))),
        None,
    )

    if courtyard:
        cx1 = float(courtyard["x"])
        cy1 = float(courtyard["y"])
        cx2 = cx1 + float(courtyard["width"])
        cy2 = cy1 + float(courtyard["height"])
        # 4 surrounding roof bands leaving the Sahn open to sky
        _box("Roof_South", (rx1 + rx2) / 2, (ry1 + cy1) / 2, roof_z, rx2 - rx1, cy1 - ry1, roof_t, col, trim_mat)
        _box("Roof_North", (rx1 + rx2) / 2, (cy2 + ry2) / 2, roof_z, rx2 - rx1, ry2 - cy2, roof_t, col, trim_mat)
        _box("Roof_West", (rx1 + cx1) / 2, (cy1 + cy2) / 2, roof_z, cx1 - rx1, cy2 - cy1, roof_t, col, trim_mat)
        _box("Roof_East", (cx2 + rx2) / 2, (cy1 + cy2) / 2, roof_z, rx2 - cx2, cy2 - cy1, roof_t, col, trim_mat)
    else:
        _box("Roof_Slab", (rx1 + rx2) / 2, (ry1 + ry2) / 2, roof_z, rx2 - rx1, ry2 - ry1, roof_t, col, trim_mat)

    # Low architectural parapet around perimeter
    p_h, p_t = 0.75, 0.18
    p_z = wall_h + roof_t + p_h / 2.0
    _box("Parapet_S", (min_x + max_x) / 2, min_y, p_z, (max_x - min_x) + p_t, p_t, p_h, col, trim_mat)
    _box("Parapet_N", (min_x + max_x) / 2, max_y, p_z, (max_x - min_x) + p_t, p_t, p_h, col, trim_mat)
    _box("Parapet_W", min_x, (min_y + max_y) / 2, p_z, p_t, (max_y - min_y) - p_t, p_h, col, trim_mat)
    _box("Parapet_E", max_x, (min_y + max_y) / 2, p_z, p_t, (max_y - min_y) - p_t, p_h, col, trim_mat)


def _aim_camera(cam_obj, cam_pos, target_pos):
    cam_obj.location = Vector(cam_pos)
    direction = Vector(target_pos) - Vector(cam_pos)
    cam_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def main():
    if "--" not in sys.argv:
        return
    args = sys.argv[sys.argv.index("--") + 1 :]
    blend_path = os.path.abspath(args[0])
    geom_path = os.path.abspath(args[1])
    out_dir = os.path.abspath(args[2])
    palette_name = args[3] if len(args) > 3 else "Heritage Brick & Stone"
    add_roof = (args[4].lower() == "true") if len(args) > 4 else True
    samples = int(args[5]) if len(args) > 5 else 16

    os.makedirs(out_dir, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=blend_path)
    with open(geom_path, "r", encoding="utf-8") as f:
        geom = json.load(f)

    pal = EXTERIOR_PALETTES.get(palette_name, EXTERIOR_PALETTES["Heritage Brick & Stone"])

    # Apply exterior color scheme to existing materials
    _set_mat_color("Mat_Wall", pal["wall"], roughness=0.82)
    _set_mat_color("Mat_Floor", pal["floor"], roughness=0.70)
    _set_mat_color("Mat_DoorFrame", pal["door"], roughness=0.50)
    _set_mat_color("Mat_WindowFrame", pal["window"], roughness=0.35, metallic=0.65)
    trim_mat = _set_mat_color("Mat_ExtTrim", pal["trim"], roughness=0.65)
    lawn_mat = _set_mat_color("Mat_SiteLawn", pal["lawn"], roughness=0.92)
    pave_mat = _set_mat_color("Mat_SitePaving", (0.74, 0.72, 0.68, 1.0), roughness=0.80)

    env_col = bpy.data.collections.new("RenderEnv")
    bpy.context.scene.collection.children.link(env_col)

    min_x, max_x, min_y, max_y, wall_h = _get_bounds(geom)
    cx, cy = (min_x + max_x) / 2.0, (min_y + max_y) / 2.0
    bw, bd = max_x - min_x, max_y - min_y
    span = max(bw, bd, 10.0)

    # Site ground, apron paving, plinth, and corner cap pillars (closes exterior corner notches)
    _box("Site_Lawn", cx, cy, -0.35, span * 5.0, span * 5.0, 0.10, env_col, lawn_mat)
    _box("Site_Apron", cx, cy, -0.26, bw + 3.0, bd + 3.0, 0.08, env_col, pave_mat)
    _box("Building_Plinth", cx, cy, -0.11, bw + 0.36, bd + 0.36, 0.24, env_col, trim_mat)
    for px in (min_x, max_x):
        for py in (min_y, max_y):
            _box(f"CornerCap_{px:.0f}_{py:.0f}", px, py, wall_h / 2.0, 0.28, 0.28, wall_h, env_col, trim_mat)

    if add_roof:
        _add_roof_with_courtyard_cutout(
            env_col, min_x, max_x, min_y, max_y, wall_h, geom.get("floors", []), trim_mat
        )

    # Lighting: bright daylight World + Sun
    scene = bpy.context.scene
    world = scene.world or bpy.data.worlds.new("SkyWorld")
    scene.world = world
    if world.node_tree is None:
        world.use_nodes = True
    bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg:
        bg.inputs["Color"].default_value = pal["sky"]
        bg.inputs["Strength"].default_value = 1.15

    sun_data = bpy.data.lights.new(name="SunLight", type="SUN")
    sun_data.energy = 3.2
    sun_data.angle = math.radians(2.0)
    sun_obj = bpy.data.objects.new(name="SunLight", object_data=sun_data)
    env_col.objects.link(sun_obj)
    sun_obj.rotation_euler = (math.radians(48), math.radians(15), math.radians(-38))

    # CPU Cycles setup (fast, denoised, works reliably without Vulkan GPU)
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.max_bounces = 4
    try:
        scene.cycles.use_denoising = True
    except Exception:
        pass
    scene.render.resolution_x = 960
    scene.render.resolution_y = 540
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    cam_data = bpy.data.cameras.new("ViewCamera")
    cam_data.lens = 32.0
    cam_data.clip_end = 500.0
    cam_obj = bpy.data.objects.new("ViewCamera", cam_data)
    env_col.objects.link(cam_obj)
    scene.camera = cam_obj

    dist = span * 1.45
    eye_z = wall_h * 0.95
    target = (cx, cy, wall_h * 0.45)

    views = [
        ("render_south.png", (cx + bw * 0.18, min_y - dist, eye_z), target),
        ("render_north.png", (cx - bw * 0.18, max_y + dist, eye_z), target),
        ("render_east.png", (max_x + dist, cy + bd * 0.18, eye_z), target),
        ("render_west.png", (min_x - dist, cy - bd * 0.18, eye_z), target),
        ("render_aerial.png", (cx + dist * 0.72, min_y - dist * 0.72, span * 1.05), (cx, cy, wall_h * 0.25)),
    ]

    for filename, cam_pos, tgt in views:
        _aim_camera(cam_obj, cam_pos, tgt)
        out_path = os.path.join(out_dir, filename)
        scene.render.filepath = out_path
        bpy.ops.render.render(write_still=True)
        print(f"Rendered: {out_path}")


if __name__ == "__main__":
    main()
