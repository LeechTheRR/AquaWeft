"""Scale-independent product lighting for a newly created Blender scene."""

import math
from itertools import product

import bpy
from mathutils import Vector


def _link(scene, data):
    obj = bpy.data.objects.new(data.name, data)
    scene.collection.objects.link(obj)
    return obj


def _floor(scene, center, scale):
    mesh = bpy.data.meshes.new("AquaWeft · 柔光台面")
    # Extend the stage past the top edge of the downward-facing camera.
    s = 18.0 * scale
    mesh.from_pydata([(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0)], [], [(0, 1, 2, 3)])
    obj = _link(scene, mesh)
    obj.location = center
    mat = bpy.data.materials.new(mesh.name)
    mat.diffuse_color = (0.64, 0.73, 0.79, 1.0)
    if mat.node_tree is None:
        mat.use_nodes = True
    surface = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    # Short-range occlusion anchors clear liquids whose transmitted shadows
    # otherwise nearly disappear against a brightly lit white surface.
    occlusion = mat.node_tree.nodes.new("ShaderNodeAmbientOcclusion")
    occlusion.label = "台面 · 接触暗部"
    occlusion.location = (surface.location.x - 260, surface.location.y)
    occlusion.inputs["Color"].default_value = mat.diffuse_color
    occlusion.inputs["Distance"].default_value = 0.18 * scale
    occlusion.samples = 4
    mat.node_tree.links.new(occlusion.outputs["Color"], surface.inputs["Base Color"])
    surface.inputs["Roughness"].default_value = 0.31
    mesh.materials.append(mat)


def _lighting(scene, center, scale, right, front):
    world = bpy.data.worlds.new("AquaWeft · 冷灰环境")
    scene.world = world
    if world.node_tree is None:
        world.use_nodes = True
    background = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    background.inputs["Color"].default_value = (0.095, 0.145, 0.225, 1.0)
    background.inputs["Strength"].default_value = 0.62

    # Solid angle and illuminance remain stable across imported units. The
    # rectangular sources give curved liquids long specular highlights.
    lights = (
        # Name, camera-relative offset, width, height, power at unit scale, linear color
        ("主光", (-1.18, 1.12, 1.85), 1.85, 1.15, 63, (1.0, 0.94, 0.84)),
        ("轮廓光", (0.05, -1.50, 0.98), 2.35, 0.32, 26, (0.78, 0.91, 1.0)),
        ("侧面灯带", (1.54, 0.12, 0.78), 0.36, 1.55, 9, (0.85, 0.94, 1.0)),
        ("顶光", (0.12, -0.18, 2.55), 1.40, 1.00, 22, (1.0, 1.0, 1.0)),
    )
    for name, (x, y, z), width, height, power, rgb in lights:
        lamp = bpy.data.lights.new("AquaWeft · " + name, type="AREA")
        lamp.shape = "RECTANGLE"
        lamp.size = width * scale
        lamp.size_y = height * scale
        lamp.energy = power * scale**2
        lamp.color = rgb
        obj = _link(scene, lamp)
        # Keep the strip reflection while preventing a bright transmitted
        # image of the lamp from filling the front of a clear droplet.
        if name in {"轮廓光", "顶光"}:
            if hasattr(obj, "visible_transmission"):
                obj.visible_transmission = False
            else:
                obj.cycles_visibility.transmission = False  # Blender 2.93
        offset = right * x + front * y + Vector((0, 0, z))
        obj.location = center + offset * scale
        obj.rotation_euler = (-offset).to_track_quat("-Z", "Y").to_euler()


def add_camera(scene, low, high, rotation, projection="PERSP"):
    """Fit the eight corners in camera space, retaining the supplied viewing angle."""
    lo, hi = Vector(low), Vector(high)
    center = (lo + hi) * 0.5
    scale = max(hi - lo)
    if not all(math.isfinite(c) for c in (*lo, *hi)) or scale <= 0 or min(hi - lo) < 0:
        raise ValueError("请检查对象的世界坐标包围盒")
    if projection not in {"PERSP", "ORTHO"}:
        raise ValueError("请选择透视或正交相机")
    to_local = rotation.inverted()
    corners = [to_local @ (Vector(v) - center) for v in product(*zip(lo, hi))]
    label = "透视相机" if projection == "PERSP" else "正交相机"
    camera = bpy.data.cameras.new("AquaWeft · " + label)
    camera.type = projection
    camera.lens = 50.0
    camera.sensor_width = 36.0
    camera.sensor_fit = "AUTO"
    camera.clip_start = max(0.00001, 0.001 * scale)
    margin = 1.13
    # Store a matching orthographic scale for manual changes in Camera Properties.
    r = scene.render
    aspect = r.resolution_x * r.pixel_aspect_x / (r.resolution_y * r.pixel_aspect_y)
    camera.ortho_scale = (
        2 * margin * max(max(abs(v.x) * max(1, 1 / aspect), abs(v.y) * max(1, aspect)) for v in corners)
    )
    if projection == "PERSP":
        # For a camera looking down local -Z, each corner has depth d - v.z.
        # Use Blender's actual field of view, including render and pixel aspect.
        edge = camera.view_frame(scene=scene)[0]
        tan_x, tan_y = abs(edge.x / edge.z), abs(edge.y / edge.z)
        distance = max(
            v.z + max(2 * camera.clip_start, margin * abs(v.x) / tan_x, margin * abs(v.y) / tan_y)
            for v in corners
        )
    else:
        distance = 5.0 * scale
    camera.clip_end = max(40.0 * scale, distance + 20.0 * scale)
    obj = _link(scene, camera)
    obj.location = center + rotation @ Vector((0, 0, distance))
    obj.rotation_euler = rotation.to_euler()
    scene.camera = obj
    return obj


