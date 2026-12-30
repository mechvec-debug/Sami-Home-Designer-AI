import json
import math
import sys

# noinspection PyUnresolvedReferences
import bmesh
# noinspection PyUnresolvedReferences
import bpy


def _safe_name(prefix, raw_name):
    cleaned = "".join(
        ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in str(raw_name)
    )
    return f"{prefix}_{cleaned}"[:60]


def _get_or_create_collection(name):
    if name in bpy.data.collections:
        return bpy.data.collections[name]
    col = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(col)
    return col


def _get_or_create_material(name, rgba, roughness=0.7, metallic=0.0):
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name=name)
    # Used by Blender's Solid viewport shading
    mat.diffuse_color = rgba
    if mat.node_tree is None:
        mat.use_nodes = True
    if mat.node_tree is not None:
        bsdf = next(
            (n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"),
            None,
        )
        if bsdf is not None:
            bsdf.inputs["Base Color"].default_value = rgba
            bsdf.inputs["Roughness"].default_value = roughness
            bsdf.inputs["Metallic"].default_value = metallic
            if "Alpha" in bsdf.inputs and rgba[3] < 1.0:
                bsdf.inputs["Alpha"].default_value = rgba[3]
    return mat


def _assign_material(obj, material):
    if material is None:
        return
    if obj.data.materials:
        obj.data.materials[0] = material
    else:
        obj.data.materials.append(material)


def create_box(name, cx, cy, cz, sx, sy, sz, angle=0.0, collection=None, material=None):
    """Creates a box mesh with exact vertex dimensions (scale stays 1, 1, 1)."""
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    target_col = collection or bpy.context.scene.collection
    target_col.objects.link(obj)

    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= sx
        v.co.y *= sy
        v.co.z *= sz
    bm.to_mesh(mesh)
    bm.free()

    _assign_material(obj, material)
    obj.location = (cx, cy, cz)
    obj.rotation_euler = (0.0, 0.0, angle)
    return obj


def place_local_box(
    name,
    wall,
    t_center,
    n_offset,
    z_center,
    seg_len,
    depth,
    seg_h,
    collection,
    material=None,
):
    """Places a box aligned in a wall's local (tangent, normal, Z) coordinate frame."""
    if seg_len <= 1e-4 or depth <= 1e-4 or seg_h <= 1e-4:
        return None
    cx = wall["x1"] + t_center * wall["ux"] - n_offset * wall["uy"]
    cy = wall["y1"] + t_center * wall["uy"] + n_offset * wall["ux"]
    return create_box(
        name,
        cx,
        cy,
        z_center,
        seg_len,
        depth,
        seg_h,
        wall["angle"],
        collection=collection,
        material=material,
    )


def prepare_walls(raw_walls):
    walls = []
    for idx, w in enumerate(raw_walls):
        start = w["start"]
        end = w["end"]
        x1, y1 = float(start[0]), float(start[1])
        z1 = float(start[2]) if len(start) > 2 else 0.0
        x2, y2 = float(end[0]), float(end[1])
        height = float(w.get("height", 3.0))
        thickness = float(w.get("thickness", 0.2))

        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length <= 1e-4 or height <= 0 or thickness <= 0:
            continue

        walls.append(
            {
                "idx": idx,
                "x1": x1,
                "y1": y1,
                "z1": z1,
                "x2": x2,
                "y2": y2,
                "length": length,
                "ux": dx / length,
                "uy": dy / length,
                "angle": math.atan2(dy, dx),
                "height": height,
                "thickness": thickness,
                "kind": w.get("kind", "wall"),
                "openings": [],
            }
        )
    return walls


def assign_opening_to_wall(
    opening, walls, op_kind, idx, snap_tol=1.0, window_sill=1.0, min_gap=0.05
):
    ox = float(opening.get("x", 0.0))
    oy = float(opening.get("y", 0.0))
    op_w = float(opening.get("width", 0.9 if op_kind == "door" else 1.2))
    op_h = float(opening.get("height", 2.1 if op_kind == "door" else 1.5))

    if op_w <= 0.1 or op_h <= 0.2:
        print(f"[WARN] Skipping {op_kind} #{idx}: invalid size ({op_w:.2f} x {op_h:.2f}).")
        return False

    candidates = []
    for wall in walls:
        t_raw = (ox - wall["x1"]) * wall["ux"] + (oy - wall["y1"]) * wall["uy"]
        t_clamped = max(0.0, min(wall["length"], t_raw))
        px = wall["x1"] + t_clamped * wall["ux"]
        py = wall["y1"] + t_clamped * wall["uy"]
        dist = math.hypot(ox - px, oy - py)
        if dist > snap_tol:
            continue

        fits_penalty = 0 if wall["length"] >= op_w + 0.04 else 1
        kind_penalty = 0 if (op_kind != "window" or wall["kind"] == "exterior") else 1
        end_clearance = min(t_clamped, wall["length"] - t_clamped)
        dist_bucket = round(dist / (0.1 if op_kind == "window" else 0.02))
        score = (fits_penalty, kind_penalty, dist_bucket, -end_clearance)
        candidates.append((score, dist, t_clamped, wall))

    if not candidates:
        print(
            f"[WARN] {op_kind.capitalize()} #{idx} at ({ox:.2f}, {oy:.2f}) is farther than "
            f"{snap_tol:.1f} m from any wall; skipped."
        )
        return False

    candidates.sort(key=lambda item: item[0])
    _, dist, t_clamped, wall = candidates[0]

    if wall["length"] < op_w + 0.04:
        print(
            f"[WARN] {op_kind.capitalize()} #{idx} ({op_w:.2f} m) is too wide for "
            f"wall #{wall['idx']} ({wall['length']:.2f} m); skipped."
        )
        return False

    # Keep a small solid corner margin when clamping opening position along the wall
    margin = min(0.15, (wall["length"] - op_w) / 2.0)
    t_center = max(
        op_w / 2.0 + margin,
        min(wall["length"] - op_w / 2.0 - margin, t_clamped),
    )
    t0 = t_center - op_w / 2.0
    t1 = t_center + op_w / 2.0

    for existing in wall["openings"]:
        if t0 < existing["t1"] + min_gap and t1 > existing["t0"] - min_gap:
            print(
                f"[WARN] {op_kind.capitalize()} #{idx} overlaps {existing['kind']} "
                f"#{existing['idx']} on wall #{wall['idx']}; skipped."
            )
            return False

    z1 = wall["z1"]
    wall_top = z1 + wall["height"]
    if op_kind == "door":
        zb = z1
        zt = min(wall_top - 0.05, z1 + op_h)
    else:
        zb = max(z1 + 0.1, min(wall_top - 0.3, z1 + window_sill))
        zt = min(wall_top - 0.05, zb + op_h)

    if zt - zb < 0.2:
        print(f"[WARN] {op_kind.capitalize()} #{idx} does not fit vertically on wall #{wall['idx']}; skipped.")
        return False

    wall["openings"].append(
        {
            "t0": t0,
            "t1": t1,
            "zb": zb,
            "zt": zt,
            "kind": op_kind,
            "idx": idx,
        }
    )
    return True


def build_opening_assembly(wall, op, doors_col, windows_col, mats):
    t0, t1, zb, zt = op["t0"], op["t1"], op["zb"], op["zt"]
    op_w = t1 - t0
    op_h = zt - zb
    t_mid = (t0 + t1) / 2.0
    z_mid = (zb + zt) / 2.0
    frame_t = min(0.05, op_w * 0.2, op_h * 0.2)
    frame_depth = wall["thickness"] + 0.02

    if op["kind"] == "door":
        col = doors_col
        frame_mat = mats["door_frame"]
        tag = _safe_name("Door", f"{op['idx']}_w{wall['idx']}")
        # Hollow frame (clear open doorway)
        place_local_box(
            f"{tag}_JambL", wall, t0 + frame_t / 2.0, 0.0, z_mid,
            frame_t, frame_depth, op_h, col, frame_mat,
        )
        place_local_box(
            f"{tag}_JambR", wall, t1 - frame_t / 2.0, 0.0, z_mid,
            frame_t, frame_depth, op_h, col, frame_mat,
        )
        place_local_box(
            f"{tag}_Header", wall, t_mid, 0.0, zt - frame_t / 2.0,
            op_w - 2.0 * frame_t, frame_depth, frame_t, col, frame_mat,
        )
    else:
        col = windows_col
        frame_mat = mats["window_frame"]
        tag = _safe_name("Window", f"{op['idx']}_w{wall['idx']}")
        # Four-sided frame + recessed glass pane
        place_local_box(
            f"{tag}_JambL", wall, t0 + frame_t / 2.0, 0.0, z_mid,
            frame_t, frame_depth, op_h, col, frame_mat,
        )
        place_local_box(
            f"{tag}_JambR", wall, t1 - frame_t / 2.0, 0.0, z_mid,
            frame_t, frame_depth, op_h, col, frame_mat,
        )
        place_local_box(
            f"{tag}_Header", wall, t_mid, 0.0, zt - frame_t / 2.0,
            op_w - 2.0 * frame_t, frame_depth, frame_t, col, frame_mat,
        )
        place_local_box(
            f"{tag}_Sill", wall, t_mid, 0.0, zb + frame_t / 2.0,
            op_w - 2.0 * frame_t, frame_depth, frame_t, col, frame_mat,
        )
        place_local_box(
            f"{tag}_Glass", wall, t_mid, 0.0, z_mid,
            op_w - 2.0 * frame_t, 0.02, op_h - 2.0 * frame_t, col, mats["glass"],
        )


def build_wall_and_openings(wall, walls_col, doors_col, windows_col, mats):
    openings = sorted(wall["openings"], key=lambda o: o["t0"])
    z1 = wall["z1"]
    wall_top = z1 + wall["height"]
    base_name = _safe_name(f"Wall_{wall['kind']}", f"{wall['idx']}_{wall['x1']:.1f}_{wall['y1']:.1f}")
    seg_count = 0

    cursor = 0.0
    for op_num, op in enumerate(openings):
        t0, t1, zb, zt = op["t0"], op["t1"], op["zb"], op["zt"]

        # Solid wall segment before this opening
        if t0 > cursor + 1e-4:
            place_local_box(
                f"{base_name}_S{seg_count}",
                wall,
                (cursor + t0) / 2.0,
                0.0,
                (z1 + wall_top) / 2.0,
                t0 - cursor,
                wall["thickness"],
                wall["height"],
                walls_col,
                mats["wall"],
            )
            seg_count += 1

        # Wall sill below opening (windows)
        if zb > z1 + 1e-4:
            place_local_box(
                f"{base_name}_Sill{op_num}",
                wall,
                (t0 + t1) / 2.0,
                0.0,
                (z1 + zb) / 2.0,
                t1 - t0,
                wall["thickness"],
                zb - z1,
                walls_col,
                mats["wall"],
            )
            seg_count += 1

        # Wall lintel above opening (doors & windows)
        if zt < wall_top - 1e-4:
            place_local_box(
                f"{base_name}_Lintel{op_num}",
                wall,
                (t0 + t1) / 2.0,
                0.0,
                (zt + wall_top) / 2.0,
                t1 - t0,
                wall["thickness"],
                wall_top - zt,
                walls_col,
                mats["wall"],
            )
            seg_count += 1

        build_opening_assembly(wall, op, doors_col, windows_col, mats)
        cursor = t1

    # Remaining solid wall segment after the last opening (or entire wall if none)
    if cursor < wall["length"] - 1e-4:
        name = base_name if not openings else f"{base_name}_S{seg_count}"
        place_local_box(
            name,
            wall,
            (cursor + wall["length"]) / 2.0,
            0.0,
            (z1 + wall_top) / 2.0,
            wall["length"] - cursor,
            wall["thickness"],
            wall["height"],
            walls_col,
            mats["wall"],
        )
        seg_count += 1

    return seg_count


def create_floor(x, y, width, height, thickness, name=None, collection=None, material=None):
    """Creates a floor slab where (x, y) is the bottom-left corner."""
    if width <= 0 or height <= 0 or thickness <= 0:
        return None
    cx = x + width / 2.0
    cy = y + height / 2.0
    cz = thickness / 2.0
    obj_name = _safe_name("Floor", name or f"{x:.1f}_{y:.1f}")
    return create_box(
        obj_name, cx, cy, cz, width, height, thickness, 0.0, collection, material
    )


def main():
    if "--" not in sys.argv:
        print("Usage: blender --background --python blender_script.py -- geometry.json output.blend")
        return

    args = sys.argv[sys.argv.index("--") + 1 :]
    if len(args) < 2:
        print("Usage: blender --background --python blender_script.py -- geometry.json output.blend")
        return

    geometry_file, output_file = args[0], args[1]

    with open(geometry_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()

    walls_col = _get_or_create_collection("Walls")
    floors_col = _get_or_create_collection("Floors")
    doors_col = _get_or_create_collection("Doors")
    windows_col = _get_or_create_collection("Windows")

    mats = {
        "wall": _get_or_create_material("Mat_Wall", (0.86, 0.84, 0.80, 1.0), roughness=0.85),
        "floor": _get_or_create_material("Mat_Floor", (0.68, 0.63, 0.56, 1.0), roughness=0.75),
        "door_frame": _get_or_create_material("Mat_DoorFrame", (0.32, 0.20, 0.12, 1.0), roughness=0.55),
        "window_frame": _get_or_create_material("Mat_WindowFrame", (0.18, 0.20, 0.22, 1.0), roughness=0.4, metallic=0.6),
        "glass": _get_or_create_material("Mat_Glass", (0.55, 0.78, 0.92, 0.35), roughness=0.08),
    }

    walls = prepare_walls(data.get("walls", []))

    placed_doors = 0
    skipped = 0
    for idx, door_data in enumerate(data.get("doors", [])):
        if assign_opening_to_wall(door_data, walls, "door", idx):
            placed_doors += 1
        else:
            skipped += 1

    placed_windows = 0
    for idx, window_data in enumerate(data.get("windows", [])):
        if assign_opening_to_wall(window_data, walls, "window", idx):
            placed_windows += 1
        else:
            skipped += 1

    wall_segments = 0
    for wall in walls:
        wall_segments += build_wall_and_openings(
            wall, walls_col, doors_col, windows_col, mats
        )

    for floor_data in data.get("floors", []):
        create_floor(
            floor_data["x"],
            floor_data["y"],
            floor_data["width"],
            floor_data["height"],
            floor_data["thickness"],
            name=floor_data.get("name"),
            collection=floors_col,
            material=mats["floor"],
        )

    print(
        f"Built {wall_segments} wall segment(s), {placed_doors} door opening(s), "
        f"{placed_windows} window opening(s) (skipped {skipped})."
    )

    bpy.ops.wm.save_as_mainfile(filepath=output_file)
    print(f"Saved to {output_file}")


if __name__ == "__main__":
    main()
