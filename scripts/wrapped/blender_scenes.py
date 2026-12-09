"""Render Blender Cycles (Metal GPU) hero plates for UKPlace Wrapped.

    /opt/homebrew/bin/blender -b -P scripts/wrapped/blender_scenes.py -- \
        --data wrapped.json --timeline timeline.json \
        --floor ukplace_floor_1024.png --assets assets_dir --out plates_dir [--scene all|title|...]
"""
import argparse
import json
import math
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

FPS = 25


# ------------------------------------------------------------------ easing & maths (matched to core.js)
def clamp(x, a=0.0, b=1.0):
    return a if x < a else (b if x > b else x)


def lerp(a, b, t):
    return a + (b - a) * t


def prog(t, start, dur):
    if dur <= 0:
        return 1.0 if t >= start else 0.0
    return clamp((t - start) / dur, 0.0, 1.0)


def in_quad(x):
    return x * x


def out_cubic(x):
    return 1.0 - pow(1.0 - x, 3.0)


def out_expo(x):
    return 1.0 if x >= 1.0 else 1.0 - pow(2.0, -10.0 * x)


def in_out_cubic(x):
    return 4.0 * x * x * x if x < 0.5 else 1.0 - pow(-2.0 * x + 2.0, 3.0) / 2.0


def in_out_sine(x):
    return -(math.cos(math.pi * x) - 1.0) / 2.0


def out_back(x):
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * pow(x - 1.0, 3.0) + c1 * pow(x - 1.0, 2.0)


def h_num(n):
    x = math.sin(n * 127.1 + 311.7) * 43758.5453
    return x - math.floor(x)


def union_jack(u, v):
    fx, fy = u * 60.0, v * 30.0
    hyp = math.hypot(1.0, 0.5)
    cx, cy = abs(fx - 30.0), abs(fy - 15.0)
    if cx < 3.0 or cy < 3.0:
        return "red"
    if cx < 5.0 or cy < 5.0:
        return "white"
    sA = (fy - fx / 2.0) / hyp
    sB = (fy - (30.0 - fx / 2.0)) / hyp
    left, top = fx < 30.0, fy < 15.0
    if (left and top) or ((not left) and (not top)):
        if abs(sA) < 3.0:
            is_red = (0 < sA < 2) if left else (-2 < sA < 0)
            return "red" if is_red else "white"
    elif abs(sB) < 3.0:
        is_red = (-2 < sB < 0) if left else (0 < sB < 2)
        return "red" if is_red else "white"
    return "blue"


def srgb_to_lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_lin(h):
    h = h.lstrip("#")
    return tuple(srgb_to_lin(int(h[i:i + 2], 16) / 255.0) for i in (0, 2, 4))


def lerp_col(c1, c2, t):
    return tuple(lerp(c1[i], c2[i], t) for i in range(3))


# ------------------------------------------------------------------ Three.js <-> Blender camera mapping
def t2b(x, y, z):
    return Vector((x, -z, y))


def set_cam_from_three(cam_obj, pos_t, look_t, fov_deg=42.0):
    loc, tgt = t2b(*pos_t), t2b(*look_t)
    cam_obj.location = loc
    direction = (tgt - loc).normalized()
    cam_obj.rotation_mode = "XYZ"
    cam_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    cam_obj.data.sensor_fit = "VERTICAL"
    cam_obj.data.sensor_height = 36.0
    cam_obj.data.lens = 18.0 / math.tan(math.radians(fov_deg) / 2.0)
    cam_obj.data.clip_start = 0.5
    cam_obj.data.clip_end = 5000.0


def look_cam(p, l, fov=42.0):
    return {"p": list(p), "l": list(l), "fov": float(fov)}


def mix_cam(a, b, k):
    return {
        "p": [lerp(a["p"][i], b["p"][i], k) for i in range(3)],
        "l": [lerp(a["l"][i], b["l"][i], k) for i in range(3)],
        "fov": lerp(a["fov"], b["fov"], k),
    }


def orbit(cx, cy, cz, radius, angle, height, ly=None):
    return look_cam(
        [cx + math.sin(angle) * radius, cy + height, cz + math.cos(angle) * radius],
        [cx, cy if ly is None else ly, cz],
        42.0,
    )