def select_backend(prefs):
    """Choose an enabled Cycles GPU without changing the user's device checkboxes."""
    if prefs is None:
        return None
    try:
        current = prefs.compute_device_type
        supported = {item[0] for item in prefs.get_device_types(bpy.context)}
    except (AttributeError, TypeError, RuntimeError, OSError):
        return None

    auto = current in {"", "NONE"}
    candidates = ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI", "OPENCL") if auto else (current,)
    for backend in candidates:
        if backend not in supported:
            continue
        try:
            # Stored device entries can refer to graphics cards no longer present.
            devices = prefs.get_devices_for_type(backend)
            if any(d.type == backend and d.use for d in devices):
                if auto:
                    prefs.compute_device_type = backend
                return backend
        except (AttributeError, TypeError, RuntimeError, OSError) as exc:
            print(f"AquaWeft · {backend} 设备检测失败 · {exc}")
    return None


def _preferences():
    addon = bpy.context.preferences.addons.get("cycles")
    return addon.preferences if addon else None


def gpu_label():
    """Read the current settings without probing hardware during panel redraws."""
    prefs = _preferences()
    if not prefs or prefs.compute_device_type in {"", "NONE"}:
        return ""
    enabled = {d.type for d in prefs.devices if d.use}
    backend = prefs.compute_device_type
    if backend not in enabled:
        return ""
    name = {"OPTIX": "OptiX", "METAL": "Metal", "ONEAPI": "oneAPI", "OPENCL": "OpenCL"}.get(backend, backend)
    return f"Cycles · GPU 计算 · {name}" + (" + CPU" if "CPU" in enabled else "")


def set_cycles_gpu(scene):
    """Set the scene device explicitly so an unavailable GPU is visible as CPU."""
    if scene.render.engine != "CYCLES":
        scene.render.engine = "CYCLES"
    if select_backend(_preferences()):
        scene.cycles.device = "GPU"
        return gpu_label()
    scene.cycles.device = "CPU"
    return "未检测到已启用的 GPU，已使用 Cycles CPU"


def set_full_hd(scene):
    """Set the full output frame without touching the frame rate or render engine."""
    render = scene.render
    render.resolution_x = 1920
    render.resolution_y = 1080
    render.resolution_percentage = 100
    render.pixel_aspect_x = render.pixel_aspect_y = 1.0
    render.use_border = False


def setup(scene, low, high, projection="PERSP"):
    """Build the supplied studio scene and return its Cycles device status."""
    lo, hi = Vector(low), Vector(high)
    size = hi - lo
    if not all(math.isfinite(c) for c in (*lo, *hi)) or min(size) < 0 or max(size) <= 0:
        raise ValueError("请检查对象的世界坐标包围盒")
    center = (hi + lo) * 0.5
    scale = max(size)

    render = scene.render
    device_status = set_cycles_gpu(scene)
    set_full_hd(scene)
    render.film_transparent = False
    render.image_settings.file_format = "PNG"
    cycles = scene.cycles
    cycles.samples = 32
    cycles.use_adaptive_sampling = True
    cycles.adaptive_threshold = 0.03
    cycles.use_denoising = True
    cycles.denoiser = "OPENIMAGEDENOISE"
    cycles.max_bounces = 12
    cycles.diffuse_bounces = 3
    cycles.glossy_bounces = 5
    cycles.transmission_bounces = 10
    cycles.transparent_max_bounces = 12
    cycles.volume_bounces = 2
    cycles.sample_clamp_indirect = 8.0
    # AgX ships with Blender 4+. A custom OCIO configuration may omit either look.
    for transform, look in (("AgX", "AgX - Medium High Contrast"), ("Filmic", "Medium High Contrast")):
        try:
            scene.view_settings.view_transform = transform
        except (TypeError, ValueError):
            continue
        try:
            scene.view_settings.look = look
        except (TypeError, ValueError):
            pass
        break

    # Align the longer horizontal dimension predominantly with the image width.
    yaw = math.radians(18 if size.x >= size.y else 72)
    front = Vector((math.sin(yaw), -math.cos(yaw), 0))
    right = Vector((math.cos(yaw), math.sin(yaw), 0))
    elevation = math.radians(29 if size.z < 0.65 * scale else 22)
    eye = front * math.cos(elevation) + Vector((0, 0, math.sin(elevation)))
    rotation = (-eye).to_track_quat("-Z", "Y")
    add_camera(scene, lo, hi, rotation, projection)

    _floor(scene, Vector((center.x, center.y, lo.z - 0.002 * scale)), scale)
    _lighting(scene, center, scale, right, front)
    return device_status
