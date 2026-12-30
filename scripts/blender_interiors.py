import json
import math
import os
import sys

# noinspection PyUnresolvedReferences
import bmesh
# noinspection PyUnresolvedReferences
import bpy


def _safe_name(prefix, raw):
    clean = "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in str(raw))
    return f"{prefix}_{clean}"[:60]


def _reset_collection(name):
    if name in bpy.data.collections:
        old = bpy.data.collections[name]
        for obj in list(old.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.collections.remove(old)
    col = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(col)
    return col


def _make_mat(name, rgba, roughness=0.6, metallic=0.0):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name=name)
    rgba = tuple(rgba)
    mat.diffuse_color = rgba
    if mat.node_tree is None:
        mat.use_nodes = True
    if mat.node_tree is not None:
        bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf:
            bsdf.inputs["Base Color"].default_value = rgba
            bsdf.inputs["Roughness"].default_value = roughness
            bsdf.inputs["Metallic"].default_value = metallic
            if "Alpha" in bsdf.inputs and rgba[3] < 1.0:
                bsdf.inputs["Alpha"].default_value = rgba[3]
    return mat


def _box(name, cx, cy, cz, sx, sy, sz, angle, col, mat):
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
    if mat:
        obj.data.materials.append(mat)
    obj.location = (cx, cy, cz)
    obj.rotation_euler = (0.0, 0.0, angle)
    return obj


def _local(parent, lx, ly, lz):
    a = parent["angle"]
    ca, sa = math.cos(a), math.sin(a)
    return (
        parent["x"] + lx * ca - ly * sa,
        parent["y"] + lx * sa + ly * ca,
        parent["z"] + lz,
    )


def build_item(item, idx, col, mats):
    t = item["type"]
    w, d, h, ang = item["w"], item["d"], item["h"], item["angle"]
    tag = _safe_name(f"Int_{idx}_{t}", item.get("room", ""))

    def part(suffix, lx, ly, lz, sx, sy, sz, mat):
        px, py, pz = _local(item, lx, ly, lz)
        _box(f"{tag}_{suffix}", px, py, pz, sx, sy, sz, ang, col, mat)

    if t == "bed":
        part("Base", 0, 0, 0.16, w, d, 0.32, mats["wood"])
        part("Mattress", 0, -0.02, 0.42, w * 0.94, d * 0.92, 0.22, mats["fabric"])
        part("Headboard", 0, d / 2.0 - 0.05, 0.55, w, 0.10, 1.10, mats["wood"])
        part("PillowL", -w * 0.23, d * 0.30, 0.58, w * 0.36, 0.38, 0.12, mats["accent"])
        part("PillowR", w * 0.23, d * 0.30, 0.58, w * 0.36, 0.38, 0.12, mats["accent"])

    elif t == "sofa":
        part("Seat", 0, 0, 0.22, w, d, 0.44, mats["fabric"])
        part("Back", 0, d / 2.0 - 0.12, 0.58, w, 0.22, 0.55, mats["fabric"])
        part("ArmL", -w / 2.0 + 0.09, 0, 0.42, 0.18, d, 0.40, mats["fabric"])
        part("ArmR", w / 2.0 - 0.09, 0, 0.42, 0.18, d, 0.40, mats["fabric"])
        part("Cushion", 0, -0.05, 0.49, w * 0.75, d * 0.55, 0.08, mats["accent"])

    elif t == "armchair":
        part("Seat", 0, 0, 0.22, w, d, 0.42, mats["accent"])
        part("Back", 0, d / 2.0 - 0.10, 0.55, w, 0.20, 0.50, mats["accent"])
        part("ArmL", -w / 2.0 + 0.07, 0, 0.40, 0.14, d, 0.36, mats["wood"])
        part("ArmR", w / 2.0 - 0.07, 0, 0.40, 0.14, d, 0.36, mats["wood"])

    elif t in ("coffee_table", "dining_table", "desk", "console"):
        part("Top", 0, 0, h - 0.03, w, d, 0.06, mats["wood"])
        leg_h = h - 0.06
        for sx in (-1, 1):
            for sy in (-1, 1):
                part(f"Leg_{sx}_{sy}", sx * (w / 2.0 - 0.06), sy * (d / 2.0 - 0.06), leg_h / 2.0, 0.06, 0.06, leg_h, mats["metal"])

    elif t in ("counter", "island", "vanity"):
        part("Cabinet", 0, 0, (h - 0.06) / 2.0, w, d * 0.96, h - 0.06, mats["wood"])
        part("Top", 0, 0, h - 0.03, w, d, 0.06, mats["stone"])
        if t in ("counter", "vanity"):
            part("Basin", 0, 0, h + 0.02, min(0.55, w * 0.45), min(0.40, d * 0.65), 0.05, mats["ceramic"])

    elif t == "fridge":
        part("Body", 0, 0, h / 2.0, w, d, h, mats["metal"])

    elif t in ("wardrobe", "side_table", "tv_unit", "bench"):
        part("Body", 0, 0, h / 2.0, w, d, h, mats["wood"])
        if t == "tv_unit":
            part("Screen", 0, 0.05, h + 0.45, w * 0.68, 0.06, 0.72, mats["metal"])

    elif t == "wc":
        part("Tank", 0, d / 2.0 - 0.10, 0.45, w, 0.20, 0.72, mats["ceramic"])
        part("Bowl", 0, -0.06, 0.21, w * 0.92, d * 0.72, 0.42, mats["ceramic"])

    elif t == "shower":
        part("Tray", 0, 0, 0.05, w, d, 0.10, mats["ceramic"])
        part("Glass1", w / 2.0 - 0.02, 0, h / 2.0, 0.03, d, h, mats["water"])
        part("Glass2", 0, d / 2.0 - 0.02, h / 2.0, w, 0.03, h, mats["water"])

    elif t == "fountain":
        part("Rim", 0, 0, h / 2.0, w, d, h, mats["stone"])
        part("Water", 0, 0, h - 0.06, w * 0.82, d * 0.82, 0.08, mats["water"])
        part("Spout", 0, 0, h + 0.18, w * 0.22, d * 0.22, 0.36, mats["accent"])

    elif t == "planter":
        part("Pot", 0, 0, h * 0.32, w, d, h * 0.64, mats["stone"])
        part("Plant", 0, 0, h * 0.85, w * 0.85, d * 0.85, h * 0.55, mats["foliage"])

    elif t == "stairs":
        steps = 12
        step_d = d / steps
        step_h = h / steps
        for s in range(steps):
            ly = -d / 2.0 + (s + 0.5) * step_d
            cur_h = (s + 1) * step_h
            part(f"Step{s}", 0, ly, cur_h / 2.0, w, step_d * 0.98, cur_h, mats["stone"])

    elif t == "elevator":
        part("Shaft", 0, 0, h / 2.0, w, d, h, mats["metal"])
        part("Door", 0, -d / 2.0 - 0.02, 1.1, w * 0.65, 0.04, 2.2, mats["accent"])

    elif t == "rug":
        part("Mat", 0, 0, h / 2.0, w, d, h, mats["rug"])

    else:
        part("Box", 0, 0, h / 2.0, w, d, h, mats["wood"])


