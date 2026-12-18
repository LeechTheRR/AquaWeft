"""Scene operations for AquaWeft."""

from pathlib import Path
import math
from datetime import datetime

import bpy
import numpy as np
from mathutils import Vector
from . import materials, surface, studio, playback as pb, sources


def target(context):
    obj = context.active_object
    if not obj or obj.aquaweft.role == "NONE":
        return None
    if obj.aquaweft.role == "ROOT":
        children = pb.tracks(context.scene, obj)
        return next(
            (o for o in children if o.aquaweft.role == "PARTICLES"), children[0] if children else None
        )
    return obj


def select(context, obj):
    for other in context.selected_objects:
        other.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj


def frame_view(context, obj):
    if not context.screen:
        return
    for area in context.screen.areas:
        if area.type != "VIEW_3D":
            continue
        space = area.spaces.active
        if space.region_3d.view_perspective == "CAMERA":
            continue
        # Use the source extents instead of forcing evaluation of a dense surface.
        low, high = bounds([obj], False)
        size = max(high - low)
        space.clip_start = min(space.clip_start, max(size * 0.005, 0.00001))
        space.region_3d.view_location = Vector((high + low) * 0.5)
        space.region_3d.view_distance = 2.25 * size
        break


def bounds(objects, motion):
    low, high = np.full(3, np.inf), np.full(3, -np.inf)
    for obj in objects:
        transform = np.array(obj.matrix_world)
        linear = transform[:3, :3]
        pad = max(obj.aquaweft.padding, obj.aquaweft.radius) if obj.aquaweft.role == "PARTICLES" else 0
        tr = pb.track_of(obj)
        indices = range(len(tr.names)) if motion else [obj.aquaweft.idx]
        seen = set()
        for index in indices:
            if tr.names[index] in seen:
                continue
            seen.add(tr.names[index])
            xyz, _, _ = pb.sample(tr, index, False)
            if len(xyz):
                # Transform the bounds instead of allocating world coordinates for every point.
                a, b = xyz.min(axis=0).astype(float), xyz.max(axis=0).astype(float)
                center = linear @ ((a + b) * 0.5) + transform[:3, 3]
                extent = np.abs(linear) @ ((b - a) * 0.5 + pad)
                low, high = np.minimum(low, center - extent), np.maximum(high, center + extent)
    if not np.all(np.isfinite(low)):
        raise ValueError("没有可取景的顶点")
    return low, high


def time_range(scene, root):
    children = pb.tracks(scene, root)
    length = max(pb.track_of(o).times[-1] for o in children)
    scene.frame_start = root.aquaweft.start
    scene.frame_end = root.aquaweft.start + math.ceil(length * pb.fps(scene) / root.aquaweft.speed - 1e-6)
    scene.frame_set(scene.frame_start)


def discard(objects):
    for ob in objects[::-1]:
        mesh = ob.data
        trees = [m.node_group for m in ob.modifiers if m.type == "NODES" and m.node_group]
        mats = list(mesh.materials) if mesh else []
        bpy.data.objects.remove(ob, do_unlink=True)
        if mesh and mesh.users == 0:
            bpy.data.meshes.remove(mesh)
        for tree in trees:
            if tree.users == 0 and tree.get("aquaweft_generated"):
                bpy.data.node_groups.remove(tree)
        for mat in mats:
            if mat and mat.users == 0 and mat.get("aw_fluid_preset"):
                bpy.data.materials.remove(mat)


def load(context, path):
    scene = context.scene
    opts = scene.aquaweft
    path = Path(bpy.path.abspath(str(path)))
    tracks, fps, notes = sources.discover(path, opts.fps, opts.single, opts.meshes, opts.gaps, opts.rig_fps)
    pb.static_data.cache_clear()
    objects = []
    label = path.name if path.is_dir() else path.parent.name
    collection = bpy.data.collections.new("AquaWeft · " + label)
    scene.collection.children.link(collection)
    try:
        root = bpy.data.objects.new("AW · " + label, None)
        objects.append(root)
        collection.objects.link(root)
        root.aquaweft.role = "ROOT"
        root.aquaweft.start = opts.start
        root.empty_display_size = 0.001
        for i, tr in enumerate(tracks):
            first = pb.sample(tr, 0)
            xyz, faces, attrs = first
            if not len(xyz):
                raise ValueError(f"{tr.names[0]} 首帧没有顶点")
            particle = not len(faces)
            title = "AW · " + ("流体" if particle else tr.folder.name)
            obj = bpy.data.objects.new(title, bpy.data.meshes.new(title))
            objects.append(obj)
            collection.objects.link(obj)
            obj.parent = root
            p = obj.aquaweft
            p.role = "PARTICLES" if particle else "MESH"
            pb.attach(obj, tr)
            pb.write(obj, first)
            p.loaded = str(tr.first())
            if particle:
                p.radius = sources.estimate_radius(xyz, attrs)
                p.mode, p.quality = opts.mode, opts.quality
                if len(xyz) > 100000 and p.mode == "SURFACE":
                    p.mode = "FAST"
                    notes.append("大规模缓存已启用轻预览，渲染仍为表面")
                surface.preset(p)
                extent = float(np.max(np.ptp(xyz, axis=0))) + 2 * p.influence
                surface.assign(obj, materials.make_material(opts.material, max(extent, 0.000001)))
                surface.rebuild(obj)
        primary = next((o for o in objects if o.aquaweft.role == "PARTICLES"), objects[1])
    except Exception:
        discard(objects)
        bpy.data.collections.remove(collection)
        raise
    scene.render.use_lock_interface = True
    if opts.sync_fps and max(len(tr.names) for tr in tracks) > 1:
        pb.set_fps(scene, fps)
        time_range(scene, root)
    else:
        pb.sync(scene)
    select(context, primary)
    frame_view(context, primary)
    message = f"已导入 {len(tracks)} 个对象 · {primary.aquaweft.samples} 帧 · {fps:g} fps"
    if notes:
        message += " · " + "，".join(dict.fromkeys(notes))
    if opts.quick:
        try:
            message += " · " + make_studio(context, primary)
        except Exception as exc:
            message += " · 摄影棚未创建 " + str(exc)
    return message