# ------------------------------------------------------------------ Cycles setup & floor
def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "GPU"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "METAL"
    prefs.get_devices()
    for d in prefs.devices:
        d.use = (d.type == "METAL")
    scene.cycles.samples = 18
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.04
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.denoising_use_gpu = True
    scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    scene.cycles.max_bounces = 4
    scene.cycles.diffuse_bounces = 2
    scene.cycles.glossy_bounces = 2
    scene.cycles.transmission_bounces = 2
    scene.render.use_persistent_data = True
    scene.render.resolution_x = 1080
    scene.render.resolution_y = 1920
    scene.render.resolution_percentage = 100
    scene.render.fps = FPS
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.compression = 15

    try:
        scene.view_settings.view_transform = "AgX"
        for lk in ("AgX - Medium High Contrast", "AgX - High Contrast", "None"):
            try:
                scene.view_settings.look = lk
                break
            except Exception:
                pass
    except Exception:
        pass
    scene.view_settings.exposure = 0.25

    world = bpy.data.worlds.new("WrappedWorld")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (0.008, 0.012, 0.032, 1.0)
    bg.inputs["Strength"].default_value = 0.35

    cam_data = bpy.data.cameras.new("MainCam")
    cam_obj = bpy.data.objects.new("MainCam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj
    return scene, cam_obj


def make_area_light(name, loc_t, look_t, energy, color, size, size_y=None):
    ldata = bpy.data.lights.new(name=name, type="AREA")
    ldata.energy = energy
    ldata.color = color
    ldata.shape = "RECTANGLE" if size_y else "DISK"
    ldata.size = size
    if size_y:
        ldata.size_y = size_y
    lobj = bpy.data.objects.new(name, ldata)
    bpy.context.scene.collection.objects.link(lobj)
    loc, tgt = t2b(*loc_t), t2b(*look_t)
    lobj.location = loc
    lobj.rotation_euler = (tgt - loc).normalized().to_track_quat("-Z", "Y").to_euler()
    return lobj


def build_pixel_board(floor_png: str, glow_boost=1.0):
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=1800.0)
    mesh = bpy.data.meshes.new("PixelBoardMesh")
    bm.to_mesh(mesh)
    bm.free()
    board = bpy.data.objects.new("PixelBoard", mesh)
    bpy.context.scene.collection.objects.link(board)

    mat = bpy.data.materials.new("PixelBoardMat")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    texcoord = nt.nodes.new("ShaderNodeTexCoord")
    map_uv = nt.nodes.new("ShaderNodeMapping")
    map_uv.inputs["Location"].default_value = (0.5, 0.5, 0.0)
    map_uv.inputs["Scale"].default_value = (1.0 / 3072.0, 1.0 / 3072.0, 1.0)
    nt.links.new(texcoord.outputs["Object"], map_uv.inputs["Vector"])

    img_art = bpy.data.images.load(floor_png, check_existing=True)
    img_art.colorspace_settings.name = "sRGB"
    tex_art = nt.nodes.new("ShaderNodeTexImage")
    tex_art.image = img_art
    tex_art.interpolation = "Closest"
    tex_art.extension = "CLIP"
    nt.links.new(map_uv.outputs["Vector"], tex_art.inputs["Vector"])

    brick = nt.nodes.new("ShaderNodeTexBrick")
    brick.offset = 0.0
    brick.squash = 1.0
    brick.inputs["Scale"].default_value = 1.0
    brick.inputs["Mortar Size"].default_value = 0.11
    brick.inputs["Mortar Smooth"].default_value = 0.02
    brick.inputs["Brick Width"].default_value = 1.0
    brick.inputs["Row Height"].default_value = 1.0
    brick.inputs["Color1"].default_value = (1.0, 1.0, 1.0, 1.0)
    brick.inputs["Color2"].default_value = (1.0, 1.0, 1.0, 1.0)
    brick.inputs["Mortar"].default_value = (0.0, 0.0, 0.0, 1.0)
    brick_scale = nt.nodes.new("ShaderNodeVectorMath")
    brick_scale.operation = "SCALE"
    brick_scale.inputs["Scale"].default_value = 1.0 / 3.0
    nt.links.new(texcoord.outputs["Object"], brick_scale.inputs[0])
    nt.links.new(brick_scale.outputs["Vector"], brick.inputs["Vector"])

    inv_fac = nt.nodes.new("ShaderNodeMath")
    inv_fac.operation = "SUBTRACT"
    inv_fac.inputs[0].default_value = 1.0
    nt.links.new(brick.outputs["Fac"], inv_fac.inputs[1])

    rad = nt.nodes.new("ShaderNodeVectorMath")
    rad.operation = "LENGTH"
    nt.links.new(texcoord.outputs["Object"], rad.inputs[0])

    fade = nt.nodes.new("ShaderNodeMapRange")
    fade.clamp = True
    fade.inputs["From Min"].default_value = 380.0
    fade.inputs["From Max"].default_value = 1280.0
    fade.inputs["To Min"].default_value = 1.0
    fade.inputs["To Max"].default_value = 0.05
    nt.links.new(rad.outputs["Value"], fade.inputs["Value"])

    dim_art = nt.nodes.new("ShaderNodeMix")
    dim_art.data_type = "RGBA"
    dim_art.inputs["A"].default_value = (0.004, 0.006, 0.014, 1.0)
    nt.links.new(fade.outputs["Result"], dim_art.inputs["Factor"])
    nt.links.new(tex_art.outputs["Color"], dim_art.inputs["B"])

    tile_base = nt.nodes.new("ShaderNodeVectorMath")
    tile_base.operation = "SCALE"
    tile_base.inputs["Scale"].default_value = 0.58
    nt.links.new(dim_art.outputs["Result"], tile_base.inputs[0])

    mix_base = nt.nodes.new("ShaderNodeMix")
    mix_base.data_type = "RGBA"
    mix_base.inputs["B"].default_value = (0.002, 0.003, 0.007, 1.0)
    nt.links.new(brick.outputs["Fac"], mix_base.inputs["Factor"])
    nt.links.new(tile_base.outputs["Vector"], mix_base.inputs["A"])
    nt.links.new(mix_base.outputs["Result"], bsdf.inputs["Base Color"])

    rough_map = nt.nodes.new("ShaderNodeMapRange")
    rough_map.inputs["To Min"].default_value = 0.16
    rough_map.inputs["To Max"].default_value = 0.80
    nt.links.new(brick.outputs["Fac"], rough_map.inputs["Value"])
    nt.links.new(rough_map.outputs["Result"], bsdf.inputs["Roughness"])

    coat_mul = nt.nodes.new("ShaderNodeMath")
    coat_mul.operation = "MULTIPLY"
    coat_mul.inputs[1].default_value = 0.55
    nt.links.new(inv_fac.outputs["Value"], coat_mul.inputs[0])
    nt.links.new(coat_mul.outputs["Value"], bsdf.inputs["Coat Weight"])
    bsdf.inputs["Coat Roughness"].default_value = 0.08
    bsdf.inputs["Metallic"].default_value = 0.06

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.32
    bump.inputs["Distance"].default_value = 0.14
    nt.links.new(inv_fac.outputs["Value"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    em_fade = nt.nodes.new("ShaderNodeMath")
    em_fade.operation = "MULTIPLY"
    nt.links.new(inv_fac.outputs["Value"], em_fade.inputs[0])
    nt.links.new(fade.outputs["Result"], em_fade.inputs[1])

    em_gain = nt.nodes.new("ShaderNodeMath")
    em_gain.operation = "MULTIPLY"
    em_gain.inputs[1].default_value = 0.25 * glow_boost
    nt.links.new(em_fade.outputs["Value"], em_gain.inputs[0])

    nt.links.new(tex_art.outputs["Color"], bsdf.inputs["Emission Color"])
    nt.links.new(em_gain.outputs["Value"], bsdf.inputs["Emission Strength"])

    board.data.materials.append(mat)
    return board


def make_enamel_mat(name, rgb, rough=0.14, coat=0.85, metal=0.06, emit=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    bsdf.inputs["Coat Weight"].default_value = coat
    bsdf.inputs["Coat Roughness"].default_value = 0.06
    if emit > 0:
        bsdf.inputs["Emission Color"].default_value = (*rgb, 1.0)
        bsdf.inputs["Emission Strength"].default_value = emit
    return m


def make_bevel_voxel_mesh(size, mat, name):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=size)
    bmesh.ops.bevel(bm, geom=list(bm.edges), offset=min(0.32, size * 0.095), segments=3, profile=0.5, affect="EDGES", clamp_overlap=True)
    for f in bm.faces:
        f.smooth = True
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(mat)
    return mesh


# ------------------------------------------------------------------ HERO 1: TITLE (Union Jack)
def setup_title(data, floor_png, _assets_dir, n_frames):
    scene, cam = reset_scene()
    build_pixel_board(floor_png, glow_boost=0.85)
    make_area_light("KeyTop", (110, 290, 210), (0, 72, 0), 420000.0, (0.96, 0.98, 1.0), 190, 140)
    make_area_light("RimRed", (-190, 105, -130), (0, 72, 0), 185000.0, (1.0, 0.16, 0.28), 160)
    make_area_light("RimBlue", (180, 130, -140), (0, 72, 0), 135000.0, (0.28, 0.52, 1.0), 170)
    make_area_light("FillFrontLow", (-110, 55, 290), (0, 72, 0), 145000.0, (0.86, 0.90, 1.0), 260)

    NX, NY, S = 66, 33, 3.2
    tile_size = S * 0.91
    mats = {
        "blue": make_enamel_mat("UJ_Blue", hex_lin("#0a2185"), rough=0.17, coat=0.85, metal=0.06),
        "white": make_enamel_mat("UJ_White", hex_lin("#edf1ff"), rough=0.14, coat=0.90, metal=0.03),
        "red": make_enamel_mat("UJ_Red", hex_lin("#e0102e"), rough=0.15, coat=0.85, metal=0.05),
    }
    meshes = {k: make_bevel_voxel_mesh(tile_size, v, f"FlagVoxel_{k}") for k, v in mats.items()}

    tiles = []
    col_grp = bpy.data.collections.new("FlagTiles")
    scene.collection.children.link(col_grp)
    for j in range(NY):
        for i in range(NX):
            k = j * NX + i
            c_key = union_jack((i + 0.5) / NX, (j + 0.5) / NY)
            r1, r2, r3 = h_num(k * 1.7), h_num(k * 3.1), h_num(k * 5.9)
            obj = bpy.data.objects.new(f"T_{k}", meshes[c_key])
            obj.rotation_mode = "XZY"
            col_grp.objects.link(obj)
            tiles.append({
                "obj": obj, "i": i, "j": j,
                "tx": (i - NX / 2.0 + 0.5) * S, "ty": (NY / 2.0 - j) * S + 72.0,
                "sx": (r1 - 0.5) * 420.0, "sy": 20.0 + r2 * 200.0, "sz": 40.0 + r3 * 260.0,
                "delay": 0.05 + (i / NX) * 1.1 + r1 * 0.4, "rx": r2 * 8.0, "ry": r3 * 8.0,
            })

    def set_frame(f):
        t = f / float(FPS)
        k_cam = in_out_cubic(prog(t, 0.0, 3.8))
        c = mix_cam(look_cam([30, 60, 90], [0, 72, -40], 50.0), look_cam([0, 84, 600], [0, 74, 0], 42.0), k_cam)
        c["p"][0] += math.sin(t * 0.4) * 10.0
        c["p"][2] -= t * 4.0
        set_cam_from_three(cam, c["p"], c["l"], c["fov"])
        cam.data.dof.use_dof = True
        cam.data.dof.focus_distance = (cam.location - t2b(0, 72, 0)).length
        cam.data.dof.aperture_fstop = lerp(3.4, 8.0, in_out_cubic(prog(t, 0.4, 3.0)))

        for v in tiles:
            p = out_expo(prog(t, v["delay"], 1.3))
            wave = math.sin(v["i"] * 0.2 - t * 2.6) * 5.0 * (v["i"] / NX + 0.2) + math.sin(v["j"] * 0.28 + t * 1.7) * 1.4
            sc = lerp(0.4, 1.0, p)
            obj = v["obj"]
            obj.location = t2b(lerp(v["sx"], v["tx"], p), lerp(v["sy"], v["ty"], p), lerp(v["sz"], wave, p))
            obj.scale = (sc, sc, sc)
            obj.rotation_euler = Euler(((1.0 - p) * v["rx"], 0.0, (1.0 - p) * v["ry"]), "XZY")
        scene.frame_set(f)

    return scene, cam, set_frame


# ------------------------------------------------------------------ HERO 2: MESSAGES TOWER KNOCK-OVER
def setup_messages(data, floor_png, _assets_dir, n_frames):
    scene, cam = reset_scene()
    build_pixel_board(floor_png, glow_boost=1.0)
    make_area_light("KeyCyan", (145, 290, 210), (0, 92, 0), 340000.0, (0.90, 0.96, 1.0), 170, 200)
    make_area_light("RimElectric", (-200, 170, -160), (0, 100, 0), 220000.0, (0.20, 0.85, 1.0), 140)
    make_area_light("RimRoyal", (190, 120, -140), (0, 80, 0), 140000.0, (0.22, 0.42, 1.0), 160)
    make_area_light("FillFront", (-40, 80, 260), (0, 90, 0), 75000.0, (0.76, 0.88, 1.0), 220)

    F, cube_size, step_xy, step_z = 7, 4.30, 4.36, 4.32
    N = max(60, min(2000, round(data["numbers"]["now"]["messages"] / 1000.0)))
    cols_hex = ["#38d9ff", "#2d5bff", "#f4f6ff", "#7ae4ff", "#1b3aa8", "#38d9ff"]
    emits = [0.38, 0.08, 0.52, 0.28, 0.04, 0.38]
    meshes = [make_bevel_voxel_mesh(cube_size, make_enamel_mat(f"TwM_{idx}", hex_lin(chx), rough=0.14, coat=0.85, metal=0.10, emit=emits[idx]), f"TwV_{idx}")
              for idx, chx in enumerate(cols_hex)]

    info = []
    col_grp = bpy.data.collections.new("MessageTower")
    scene.collection.children.link(col_grp)
    for i in range(N):
        c_idx = int(h_num(i * 2.3) * len(cols_hex)) % len(cols_hex)
        layer, cell = i // (F * F), i % (F * F)
        obj = bpy.data.objects.new(f"Tw_{i}", meshes[c_idx])
        obj.rotation_mode = "QUATERNION"
        col_grp.objects.link(obj)
        x = (cell % F - F / 2.0 + 0.5) * step_xy
        z = (cell // F - F / 2.0 + 0.5) * step_xy
        y = layer * step_z + cube_size * 0.5 + 0.01
        settled_loc = t2b(x, y, z)
        obj.location = settled_loc
        info.append({
            "obj": obj, "layer": layer, "x": x, "y": y, "z": z, "settled": settled_loc,
            "start": 0.25 + (i / N) * 3.4,
            "jx": (h_num(i * 7.7) - 0.5) * 140.0,
            "jz": (h_num(i * 9.1) - 0.5) * 140.0,
            "jit": (h_num(i * 11.3) - 0.5),
            "action": None,
        })

    f_tip = max(125, n_frames - 113)
    f_rel = f_tip + 32
    max_layer = max(1, max(v["layer"] for v in info))
    fall_dir = Vector((-0.82, 0.57, 0.0)).normalized()
    hinge_axis = Vector((0.0, 0.0, 1.0)).cross(fall_dir).normalized()
    pivot = fall_dir * (step_xy * 3.2)

    def tip_pose(item, f):
        p = clamp((f - f_tip) / 32.0, 0.0, 1.1)
        base_theta = 0.47 * (p ** 2.05)
        lag = 1.0 - 0.10 * (item["layer"] / max_layer) * math.sin(min(1.0, p) * math.pi)
        theta = base_theta * lag
        spread = max(0.0, theta - 0.16) * (item["layer"] / max_layer) * 2.2
        slight_off = Vector((item["jit"] * spread, item["jit"] * spread * 0.6, 0.0))
        q = Matrix.Rotation(theta, 4, hinge_axis).to_quaternion()
        pos = pivot + (q @ (item["settled"] - pivot)) + slight_off
        return pos, q

    scene.frame_start = max(1, f_rel - 4)
    scene.frame_end = n_frames
    scene.gravity = (0.0, 0.0, -95.0)
    bpy.ops.rigidbody.world_add()
    rw = scene.rigidbody_world
    rw.substeps_per_frame = 15
    rw.solver_iterations = 24
    rw.point_cache.frame_start = scene.frame_start
    rw.point_cache.frame_end = n_frames

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0, -5.0))
    floor_col = bpy.context.active_object
    floor_col.scale = (2400.0, 2400.0, 10.0)
    floor_col.hide_render = True
    bpy.ops.rigidbody.object_add(type="PASSIVE")
    floor_col.rigid_body.collision_shape = "BOX"
    floor_col.rigid_body.friction = 0.85
    floor_col.rigid_body.restitution = 0.22

    bpy.ops.object.select_all(action="DESELECT")
    for v in info:
        v["obj"].select_set(True)
    bpy.context.view_layer.objects.active = info[0]["obj"]
    bpy.ops.rigidbody.objects_add(type="ACTIVE")

    kfs = sorted({f_tip, f_tip + 8, f_tip + 16, f_tip + 24, f_rel - 3, f_rel - 2, f_rel - 1, f_rel})
    for v in info:
        obj = v["obj"]
        rb = obj.rigid_body
        rb.collision_shape = "BOX"
        rb.mass = 1.0
        rb.friction = 0.82
        rb.restitution = 0.22
        rb.use_margin = True
        rb.collision_margin = 0.008
        rb.linear_damping = 0.06
        rb.angular_damping = 0.10
        for kf in kfs:
            pos, q = tip_pose(v, kf)
            obj.location = pos
            obj.rotation_quaternion = q
            obj.keyframe_insert(data_path="location", frame=kf)
            obj.keyframe_insert(data_path="rotation_quaternion", frame=kf)
        rb.kinematic = True
        rb.keyframe_insert(data_path="kinematic", frame=f_rel)
        rb.kinematic = False
        rb.keyframe_insert(data_path="kinematic", frame=f_rel + 1)
        v["action"] = obj.animation_data.action

    bpy.ops.ptcache.bake_all(bake=True)

    def set_frame(f):
        t = f / float(FPS)
        ly = lerp(92.0, 44.0, in_out_cubic(prog(t, f_tip / FPS + 0.2, 2.6)))
        c = orbit(0, 0, 0, 240.0, 0.7 + t * 0.16, 150.0 + t * 4.0, ly)
        set_cam_from_three(cam, c["p"], c["l"], c["fov"])
        cam.data.dof.use_dof = True
        cam.data.dof.focus_distance = (cam.location - t2b(0, ly * 0.9, 0)).length
        cam.data.dof.aperture_fstop = 5.6

        if f < f_tip:
            rw.enabled = False
            for v in info:
                obj = v["obj"]
                if obj.animation_data and obj.animation_data.action is not None:
                    obj.animation_data.action = None
                p = prog(t, v["start"], 0.6)
                if p <= 0.0:
                    obj.hide_render = True
                    continue
                obj.hide_render = False
                e = in_quad(p)
                obj.location = t2b(lerp(v["x"] + v["jx"], v["x"], e), lerp(v["y"] + 320.0, v["y"], e), lerp(v["z"] + v["jz"], v["z"], e))
                obj.rotation_quaternion = Euler(((1.0 - p) * 3.0, (1.0 - p) * 2.0, 0.0), "XYZ").to_quaternion()
        elif f <= f_rel:
            rw.enabled = False
            for v in info:
                obj = v["obj"]
                obj.hide_render = False
                if obj.animation_data and obj.animation_data.action is not None:
                    obj.animation_data.action = None
                pos, q = tip_pose(v, f)
                obj.location = pos
                obj.rotation_quaternion = q
        else:
            rw.enabled = True
            for v in info:
                obj = v["obj"]
                obj.hide_render = False
                if v["action"] is not None and obj.animation_data.action is not v["action"]:
                    obj.animation_data.action = v["action"]
            scene.frame_set(f)

    return scene, cam, set_frame


# ------------------------------------------------------------------ HERO 3: SKYLINE
def pick_moments(data, n=3):
    days = data["calendar"]["days"]
    top = sorted(days, key=lambda d: -d[1])
    out = []
    for d in top:
        if any(abs((datetime.fromisoformat(d[0]) - datetime.fromisoformat(o[0])).days) < 14 for o in out):
            continue
        out.append(d)
        if len(out) == n:
            break
    return out


def setup_skyline(data, floor_png, _assets_dir, n_frames):
    scene, cam = reset_scene()
    build_pixel_board(floor_png, glow_boost=0.95)
    make_area_light("KeyArch", (130, 310, -240), (0, 20, 0), 550000.0, (0.94, 0.97, 1.0), 320, 420)
    make_area_light("RimCyan", (-190, 140, 120), (0, 30, 0), 210000.0, (0.22, 0.85, 1.0), 220)
    make_area_light("RimAmber", (175, 110, 180), (0, 35, 30), 175000.0, (1.0, 0.48, 0.24), 190)

    days = data["calendar"]["days"]
    dow0 = datetime.fromisoformat(days[0][0]).weekday()
    mx, mn = max(d[1] for d in days), min(d[1] for d in days)
    LV, S, GAP = 26, 4.4, 5.6
    top_days = set(d[0] for d in pick_moments(data, 3))
    weeks = math.ceil((len(days) + dow0) / 7.0)
    sky_len = weeks * GAP

    ramp = [hex_lin(h) for h in ("#101a52", "#1d3cc4", "#2d7bff", "#38d9ff", "#a6f0ff", "#ffffff")]
    hot_ramp = [hex_lin(h) for h in ("#5a0a1e", "#ff2e4d", "#ff7a2e", "#ffc23d", "#fff2c2")]
    cool_meshes = [
        make_bevel_voxel_mesh(S * 0.90, make_enamel_mat(f"SkyC_{i}", lerp_col(ramp[min(int(pos := (i / 9.0) * 5), 5)], ramp[min(int(pos) + 1, 5)], pos - int(pos)), rough=0.16, coat=0.85, metal=0.12, emit=0.08 + 0.55 * (i / 9.0) ** 2), f"SkyCM_{i}")
        for i in range(10)
    ]
    hot_meshes = [
        make_bevel_voxel_mesh(S * 0.90, make_enamel_mat(f"SkyH_{i}", lerp_col(hot_ramp[min(int(pos := (i / 5.0) * 4), 4)], hot_ramp[min(int(pos) + 1, 4)], pos - int(pos)), rough=0.14, coat=0.90, metal=0.08, emit=0.25 + 1.25 * (i / 5.0) ** 1.5), f"SkyHM_{i}")
        for i in range(6)
    ]

    cubes = []
    col_grp = bpy.data.collections.new("Skyline")
    scene.collection.children.link(col_grp)
    for k_day, (iso, n) in enumerate(days):
        idx = k_day + dow0
        f_val = (n - mn) / max(mx - mn, 1)
        w_idx, r_idx = idx // 7, idx % 7
        n_cubes = 1 + round((f_val ** 1.25) * LV)
        is_hot = iso in top_days
        x, z = (r_idx - 3.0) * GAP, (w_idx - weeks / 2.0 + 0.5) * GAP
        c_start = 0.5 + (w_idx / weeks) * 3.4 + r_idx * 0.03
        for lv in range(n_cubes):
            frac = min(1.0, (lv / max(n_cubes - 1, 1)) * (f_val ** 0.6) * 1.1)
            mesh = hot_meshes[min(5, round(frac * 5))] if is_hot else cool_meshes[min(9, round(frac * 9))]
            obj = bpy.data.objects.new(f"Sk_{k_day}_{lv}", mesh)
            col_grp.objects.link(obj)
            cubes.append({"obj": obj, "x": x, "z": z, "y": lv * S + S / 2.0, "at": c_start + lv * 0.016})

    def set_frame(f):
        t = f / float(FPS)
        half = sky_len / 2.0
        k = in_out_sine(prog(t, 0.3, 4.0))
        a = look_cam([-24.0, lerp(34.0, 120.0, k), -half - lerp(26.0, 80.0, k)],
                     [0.0, lerp(8.0, 22.0, k), lerp(-half + 50.0, 20.0, k)], 50.0)
        s = in_out_cubic(prog(t, 4.3, 4.0))
        if s <= 0.0:
            c = a
        else:
            r0 = math.hypot(-24.0, -(half + 80.0))
            ang0 = math.atan2(-24.0, -(half + 80.0))
            drift = prog(t, 8.3, 4.0) * 0.12
            rad = lerp(r0, 640.0, s)
            ang = lerp(ang0, -math.pi / 2.0, s) + drift
            c = look_cam([math.sin(ang) * rad, lerp(120.0, 165.0, s), math.cos(ang) * rad],
                         [0.0, lerp(22.0, 36.0, s), lerp(20.0, 0.0, s)], lerp(50.0, 48.0, s))
        set_cam_from_three(cam, c["p"], c["l"], c["fov"])
        cam.data.dof.use_dof = True
        cam.data.dof.focus_distance = (cam.location - t2b(0, 32, lerp(20.0, 0.0, s))).length
        cam.data.dof.aperture_fstop = 6.5

        for cb in cubes:
            p = prog(t, cb["at"], 0.3)
            obj = cb["obj"]
            if p <= 0.0:
                obj.hide_render = True
                continue
            obj.hide_render = False
            sc = max(0.001, out_back(p))
            obj.location = t2b(cb["x"], cb["y"] * lerp(0.6, 1.0, out_cubic(p)), cb["z"])
            obj.scale = (sc, sc, sc)
        scene.frame_set(f)

    return scene, cam, set_frame


# ------------------------------------------------------------------ HERO 4: CLOCK RING
def setup_clock(data, floor_png, _assets_dir, n_frames):
    scene, cam = reset_scene()
    build_pixel_board(floor_png, glow_boost=0.90)
    make_area_light("KeyOverhead", (95, 340, 160), (0, 24, 0), 420000.0, (0.95, 0.97, 1.0), 240, 240)
    make_area_light("RimMagenta", (-180, 140, -140), (0, 24, 0), 170000.0, (1.0, 0.25, 0.65), 160)
    make_area_light("RimCyan", (165, 130, -150), (0, 24, 0), 170000.0, (0.22, 0.85, 1.0), 160)

    hours = data["calendar"]["hours"]
    mx, peak = max(hours), hours.index(max(hours))
    R, S, LV = 58.0, 4.6, 26
    zone_cols = {"violet": ("#6a5cff", 0.35), "amber": ("#ffc23d", 0.42), "cyan": ("#38d9ff", 0.45),
                 "magenta": ("#ff4f9e", 0.42), "crimson": ("#ff2e4d", 0.48), "white": ("#ffffff", 0.85)}
    meshes = {k: make_bevel_voxel_mesh(S * 0.90, make_enamel_mat(f"Clk_{k}", hex_lin(hx), rough=0.14, coat=0.90, metal=0.12, emit=em), f"ClkM_{k}")
              for k, (hx, em) in zone_cols.items()}

    def zone_key(hr):
        return "violet" if hr <= 4 else ("amber" if hr <= 10 else ("cyan" if hr <= 16 else "magenta"))

    cubes = []
    col_grp = bpy.data.collections.new("ClockRing")
    scene.collection.children.link(col_grp)
    for hr, n in enumerate(hours):
        levels = 2 + round((n / mx) * LV)
        a = (hr / 24.0) * math.pi * 2.0
        for L in range(levels):
            for q in range(4):
                tx, rz = (q % 2 - 0.5) * S * 1.05, (q // 2 - 0.5) * S * 1.05
                rr = R + rz
                x, z, y = math.sin(a) * rr + math.cos(a) * tx, -math.cos(a) * rr + math.sin(a) * tx, L * S + S / 2.0
                ck = ("white" if L >= levels - 3 else "crimson") if hr == peak else zone_key(hr)
                obj = bpy.data.objects.new(f"Clk_{hr}_{L}_{q}", meshes[ck])
                obj.rotation_mode = "XZY"
                col_grp.objects.link(obj)
                cubes.append({"obj": obj, "x": x, "y": y, "z": z, "ry": -a, "at": 0.45 + hr * 0.075 + L * 0.012})

    for name_m, rad1, rad2, dep, locz, mat_m in [
        ("ClkHub", 16.0, 15.4, 3.2, 1.6, make_enamel_mat("ClkHubTi", hex_lin("#171d45"), rough=0.26, coat=0.35, metal=0.82)),
        ("ClkBezel", 11.5, 11.0, 1.2, 3.6, make_enamel_mat("ClkHubGold", hex_lin("#f2be42"), rough=0.18, coat=0.4, metal=1.0)),
        ("ClkJewel", 4.2, 3.6, 1.6, 4.4, make_enamel_mat("ClkHubJewel", hex_lin("#7ce8ff"), rough=0.08, coat=1.0, metal=0.1, emit=1.1)),
    ]:
        bm = bmesh.new()
        bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=48, radius1=rad1, radius2=rad2, depth=dep)
        if name_m == "ClkHub":
            bmesh.ops.bevel(bm, geom=list(bm.edges), offset=0.35, segments=2, clamp_overlap=True)
        for f_b in bm.faces:
            f_b.smooth = True
        mm = bpy.data.meshes.new(name_m + "Mesh")
        bm.to_mesh(mm); bm.free(); mm.materials.append(mat_m)
        ob = bpy.data.objects.new(name_m, mm)
        ob.location = (0.0, 0.0, locz)
        col_grp.objects.link(ob)

    hand_len = R - 6.0
    bm_hand = bmesh.new()
    bmesh.ops.create_cube(bm_hand, size=1.0)
    for v in bm_hand.verts:
        v.co.x *= 2.4
        v.co.y = (v.co.y + 0.5) * hand_len
        v.co.z *= 2.2
    bmesh.ops.bevel(bm_hand, geom=list(bm_hand.edges), offset=0.25, segments=2, clamp_overlap=True)
    for f_b in bm_hand.faces:
        f_b.smooth = True
    m_hand = bpy.data.meshes.new("ClkHandMesh")
    bm_hand.to_mesh(m_hand); bm_hand.free()
    m_hand.materials.append(make_enamel_mat("ClkHandMat", hex_lin("#ffffff"), rough=0.10, coat=1.0, emit=2.4))

    hand_pivot = bpy.data.objects.new("HandPivot", None)
    hand_pivot.location = (0.0, 0.0, 4.5)
    col_grp.objects.link(hand_pivot)
    o_hand = bpy.data.objects.new("ClkHand", m_hand)
    o_hand.parent = hand_pivot
    col_grp.objects.link(o_hand)

    sweep_pt = bpy.data.lights.new("HandSweepLight", type="POINT")
    sweep_pt.energy = 60000.0
    sweep_pt.color = (0.78, 0.94, 1.0)
    sweep_pt.shadow_soft_size = 6.0
    o_pt = bpy.data.objects.new("HandSweepLight", sweep_pt)
    o_pt.parent = hand_pivot
    o_pt.location = (0.0, hand_len * 0.72, 10.0)
    col_grp.objects.link(o_pt)

    def set_frame(f):
        t = f / float(FPS)
        c = orbit(0, 0, 0, 190.0 + t * 3.0, 0.15 + t * 0.07, 400.0 - t * 6.0, 18.0)
        set_cam_from_three(cam, c["p"], c["l"], c["fov"])
        cam.data.dof.use_dof = True
        cam.data.dof.focus_distance = (cam.location - t2b(0, 18, 0)).length
        cam.data.dof.aperture_fstop = 6.0

        for cb in cubes:
            p = prog(t, cb["at"], 0.28)
            obj = cb["obj"]
            if p <= 0.0:
                obj.hide_render = True
                continue
            obj.hide_render = False
            sc = max(0.001, out_back(p))
            obj.location = t2b(cb["x"], cb["y"], cb["z"])
            obj.scale = (sc, sc, sc)
            obj.rotation_euler = Euler((0.0, 0.0, cb["ry"]), "XZY")

        target = math.pi * 2.0 + (peak / 24.0) * math.pi * 2.0
        hand_pivot.rotation_euler = (0.0, 0.0, -in_out_cubic(prog(t, 0.45, 2.85)) * target)
        scene.frame_set(f)

    return scene, cam, set_frame


# ------------------------------------------------------------------ HERO 5: CASINO TOTALS
def build_chip_mesh(mats_3):
    bm = bmesh.new()
    segs, r_out, r_bevel, r_ring, r_in, hh, rec = 48, 7.0, 6.72, 4.95, 4.65, 0.86, 0.72

    def rv(r, z):
        return [bm.verts.new((math.cos(2 * math.pi * i / segs) * r, math.sin(2 * math.pi * i / segs) * r, z)) for i in range(segs)]

    tc, bc = bm.verts.new((0.0, 0.0, rec)), bm.verts.new((0.0, 0.0, -rec))
    t_in, t_ri, t_bv, t_ou = rv(r_in, rec), rv(r_ring, hh), rv(r_bevel, hh), rv(r_out, hh - 0.16)
    b_ou, b_bv, b_ri, b_in = rv(r_out, -hh + 0.16), rv(r_bevel, -hh), rv(r_ring, -hh), rv(r_in, -rec)
    for i in range(segs):
        j = (i + 1) % segs
        smat = 1 if (i % 8) in (0, 1) else 0
        for fv, mi, sm in [
            ((tc, t_in[i], t_in[j]), 2, False),
            ((t_in[i], t_ri[i], t_ri[j], t_in[j]), 2, True),
            ((t_ri[i], t_bv[i], t_bv[j], t_ri[j]), smat, True),
            ((t_bv[i], t_ou[i], t_ou[j], t_bv[j]), smat, True),
            ((t_ou[i], b_ou[i], b_ou[j], t_ou[j]), smat, True),
            ((b_ou[i], b_bv[i], b_bv[j], b_ou[j]), smat, True),
            ((b_bv[i], b_ri[i], b_ri[j], b_bv[j]), smat, True),
            ((b_ri[i], b_in[i], b_in[j], b_ri[j]), 2, True),
            ((bc, b_in[j], b_in[i]), 2, False),
        ]:
            f = bm.faces.new(fv); f.material_index = mi; f.smooth = sm
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new("CasinoChipMesh")
    bm.to_mesh(mesh); bm.free()
    for m in mats_3:
        mesh.materials.append(m)
    return mesh


def setup_casino(data, floor_png, _assets_dir, n_frames):
    scene, cam = reset_scene()
    build_pixel_board(floor_png, glow_boost=0.80)
    make_area_light("KeyOverhead", (75, 195, 105), (0, 28, 0), 210000.0, (1.0, 0.96, 0.90), 85)
    make_area_light("RimEmerald", (-130, 85, -80), (0, 24, 0), 95000.0, (0.18, 1.0, 0.60), 110)
    make_area_light("RimGold", (125, 70, -110), (0, 30, 0), 80000.0, (1.0, 0.80, 0.35), 95)
    make_area_light("FillFront", (0, 32, 165), (0, 34, 0), 38000.0, (0.85, 0.92, 1.0), 120)
    house_light = make_area_light("HouseCrimson", (115, 130, 45), (0, 115, 0), 0.0, (1.0, 0.18, 0.28), 75)

    def clay(name, rgb, rough=0.34, metal=0.0, coat=0.18, emit=0.0):
        return make_enamel_mat(name, rgb, rough=rough, coat=coat, metal=metal, emit=emit)

    ivory = clay("ChipIvory", hex_lin("#f2efe4"))
    emerald = clay("ChipEm", hex_lin("#0ea866"))
    emerald_d = clay("ChipEmD", hex_lin("#0b7f4d"), rough=0.36)
    gold_inlay = clay("ChipGold", hex_lin("#f2bd3f"), rough=0.20, metal=0.88, coat=0.35)
    obsidian = clay("ChipObs", hex_lin("#141824"), rough=0.32, coat=0.25)
    crimson = clay("ChipCrim", hex_lin("#ff1f42"), rough=0.25, coat=0.60, emit=0.32)
    crimson_in = clay("ChipCrimIn", hex_lin("#ff3858"), rough=0.22, metal=0.65, coat=0.5, emit=0.35)

    variants = [build_chip_mesh(ms) for ms in (
        [emerald, ivory, gold_inlay], [ivory, emerald_d, gold_inlay], [emerald_d, gold_inlay, ivory],
        [emerald, ivory, gold_inlay], [ivory, obsidian, gold_inlay], [gold_inlay, obsidian, ivory],
    )]
    house_mesh = build_chip_mesh([crimson, gold_inlay, crimson_in])

    cs = data["casino"]
    unit = 50000.0
    n, house = max(20, round(cs["staked"] / unit)), max(1, round(cs["house"] / unit))
    weights = [1.05, 1.5, 0.85, 1.25, 2.3, 1.1, 0.75, 1.35, 0.95]
    per = [round((w / sum(weights)) * n) for w in weights]

    chips = []
    col_grp = bpy.data.collections.new("CasinoChips")
    scene.collection.children.link(col_grp)
    k = 0
    for s, cnt in enumerate(per):
        sx, sz = (s % 3 - 1) * 17.0, (s // 3 - 1) * 17.0
        for j in range(cnt):
            if k >= n:
                break
            obj = bpy.data.objects.new(f"Chip_{k}", variants[(j + s) % len(variants)])
            obj.rotation_mode = "XZY"
            col_grp.objects.link(obj)
            chips.append({"obj": obj, "x": sx + (h_num(k) - 0.5) * 0.8, "z": sz + (h_num(k * 3) - 0.5) * 0.8,
                          "y": j * 1.8 + 0.9, "at": 0.25 + (k / n) * 2.6, "spin0": (h_num(k * 5) - 0.5) * 1.2})
            k += 1

    tallest = weights.index(max(weights))
    tx_t, tz_t, base_h = (tallest % 3 - 1) * 17.0, (tallest // 3 - 1) * 17.0, per[tallest] * 1.8
    for j in range(house):
        obj = bpy.data.objects.new(f"HouseChip_{j}", house_mesh)
        obj.rotation_mode = "XZY"
        col_grp.objects.link(obj)
        chips.append({"obj": obj, "x": tx_t + (h_num(900 + j) - 0.5) * 0.45, "z": tz_t + (h_num(950 + j) - 0.5) * 0.45,
                      "y": base_h + j * 1.8 + 0.9, "at": 3.2 + j * 0.09, "spin0": (h_num(800 + j) - 0.5) * 1.0})

    house_top_pos = t2b(tx_t, base_h + house * 1.8 * 0.6, tz_t)

    def set_frame(f):
        t = f / float(FPS)
        c = orbit(0, 0, 0, 150.0, 0.6 + t * 0.16, 105.0 - t * 3.0, 40.0)
        set_cam_from_three(cam, c["p"], c["l"], c["fov"])
        cam.data.dof.use_dof = True
        cam.data.dof.focus_distance = (cam.location - t2b(0, 34, 0)).length
        cam.data.dof.aperture_fstop = 4.8

        hk = in_out_cubic(prog(t, 3.05, 0.9))
        house_light.data.energy = lerp(0.0, 220000.0, hk)
        house_light.rotation_euler = (house_top_pos - house_light.location).normalized().to_track_quat("-Z", "Y").to_euler()

        for ch in chips:
            p = prog(t, ch["at"], 0.42)
            obj = ch["obj"]
            if p <= 0.0:
                obj.hide_render = True
                continue
            obj.hide_render = False
            e = in_quad(p)
            obj.location = t2b(ch["x"], lerp(ch["y"] + 160.0, ch["y"], e), ch["z"])
            obj.rotation_euler = Euler((0.0, -(1.0 - p) * 0.6, ch["spin0"] + (1.0 - p) * 4.0), "XZY")
        scene.frame_set(f)

    return scene, cam, set_frame


# ------------------------------------------------------------------ HERO 6: RICHEST COINS
def build_coin_mesh(mat_body, mat_face, name, scale_xyz=(1.0, 1.0, 1.0)):
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.verify()
    segs, r_out, r_bevel, r_rim, r_flat, hh, rec = 64, 5.0, 4.78, 4.18, 4.04, 0.64, 0.48

    def ring_reeding(r, z, reeded=False):
        return [bm.verts.new((math.cos(2 * math.pi * i / segs) * (r + (0.075 if (reeded and i % 2 == 0) else (-0.04 if reeded else 0.0))),
                              math.sin(2 * math.pi * i / segs) * (r + (0.075 if (reeded and i % 2 == 0) else (-0.04 if reeded else 0.0))), z))
                for i in range(segs)]

    tc, bc = bm.verts.new((0.0, 0.0, rec)), bm.verts.new((0.0, 0.0, -rec))
    t_flat, t_in, t_rim, t_bev, t_out = ring_reeding(r_flat, rec), ring_reeding(r_rim, rec), ring_reeding(r_rim, hh), ring_reeding(r_bevel, hh), ring_reeding(r_out, hh - 0.11, True)
    b_out, b_bev, b_rim, b_in, b_flat = ring_reeding(r_out, -hh + 0.11, True), ring_reeding(r_bevel, -hh), ring_reeding(r_rim, -hh), ring_reeding(r_rim, -rec), ring_reeding(r_flat, -rec)
    uv_span = r_rim * 2.12

    def set_uv(f):
        for lp in f.loops:
            lp[uv_layer].uv = (lp.vert.co.x / uv_span + 0.5, lp.vert.co.y / uv_span + 0.5)

    for i in range(segs):
        j = (i + 1) % segs
        for fv in ((tc, t_flat[i], t_flat[j]), (t_flat[i], t_in[i], t_in[j], t_flat[j])):
            f = bm.faces.new(fv); f.material_index = 1; f.smooth = False; set_uv(f)
        for fv, sm in [
            ((t_in[i], t_rim[i], t_rim[j], t_in[j]), True), ((t_rim[i], t_bev[i], t_bev[j], t_rim[j]), True),
            ((t_bev[i], t_out[i], t_out[j], t_bev[j]), True), ((t_out[i], b_out[i], b_out[j], t_out[j]), False),
            ((b_out[i], b_bev[i], b_bev[j], b_out[j]), True), ((b_bev[i], b_rim[i], b_rim[j], b_bev[j]), True),
            ((b_rim[i], b_in[i], b_in[j], b_rim[j]), True), ((b_in[i], b_flat[i], b_flat[j], b_in[j]), False),
            ((bc, b_flat[j], b_flat[i]), False),
        ]:
            f = bm.faces.new(fv); f.material_index = 0; f.smooth = sm

    if scale_xyz != (1.0, 1.0, 1.0):
        sx, sy, sz = scale_xyz
        for v in bm.verts:
            v.co.x *= sx
            v.co.y *= sy
            v.co.z *= sz
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh); bm.free()
    mesh.materials.append(mat_body); mesh.materials.append(mat_face)
    return mesh


def make_coin_mats(prefix, rgb, relief_rgb, assets_dir, rough=0.18):
    m_body = bpy.data.materials.new(f"{prefix}_Body")
    m_body.use_nodes = True
    nt = m_body.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
    bsdf.inputs["Metallic"].default_value = 1.0
    bsdf.inputs["Anisotropic"].default_value = 0.35
    tc = nt.nodes.new("ShaderNodeTexCoord")
    ns = nt.nodes.new("ShaderNodeTexNoise"); ns.inputs["Scale"].default_value = 18.0; ns.inputs["Detail"].default_value = 3.0
    nt.links.new(tc.outputs["Object"], ns.inputs["Vector"])
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = 0.25; mr.inputs["From Max"].default_value = 0.75
    mr.inputs["To Min"].default_value = max(0.06, rough - 0.06); mr.inputs["To Max"].default_value = rough + 0.07
    nt.links.new(ns.outputs["Fac"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])

    m_face = bpy.data.materials.new(f"{prefix}_Face")
    m_face.use_nodes = True
    fnt = m_face.node_tree
    fbsdf = fnt.nodes["Principled BSDF"]
    fbsdf.inputs["Metallic"].default_value = 1.0
    fbsdf.inputs["Coat Weight"].default_value = 0.25
    fbsdf.inputs["Coat Roughness"].default_value = 0.05

    img_bump = bpy.data.images.load(os.path.join(assets_dir, "ukpence_bump.png"), check_existing=True)
    img_bump.colorspace_settings.name = "Non-Color"
    img_mask = bpy.data.images.load(os.path.join(assets_dir, "ukpence_mask.png"), check_existing=True)
    img_mask.colorspace_settings.name = "Non-Color"
    uv_node = fnt.nodes.new("ShaderNodeTexCoord")

    tex_b = fnt.nodes.new("ShaderNodeTexImage"); tex_b.image = img_bump; tex_b.extension = "CLIP"
    fnt.links.new(uv_node.outputs["UV"], tex_b.inputs["Vector"])
    tex_m = fnt.nodes.new("ShaderNodeTexImage"); tex_m.image = img_mask; tex_m.extension = "CLIP"
    fnt.links.new(uv_node.outputs["UV"], tex_m.inputs["Vector"])

    bump = fnt.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.90; bump.inputs["Distance"].default_value = 0.18
    fnt.links.new(tex_b.outputs["Color"], bump.inputs["Height"])
    fnt.links.new(bump.outputs["Normal"], fbsdf.inputs["Normal"])

    mix_col = fnt.nodes.new("ShaderNodeMix"); mix_col.data_type = "RGBA"
    mix_col.inputs["A"].default_value = (*tuple(c * 0.72 for c in rgb), 1.0)
    mix_col.inputs["B"].default_value = (*relief_rgb, 1.0)
    fnt.links.new(tex_m.outputs["Color"], mix_col.inputs["Factor"])
    fnt.links.new(mix_col.outputs["Result"], fbsdf.inputs["Base Color"])

    rc = fnt.nodes.new("ShaderNodeMapRange")
    rc.inputs["To Min"].default_value = min(0.44, rough + 0.16); rc.inputs["To Max"].default_value = max(0.06, rough - 0.09)
    fnt.links.new(tex_m.outputs["Color"], rc.inputs["Value"])
    fnt.links.new(rc.outputs["Result"], fbsdf.inputs["Roughness"])
    return m_body, m_face


def setup_richest(data, floor_png, assets_dir, n_frames):
    scene, cam = reset_scene()
    build_pixel_board(floor_png, glow_boost=0.80)
    make_area_light("SoftboxOverhead", (15, 250, -30), (0, 12, 0), 340000.0, (1.0, 0.94, 0.82), 340, 280)
    make_area_light("RimCool", (-145, 95, -135), (0, 16, 0), 175000.0, (0.74, 0.88, 1.0), 160)
    make_area_light("RimWarm", (135, 90, 110), (0, 18, 0), 145000.0, (1.0, 0.82, 0.42), 160)
    make_area_light("FillFront", (60, 75, 190), (0, 14, 0), 85000.0, (0.94, 0.96, 1.0), 180)

    b1, f1 = make_coin_mats("CoinTop1", hex_lin("#f6d268"), hex_lin("#fff4bf"), assets_dir, rough=0.16)
    b2, f2 = make_coin_mats("CoinGold", hex_lin("#e8a825"), hex_lin("#ffe68a"), assets_dir, rough=0.19)
    b3, f3 = make_coin_mats("CoinBronze", hex_lin("#9a602e"), hex_lin("#e6b072"), assets_dir, rough=0.26)
    m_champagne = build_coin_mesh(b1, f1, "CoinMesh_1")
    m_gold = build_coin_mesh(b2, f2, "CoinMesh_Gold")
    m_bronze = build_coin_mesh(b3, f3, "CoinMesh_Bronze")

    vals = (data["money"].get("top100") or [r["n"] for r in data["money"]["richest"]])[:100]
    side = math.ceil(math.sqrt(len(vals)))
    cells = sorted(((i - (side - 1) / 2.0, j - (side - 1) / 2.0) for i in range(side) for j in range(side)),
                   key=lambda c: (math.hypot(c[0], c[1]), math.atan2(c[1], c[0])))
    unit = max(500.0, vals[0] / 40.0)

    coins = []
    col_grp = bpy.data.collections.new("RichCoins")
    scene.collection.children.link(col_grp)
    for r, v in enumerate(vals):
        cnt = max(1, round(v / unit))
        cx, cz = cells[r]
        mesh = m_champagne if r == 0 else (m_gold if r < 10 else m_bronze)
        for j in range(cnt):
            obj = bpy.data.objects.new(f"Coin_{r}_{j}", mesh)
            obj.rotation_mode = "XZY"
            col_grp.objects.link(obj)
            coins.append({
                "obj": obj,
                "x": cx * 13.0 + (h_num(r * 31 + j) - 0.5) * 0.24,
                "z": cz * 13.0 + (h_num(r * 47 + j) - 0.5) * 0.24,
                "y": j * 1.35 + 0.7,
                "at": 0.3 + r * 0.022 + j * 0.02,
                "yaw": 0.98 + (h_num(r * 19 + j) - 0.5) * 0.45,
            })

    def set_frame(f):
        t = f / float(FPS)
        # Aimed slightly high (ly=32) so coins sit cleanly in the open lower half (y=1060..1640px) beneath the Top 10 list!
        c = orbit(0, 0, 0, 155.0, 0.5 + t * 0.12, 138.0 - t * 4.0, 32.0)
        set_cam_from_three(cam, c["p"], c["l"], c["fov"])
        cam.data.dof.use_dof = True
        cam.data.dof.focus_distance = (cam.location - t2b(0, 20, 0)).length
        cam.data.dof.aperture_fstop = 5.6

        for cn in coins:
            p = prog(t, cn["at"], 0.35)
            obj = cn["obj"]
            if p <= 0.0:
                obj.hide_render = True
                continue
            obj.hide_render = False
            e = out_cubic(p)
            obj.location = t2b(cn["x"], lerp(cn["y"] + 60.0, cn["y"], e), cn["z"])
            obj.rotation_euler = Euler((0.0, 0.0, cn["yaw"] + (1.0 - p) * 3.0), "XZY")
        scene.frame_set(f)

    return scene, cam, set_frame


# ------------------------------------------------------------------ HERO 7: SWEAR JAR (GLASS + UKPENCE COINS)
def setup_swears(data, floor_png, assets_dir, n_frames):
    scene, cam = reset_scene()
    scene.cycles.transmission_bounces = 6
    scene.cycles.transparent_max_bounces = 6
    scene.cycles.sample_clamp_indirect = 8.0
    build_pixel_board(floor_png, glow_boost=0.85)

    make_area_light("KeyOverhead", (45, 135, 85), (0, 12, 0), 145000.0, (1.0, 0.95, 0.85), 78)
    make_area_light("RimGoldL", (-72, 35, -35), (0, 10, 0), 70000.0, (1.0, 0.80, 0.35), 40, 80)
    make_area_light("RimCoolR", (72, 42, -30), (0, 12, 0), 68000.0, (0.45, 0.85, 1.0), 40, 80)
    make_area_light("FillFront", (0, 32, 112), (0, 11, 0), 30000.0, (0.95, 0.97, 1.0), 90)

    col_grp = bpy.data.collections.new("SwearJarScene")
    scene.collection.children.link(col_grp)

    # Open-top Glass Mason Jar (no lid) standing on y = 0..19.9
    glass_mat = bpy.data.materials.new("JarGlass")
    glass_mat.use_nodes = True
    gbsdf = glass_mat.node_tree.nodes["Principled BSDF"]
    gbsdf.inputs["Base Color"].default_value = (0.92, 0.97, 1.0, 1.0)
    gbsdf.inputs["Roughness"].default_value = 0.03
    gbsdf.inputs["IOR"].default_value = 1.48
    gbsdf.inputs["Transmission Weight"].default_value = 0.96
    gbsdf.inputs["Coat Weight"].default_value = 0.35

    prof = [
        (0.0, 0.01), (8.2, 0.01), (9.4, 0.8), (9.55, 15.2), (8.45, 18.6),
        (8.85, 19.6), (8.65, 19.9), (8.05, 19.9), (7.85, 18.6), (8.7, 15.2),
        (8.5, 1.1), (0.0, 0.85),
    ]
    bm_jar = bmesh.new()
    segs = 64
    rings = [[bm_jar.verts.new((math.cos(2 * math.pi * i / segs) * r, math.sin(2 * math.pi * i / segs) * r, z)) for i in range(segs)]
             for r, z in prof]
    for a in range(len(rings) - 1):
        for i in range(segs):
            j = (i + 1) % segs
            f = bm_jar.faces.new((rings[a][i], rings[a][j], rings[a + 1][j], rings[a + 1][i]))
            f.smooth = True
    bmesh.ops.recalc_face_normals(bm_jar, faces=bm_jar.faces)
    m_jar = bpy.data.meshes.new("SwearJarMesh")
    bm_jar.to_mesh(m_jar); bm_jar.free(); m_jar.materials.append(glass_mat)
    o_jar = bpy.data.objects.new("SwearJar", m_jar)
    col_grp.objects.link(o_jar)

    # Bullet passive jar collider (wide pixel floor + thicker interior base + 16 rim-height walls)
    scene.frame_start = 1
    scene.frame_end = n_frames
    scene.gravity = (0.0, 0.0, -180.0)
    bpy.ops.rigidbody.world_add()
    rw = scene.rigidbody_world
    rw.substeps_per_frame = 16
    rw.solver_iterations = 20
    rw.point_cache.frame_start = 1
    rw.point_cache.frame_end = n_frames

    def add_passive_box(loc, scale, rot_z=0.0):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
        ob = bpy.context.active_object
        ob.scale = scale
        ob.rotation_euler = (0.0, 0.0, rot_z)
        ob.hide_render = True
        bpy.ops.rigidbody.object_add(type="PASSIVE")
        ob.rigid_body.collision_shape = "BOX"
        ob.rigid_body.friction = 0.55
        ob.rigid_body.restitution = 0.02

    add_passive_box((0.0, 0.0, -0.5), (160.0, 160.0, 1.0))
    add_passive_box((0.0, 0.0, 0.35), (16.4, 16.4, 1.1))
    for w_i in range(16):
        ang = 2 * math.pi * w_i / 16.0
        add_passive_box((math.cos(ang) * 8.7, math.sin(ang) * 8.7, 9.85), (1.4, 4.2, 18.8), rot_z=ang)

    # 460 1:1-scaled UKPence coins falling from ABOVE the top edge of the screen (z >= 89)
    b1, f1 = make_coin_mats("SwCoin1", hex_lin("#f6d268"), hex_lin("#fff4bf"), assets_dir, rough=0.16)
    b2, f2 = make_coin_mats("SwCoin2", hex_lin("#e8a825"), hex_lin("#ffe68a"), assets_dir, rough=0.19)
    m_c1 = build_coin_mesh(b1, f1, "SwCoinMesh_1", scale_xyz=(0.40, 0.40, 0.62))
    m_c2 = build_coin_mesh(b2, f2, "SwCoinMesh_2", scale_xyz=(0.40, 0.40, 0.62))

    coin_objs = []
    n_coins = 460
    lanes = ((2.15, 2.15), (-2.15, -2.15), (-2.15, 2.15), (2.15, -2.15))
    for i in range(n_coins):
        mesh = m_c1 if i % 4 == 0 else m_c2
        obj = bpy.data.objects.new(f"SwCoin_{i}", mesh)
        obj.rotation_mode = "XYZ"
        col_grp.objects.link(obj)
        drop_f = 1 + int((i / n_coins) * 184)
        lx, ly = lanes[i % 4]
        sx = lx + (h_num(i * 7.1) - 0.5) * 0.25
        sy = ly + (h_num(i * 9.7) - 0.5) * 0.25
        tier = (i // 4) % 8
        sz = 89.0 + tier * 4.6
        rx0, ry0 = (h_num(i * 11.1) - 0.5) * 1.4, (h_num(i * 13.7) - 0.5) * 1.4
        obj.location = (sx, sy, sz)
        obj.rotation_euler = (rx0, ry0, h_num(i * 5.1) * 6.28)
        coin_objs.append((obj, drop_f))

    bpy.ops.object.select_all(action="DESELECT")
    for ob, _ in coin_objs:
        ob.select_set(True)
    bpy.context.view_layer.objects.active = coin_objs[0][0]
    bpy.ops.rigidbody.objects_add(type="ACTIVE")
    for ob, df in coin_objs:
        rb = ob.rigid_body
        rb.collision_shape = "CYLINDER"
        rb.mass = 1.0
        rb.friction = 0.55
        rb.restitution = 0.02
        rb.use_margin = True
        rb.collision_margin = 0.025
        rb.linear_damping = 0.42
        rb.angular_damping = 0.25

        if df <= 1:
            rb.kinematic = False
            rb.collision_collections[0] = True
            rb.collision_collections[1] = False
            ob.hide_render = False
        else:
            pre_f = df - 1
            rb.kinematic = True
            rb.collision_collections[0] = False
            rb.collision_collections[1] = True
            rb.keyframe_insert(data_path="kinematic", frame=pre_f)
            rb.keyframe_insert(data_path="collision_collections", index=0, frame=pre_f)
            rb.keyframe_insert(data_path="collision_collections", index=1, frame=pre_f)
            ob.hide_render = True
            ob.keyframe_insert(data_path="hide_render", frame=pre_f)

            rb.kinematic = False
            rb.collision_collections[0] = True
            rb.collision_collections[1] = False
            rb.keyframe_insert(data_path="kinematic", frame=df)
            rb.keyframe_insert(data_path="collision_collections", index=0, frame=df)
            rb.keyframe_insert(data_path="collision_collections", index=1, frame=df)
            ob.hide_render = False
            ob.keyframe_insert(data_path="hide_render", frame=df)

    bpy.ops.ptcache.bake_all(bake=True)
    for pf in (35, 85, 145, n_frames):
        scene.frame_set(pf)
        ins = out_f = hi = 0
        for ob, _ in coin_objs:
            if ob.hide_render:
                continue
            r_xy = math.hypot(ob.matrix_world.translation.x, ob.matrix_world.translation.y)
            z_w = ob.matrix_world.translation.z
            if z_w > 22.0:
                hi += 1
            elif r_xy < 8.8 and z_w < 21.5:
                ins += 1
            else:
                out_f += 1
        print(f"[swears physics f={pf}] inside_jar={ins}, overflow={out_f}, falling_high={hi}", flush=True)

    def set_frame(f):
        t = f / float(FPS)
        c = look_cam([math.sin(t * 0.25) * 9.0, 42.0, 136.0], [0.0, 36.0, 0.0], 39.0)
        set_cam_from_three(cam, c["p"], c["l"], c["fov"])
        cam.data.dof.use_dof = True
        cam.data.dof.focus_distance = (cam.location - t2b(0, 10, 0)).length
        cam.data.dof.aperture_fstop = 6.5
        scene.frame_set(max(1, f + 1))

    return scene, cam, set_frame


# ------------------------------------------------------------------ HERO 8: THE DOOR
def setup_door(data, floor_png, _assets_dir, n_frames):
    scene, cam = reset_scene()
    build_pixel_board(floor_png, glow_boost=0.85)
    l_key = make_area_light("KeyDoor", (10, 190, 90), (0, 14, 0), 175000.0, (0.95, 0.97, 1.0), 180)
    l_key.visible_glossy = False
    l_fill = make_area_light("FillFront", (-40, 70, 130), (0, 15, 0), 50000.0, (0.88, 0.93, 1.0), 160)
    l_fill.visible_glossy = False
    make_area_light("RimGreen", (-95, 65, -45), (0, 14, 0), 70000.0, (0.65, 1.0, 0.25), 110)
    make_area_light("RimRed", (95, 65, -45), (0, 14, 0), 85000.0, (1.0, 0.16, 0.28), 110)

    col_grp = bpy.data.collections.new("DoorScene")
    scene.collection.children.link(col_grp)

    # Simple closed front-facing 3D door with glowing crimson frame and metallic gold handle
    door_mat = make_enamel_mat("DoorNavy", hex_lin("#0c1230"), rough=0.72, coat=0.0, metal=0.0)
    door_mat.node_tree.nodes["Principled BSDF"].inputs["Specular IOR Level"].default_value = 0.06
    neon_mat = make_enamel_mat("DoorNeon", hex_lin("#e00622"), rough=0.45, coat=0.0, emit=0.45)
    knob_mat = make_enamel_mat("DoorBrass", hex_lin("#ffc23d"), rough=0.22, coat=0.2, metal=0.95, emit=0.18)
    green_mat = make_enamel_mat("DoorInCube", hex_lin("#7cff00"), rough=0.30, coat=0.2, emit=0.75)
    red_mat = make_enamel_mat("DoorOutCube", hex_lin("#ff0d2e"), rough=0.30, coat=0.2, emit=0.75)

    def add_box(name, size_xyz, loc_b, mat):
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        for v in bm.verts:
            v.co.x *= size_xyz[0]; v.co.y *= size_xyz[1]; v.co.z *= size_xyz[2]
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=min(0.22, min(size_xyz) * 0.14), segments=2, clamp_overlap=True)
        for f in bm.faces: f.smooth = True
        m = bpy.data.meshes.new(name + "M")
        bm.to_mesh(m); bm.free(); m.materials.append(mat)
        ob = bpy.data.objects.new(name, m)
        ob.location = loc_b
        col_grp.objects.link(ob)
        return ob

    add_box("DoorSlab", (16.8, 2.0, 29.0), (0.0, 0.0, 15.0), door_mat)
    add_box("FrameL", (1.4, 2.4, 30.4), (-9.1, 0.0, 15.2), neon_mat)
    add_box("FrameR", (1.4, 2.4, 30.4), (9.1, 0.0, 15.2), neon_mat)
    add_box("FrameT", (19.6, 2.4, 1.4), (0.0, 0.0, 30.4), neon_mat)
    add_box("DoorKnob", (1.6, 1.4, 1.6), (5.2, -1.35, 14.5), knob_mat)

    sv = data["server"]
    tot = max(1, sv["joined"] + sv["left"])
    n_in = max(8, round(46 * sv["joined"] / tot))
    n_out = max(6, round(46 * sv["left"] / tot))
    m_in = make_bevel_voxel_mesh(2.6, green_mat, "DoorInM")
    m_out = make_bevel_voxel_mesh(2.6, red_mat, "DoorOutM")

    particles = []
    for kind, n_cnt, m_c in (("in", n_in, m_in), ("out", n_out, m_out)):
        for i in range(n_cnt):
            ob = bpy.data.objects.new(f"DP_{kind}_{i}", m_c)
            col_grp.objects.link(ob)
            particles.append({
                "obj": ob, "kind": kind, "phase": h_num((100 if kind == "out" else 0) + i * 3.7),
                "jit_y": (h_num(i * 9.3) - 0.5) * 8.0, "jit_z": (h_num(i * 11.7) - 0.5) * 6.0,
                "spin": h_num(i * 5.9) * 6.0,
            })

    def set_frame(f):
        t = f / float(FPS)
        c = look_cam([math.sin(t * 0.25) * 3.0, 32.0, 165.0], [0.0, 4.0, 0.0], 40.0)
        set_cam_from_three(cam, c["p"], c["l"], c["fov"])
        cam.data.dof.use_dof = True
        cam.data.dof.focus_distance = (cam.location - t2b(0, 15, 0)).length
        cam.data.dof.aperture_fstop = 6.5

        for pt in particles:
            ob = pt["obj"]
            start = 0.3 if pt["kind"] == "in" else 0.6
            if t < start:
                ob.hide_render = True
                continue
            ob.hide_render = False
            u = ((t - start) * 0.58 + pt["phase"]) % 1.0
            if pt["kind"] == "in":
                p0 = (-92.0, 17.5 + pt["jit_y"], -6.0)
                p1 = (-32.0, 21.0 + pt["jit_y"] * 0.5, -7.5)
                p2 = (0.0, 15.5 + pt["jit_y"] * 0.3, -12.0)
            else:
                p0 = (0.0, 11.5 + pt["jit_y"] * 0.3, -12.0)
                p1 = (32.0, 8.5 + pt["jit_y"] * 0.5, -7.5)
                p2 = (92.0, 11.0 + pt["jit_y"], -6.0)
            px = (1 - u) ** 2 * p0[0] + 2 * (1 - u) * u * p1[0] + u ** 2 * p2[0]
            py = (1 - u) ** 2 * p0[1] + 2 * (1 - u) * u * p1[1] + u ** 2 * p2[1]
            pz = min(-3.5, (1 - u) ** 2 * p0[2] + 2 * (1 - u) * u * p1[2] + u ** 2 * p2[2] + pt["jit_z"] * math.sin(u * math.pi))
            sc = max(0.001, math.sin(u * math.pi) ** 0.35)
            ob.location = t2b(px, py, pz)
            ob.scale = (sc, sc, sc)
            ob.rotation_euler = Euler((u * 3.2 + pt["spin"], u * 2.4, pt["spin"]), "XYZ")
        scene.frame_set(f)

    return scene, cam, set_frame


# ------------------------------------------------------------------ HERO 9: FINALE (1,152-MEMBER 3D UNION JACK)
def setup_finale(data, floor_png, assets_dir, n_frames):
    scene, cam = reset_scene()
    build_pixel_board(floor_png, glow_boost=0.80)
    make_area_light("KeyFlag", (110, 220, 320), (0, 60, 0), 380000.0, (0.96, 0.98, 1.0), 260, 180)
    make_area_light("RimFlagRed", (-240, 110, -140), (0, 60, 0), 180000.0, (1.0, 0.18, 0.30), 180)
    make_area_light("RimFlagBlue", (240, 120, -140), (0, 60, 0), 180000.0, (0.25, 0.50, 1.0), 180)

    COLS, ROWS, S, GAP, Y0 = 48, 24, 4.2, 4.5, 60.0
    cells = []
    for cy in range(ROWS):
        for cx in range(COLS):
            dx, dy = (cx - (COLS - 1) / 2.0) / 2.0, cy - (ROWS - 1) / 2.0
            cells.append((cx, cy, math.hypot(dx, dy), math.atan2(dy, dx)))
    mid_cx, mid_cy = COLS // 2, ROWS // 2
    cells.sort(key=lambda c: (
        0 if max(abs(c[0] - mid_cx), abs(c[1] - mid_cy)) <= 1 else 1,
        max(abs(c[0] - mid_cx), abs(c[1] - mid_cy)) if max(abs(c[0] - mid_cx), abs(c[1] - mid_cy)) <= 1 else 0,
        c[2], c[3],
    ))

    atlas_path = os.path.join(assets_dir, "wall_atlas.png")
    img_atlas = bpy.data.images.load(atlas_path, check_existing=True)
    img_atlas.colorspace_settings.name = "sRGB"

    mat_rim = make_enamel_mat("FinRimMat", hex_lin("#222844"), rough=0.22, coat=0.6, metal=0.75)
    mat_face = bpy.data.materials.new("FinAvatarFace")
    mat_face.use_nodes = True
    nt = mat_face.node_tree
    nt.nodes.clear()
    out_n = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.14
    bsdf.inputs["Coat Weight"].default_value = 0.85
    bsdf.inputs["Coat Roughness"].default_value = 0.06
    bsdf.inputs["Metallic"].default_value = 0.05
    nt.links.new(bsdf.outputs["BSDF"], out_n.inputs["Surface"])

    texcoord = nt.nodes.new("ShaderNodeTexCoord")
    tex_av = nt.nodes.new("ShaderNodeTexImage")
    tex_av.image = img_atlas
    tex_av.extension = "CLIP"
    nt.links.new(texcoord.outputs["UV"], tex_av.inputs["Vector"])

    obj_info = nt.nodes.new("ShaderNodeObjectInfo")
    tint_val = nt.nodes.new("ShaderNodeValue")
    tint_val.outputs[0].default_value = 0.0
    mix_col = nt.nodes.new("ShaderNodeMix")
    mix_col.data_type = "RGBA"
    nt.links.new(tint_val.outputs[0], mix_col.inputs["Factor"])
    nt.links.new(tex_av.outputs["Color"], mix_col.inputs["A"])
    nt.links.new(obj_info.outputs["Color"], mix_col.inputs["B"])
    nt.links.new(mix_col.outputs["Result"], bsdf.inputs["Base Color"])
    nt.links.new(mix_col.outputs["Result"], bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = 0.25

    ids = data.get("wall", [])[:COLS * ROWS]
    n_tiles = len(ids)
    col_grp = bpy.data.collections.new("FinaleMosaic")
    scene.collection.children.link(col_grp)

    def make_photo_tile_mesh(k_idx):
        bm = bmesh.new()
        uv_layer = bm.loops.layers.uv.verify()
        bmesh.ops.create_cube(bm, size=1.0)
        for v in bm.verts:
            v.co.x *= S; v.co.y *= 1.1; v.co.z *= S
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=0.22, segments=2, clamp_overlap=True)
        col_a, row_a = k_idx % COLS, k_idx // COLS
        u0, u1 = (col_a + 0.03) / COLS, (col_a + 0.97) / COLS
        v_top, v_bot = 1.0 - (row_a + 0.03) / ROWS, 1.0 - (row_a + 0.97) / ROWS
        for f in bm.faces:
            f.smooth = True
            # Front face looks toward -Y (Blender) = +Z (Three.js)
            if f.normal.y < -0.6:
                f.material_index = 1
                f.smooth = False
                for lp in f.loops:
                    lp[uv_layer].uv = (lerp(u0, u1, lp.vert.co.x / S + 0.5), lerp(v_bot, v_top, lp.vert.co.z / S + 0.5))
            else:
                f.material_index = 0
        mm = bpy.data.meshes.new(f"FinM_{k_idx}")
        bm.to_mesh(mm); bm.free()
        mm.materials.append(mat_rim); mm.materials.append(mat_face)
        return mm

    uj_lin = {"blue": hex_lin("#0a1f78"), "white": hex_lin("#f4f6ff"), "red": hex_lin("#e0102e")}
    tiles = []
    for i in range(n_tiles):
        cx, cy, _, _ = cells[i]
        u, v = (cx + 0.5) / COLS, (cy + 0.5) / ROWS
        col = uj_lin[union_jack(u, v)]
        ob = bpy.data.objects.new(f"FT_{i}", make_photo_tile_mesh(i))
        ob.color = (*col, 1.0)
        ob.rotation_mode = "XYZ"
        col_grp.objects.link(ob)
        tiles.append({
            "obj": ob, "u": u, "v": v,
            "tx": (cx - COLS / 2.0 + 0.5) * GAP,
            "ty": (ROWS / 2.0 - cy - 0.5) * GAP + Y0,
            "sx": (h_num(i * 1.3) - 0.5) * 900.0,
            "sy": Y0 + (h_num(i * 2.9) - 0.5) * 900.0,
            "sz": 300.0 + h_num(i * 4.7) * 400.0,
            "at": -2.0 if i < 9 else 0.1 + (i / n_tiles) * 3.0 + h_num(i * 6.1) * 0.15,
            "spin": h_num(i * 8.3) * 10.0,
        })

    first_tx, first_ty = tiles[0]["tx"], tiles[0]["ty"]
    fit = (COLS * GAP + 24.0) / (2.0 * math.tan(math.radians(42.0) / 2.0) * (1080.0 / 1920.0))

    def set_frame(f):
        t = f / float(FPS)
        k_cam = in_out_cubic(prog(t, 0.6, 5.0))
        a = look_cam([first_tx, first_ty, 64.0], [first_tx, first_ty, 0.0], 40.0)
        b = look_cam([0.0, Y0 + 16.0, fit], [0.0, Y0 + 16.0, 0.0], 42.0)
        c = mix_cam(a, b, k_cam)
        set_cam_from_three(cam, c["p"], c["l"], c["fov"])
        cam.data.dof.use_dof = True
        cam.data.dof.focus_distance = (cam.location - t2b(lerp(first_tx, 0.0, k_cam), lerp(first_ty, Y0 + 16.0, k_cam), 0.0)).length
        cam.data.dof.aperture_fstop = lerp(4.0, 8.0, k_cam)

        tint_val.outputs[0].default_value = in_out_cubic(prog(t, 3.8, 1.6)) * 0.58
        omega = math.pi / 2.0  # Exact 4.00s (100-frame) seamless periodic wave loop!
        for tl in tiles:
            p = out_expo(prog(t, tl["at"], 1.4))
            ob = tl["obj"]
            if p <= 0.0:
                ob.hide_render = True
                continue
            ob.hide_render = False
            wave = math.sin(tl["u"] * 9.0 - t * omega) * 3.0 * tl["u"] + math.sin(tl["v"] * 5.0 + t * omega) * 1.0
            sc = lerp(0.6, 1.0, p)
            ob.location = t2b(lerp(tl["sx"], tl["tx"], p), lerp(tl["sy"], tl["ty"], p), lerp(tl["sz"], wave, p))
            ob.scale = (sc, sc, sc)
            ob.rotation_euler = Euler(((1.0 - p) * tl["spin"], (1.0 - p) * tl["spin"] * 0.7, 0.0), "XYZ")
        scene.frame_set(f)

    return scene, cam, set_frame


BUILDERS = {
    "title": setup_title,
    "messages": setup_messages,
    "skyline": setup_skyline,
    "clock": setup_clock,
    "swears": setup_swears,
    "casino-totals": setup_casino,
    "richest": setup_richest,
    "door": setup_door,
    "finale": setup_finale,
}


def encode_plate(frames_dir: Path, out_mp4: Path, n_frames: int, seamless_loop_from: int | None = None):
    if seamless_loop_from is None or n_frames <= seamless_loop_from:
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS),
            "-i", str(frames_dir / "%04d.png"),
            "-frames:v", str(n_frames),
            "-c:v", "libx264", "-preset", "medium", "-crf", "17",
            "-pix_fmt", "yuv420p", "-r", str(FPS), "-movflags", "+faststart", str(out_mp4),
        ], check=True)
        return
    loop_len = 100  # frames 200..299 (t = 8.0s..12.0s, exact 4s wave cycle)
    concat_txt = frames_dir / "concat.txt"
    lines = [f"file '{(frames_dir / f'{f:04d}.png').resolve()}'\nduration 0.04\n" for f in range(seamless_loop_from)]
    for f in range(seamless_loop_from, n_frames):
        lf = seamless_loop_from + ((f - seamless_loop_from) % loop_len)
        lines.append(f"file '{(frames_dir / f'{lf:04d}.png').resolve()}'\nduration 0.04\n")
    lines.append(f"file '{(frames_dir / f'{seamless_loop_from + ((n_frames - 1 - seamless_loop_from) % loop_len):04d}.png').resolve()}'\n")
    concat_txt.write_text("".join(lines))
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-fps_mode", "cfr", "-r", str(FPS), "-frames:v", str(n_frames),
        "-c:v", "libx264", "-preset", "medium", "-crf", "17",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_mp4),
    ], check=True)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--timeline", required=True)
    ap.add_argument("--floor", required=True)
    ap.add_argument("--assets", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--scene", default="all")
    args = ap.parse_args(argv)

    data = json.loads(Path(args.data).read_text())
    tl = json.loads(Path(args.timeline).read_text())
    scenes_by_id = {s["id"]: s for s in tl["scenes"]}
    targets = list(BUILDERS.keys()) if args.scene == "all" else [args.scene]

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    for sid in targets:
        if sid not in scenes_by_id:
            print(f"skipping {sid}: not in timeline.json", flush=True)
            continue
        s = scenes_by_id[sid]
        n_frames = round((s["start"] + s["dur"]) * FPS) - round(s["start"] * FPS)
        render_frames = min(n_frames, 300) if sid == "finale" else n_frames
        mp4_path = out_dir / f"{sid}.mp4"
        frames_dir = out_dir / "_frames" / sid
        frames_dir.mkdir(parents=True, exist_ok=True)

        t0 = time.time()
        print(f"[{sid}] building ({render_frames} rendered / {n_frames} total frames, {s['dur']:.2f}s)...", flush=True)
        scene, _cam, set_frame = BUILDERS[sid](data, args.floor, args.assets, n_frames)
        for f in range(render_frames):
            f_png = frames_dir / f"{f:04d}.png"
            if f_png.exists() and f_png.stat().st_size > 1000:
                continue
            set_frame(f)
            scene.render.filepath = str(f_png)
            bpy.ops.render.render(write_still=True)
            if (f + 1) % 25 == 0 or f == render_frames - 1:
                print(f"[{sid}] frame {f + 1}/{render_frames} ({time.time() - t0:.1f}s)", flush=True)
        encode_plate(frames_dir, mp4_path, n_frames, seamless_loop_from=200 if sid == "finale" else None)
        print(f"[{sid}] wrote {mp4_path} in {time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