def main():
    if "--" not in sys.argv:
        print("Usage: blender --background --python blender_interiors.py -- in.blend interiors.json out.blend")
        return
    args = sys.argv[sys.argv.index("--") + 1 :]
    if len(args) < 3:
        print("Expected 3 arguments: in.blend interiors.json out.blend")
        return

    in_blend = os.path.abspath(args[0])
    interiors_json = os.path.abspath(args[1])
    out_blend = os.path.abspath(args[2])

    bpy.ops.wm.open_mainfile(filepath=in_blend)
    with open(interiors_json, "r", encoding="utf-8") as f:
        data = json.load(f)

    pal = data.get("palette", {})
    mats = {
        "wood": _make_mat("Int_Wood", pal.get("wood", [0.46, 0.28, 0.15, 1.0]), roughness=0.55),
        "fabric": _make_mat("Int_Fabric", pal.get("fabric", [0.76, 0.72, 0.65, 1.0]), roughness=0.88),
        "accent": _make_mat("Int_Accent", pal.get("accent", [0.22, 0.42, 0.48, 1.0]), roughness=0.50),
        "stone": _make_mat("Int_Stone", pal.get("stone", [0.85, 0.83, 0.79, 1.0]), roughness=0.45),
        "metal": _make_mat("Int_Metal", pal.get("metal", [0.20, 0.22, 0.24, 1.0]), roughness=0.35, metallic=0.7),
        "rug": _make_mat("Int_Rug", pal.get("rug", [0.68, 0.56, 0.44, 1.0]), roughness=0.95),
        "ceramic": _make_mat("Int_Ceramic", pal.get("ceramic", [0.95, 0.95, 0.94, 1.0]), roughness=0.22),
        "water": _make_mat("Int_Water", pal.get("water", [0.20, 0.62, 0.78, 0.70]), roughness=0.10),
        "foliage": _make_mat("Int_Foliage", pal.get("foliage", [0.20, 0.46, 0.22, 1.0]), roughness=0.80),
    }

    col = _reset_collection("Interiors")
    items = data.get("items", [])
    for idx, item in enumerate(items):
        build_item(item, idx, col, mats)

    bpy.ops.wm.save_as_mainfile(filepath=out_blend)
    print(f"Built {len(items)} interior item(s) and saved to {out_blend}")


if __name__ == "__main__":
    main()