def make_studio(context, obj):
    src = context.scene
    root = pb.root_of(obj)
    if not root:
        raise ValueError("缺少缓存控制器")
    members = pb.tracks(src, root) if src.aquaweft.whole else [obj]
    for member in members:
        pb.refresh(src, member, True)
    low, high = bounds(members, src.aquaweft.motion)
    scene = bpy.data.scenes.new("AquaWeft · 摄影棚")
    duplicates = []
    try:
        device_status = studio.setup(scene, low, high, src.aquaweft.projection)
        scene.aquaweft.projection = src.aquaweft.projection
        scene.aquaweft.studio = True
        scene.aquaweft.material = src.aquaweft.material
        pb.set_fps(scene, pb.fps(src))
        scene.frame_start, scene.frame_end = src.frame_start, src.frame_end
        scene.render.use_lock_interface = True
        scene.render.use_overwrite = False
        folder = "AquaWeft_Renders/" + datetime.now().strftime("%Y%m%d_%H%M%S") + "/AW_"
        scene.render.filepath = "//" + folder if bpy.data.filepath else str(Path.home() / folder)
        base = root.copy()
        duplicates.append(base)
        scene.collection.objects.link(base)
        for member in members:
            copy = member.copy()
            duplicates.append(copy)
            copy.data = member.data.copy()
            copy.parent = base
            for mod in copy.modifiers:
                if mod.type == "NODES" and mod.node_group:
                    mod.node_group = mod.node_group.copy()
            for k, mat in enumerate(copy.data.materials):
                if mat:
                    copy.data.materials[k] = mat.copy()
            if len(copy.data.materials) and copy.data.materials[0]:
                surface.assign(copy, copy.data.materials[0])
            scene.collection.objects.link(copy)
            if member == obj:
                chosen = copy
        scene.frame_set(src.frame_current)
    except Exception:
        discard(duplicates)
        bpy.data.scenes.remove(scene)
        raise
    context.window.scene = scene
    context.view_layer.update()
    select(context, chosen)
    if context.screen:
        for area in context.screen.areas:
            if area.type == "VIEW_3D":
                view = area.spaces.active
                view.clip_start = min(view.clip_start, scene.camera.data.clip_start)
                view.region_3d.view_perspective = "CAMERA"
                view.region_3d.view_camera_zoom = 0
                view.shading.color_type = "MATERIAL"
                break
    return f"已切换到独立摄影棚 · {device_status} · F12 渲染"


def perspective_camera(context):
    """Leave the current studio and its old camera intact, changing only the active shot."""
    scene = context.scene
    previous = scene.camera
    if not scene.aquaweft.studio or not previous or previous.data.type != "ORTHO":
        raise ValueError("请在使用正交相机的 AquaWeft 摄影棚中操作")
    members = [o for o in pb.tracks(scene) if not o.hide_render]
    if not members:
        raise ValueError("没有参与渲染的缓存对象")
    for obj in members:
        pb.refresh(scene, obj)
    low, high = bounds(members, scene.aquaweft.motion)
    camera = studio.add_camera(scene, low, high, previous.matrix_world.to_quaternion())
    scene.aquaweft.projection = "PERSP"
    # Repoint views still looking through the previous scene camera.
    if context.screen:
        for area in context.screen.areas:
            if area.type == "VIEW_3D":
                view = area.spaces.active
                if view.camera == previous:
                    view.camera = camera
                view.clip_start = min(view.clip_start, camera.data.clip_start)
    return "已启用 50 mm 透视相机，原正交相机已保留"


def snapshot(context, obj):
    old = obj.aquaweft.mode
    try:
        obj.aquaweft.mode = "SURFACE"
        pb.refresh(context.scene, obj, True)
        context.view_layer.update()
        graph = context.evaluated_depsgraph_get()
        mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(graph), depsgraph=graph)
    finally:
        obj.aquaweft.mode = old
    if not mesh or not len(mesh.polygons):
        if mesh:
            bpy.data.meshes.remove(mesh)
        raise ValueError("当前等值面为空，请增大影响半径或减小体素")
    # Older volume nodes keep the material on the object rather than the output mesh.
    if not len(mesh.materials) and obj.active_material:
        mesh.materials.append(obj.active_material)
    frozen = bpy.data.objects.new(f"AW · 静态表面 {context.scene.frame_current}", mesh)
    context.scene.collection.objects.link(frozen)
    frozen.matrix_world = obj.matrix_world.copy()
    frozen.hide_render = True
    select(context, frozen)
    return "已生成独立网格，默认不参与渲染以免重叠"
