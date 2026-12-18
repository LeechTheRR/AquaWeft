"""Stream cache samples, leaving other Blender objects and their handlers untouched."""

from bisect import bisect_left
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path

import bpy
from bpy.app.handlers import persistent
import numpy as np

from . import legacy
from .formats import read_frame, read_model
from .sources import Track, validate


def fps(scene):
    return scene.render.fps / scene.render.fps_base


def set_fps(scene, value):
    nominal = max(1, min(32767, round(value)))
    scene.render.fps = nominal
    scene.render.fps_base = nominal / value


def stored(path):
    return bpy.path.relpath(str(path)) if bpy.data.filepath else str(path)


def cache_path(obj):
    return Path(bpy.path.abspath(obj.aquaweft.folder, library=obj.library))


def attach(obj, track):
    obj.aquaweft.folder = stored(track.folder)
    obj.aquaweft.samples = len(track.names)
    obj.aquaweft.expected = track.expected
    if track.model:
        obj.aquaweft.model = Path(os.path.relpath(track.model, track.folder)).as_posix()
    obj["aw_sequence"] = json.dumps([track.names, track.times], separators=(",", ":"), ensure_ascii=False)


@lru_cache(maxsize=128)
def sequence(encoded):
    names, times = json.loads(encoded)
    if not times or len(names) != len(times):
        raise ValueError("序列记录损坏，请重新导入")
    return names, times


def track_of(obj):
    names, times = sequence(obj["aw_sequence"])
    folder = cache_path(obj)
    return Track(
        folder,
        names,
        times,
        folder / obj.aquaweft.model.replace("\\", "/") if obj.aquaweft.model else None,
        obj.aquaweft.expected,
    )


def root_of(obj):
    if not obj or obj.aquaweft.role == "NONE":
        return None
    if obj.aquaweft.role == "ROOT":
        return obj
    if obj.parent and obj.parent.aquaweft.role == "ROOT":
        return obj.parent
    return None


def tracks(scene, root=None):
    return [
        o
        for o in scene.objects
        if o.type == "MESH"
        and o.aquaweft.role in {"PARTICLES", "MESH"}
        and (root is None or o.parent == root)
    ]


def index_at(scene, obj, times):
    root = root_of(obj)
    if root is None:
        raise ValueError("缓存控制器已丢失，请恢复父子关系")
    seconds = (
        (scene.frame_current + scene.frame_subframe - root.aquaweft.start) * root.aquaweft.speed / fps(scene)
    )
    i = bisect_left(times, seconds)
    if i == len(times) or (i and seconds - times[i - 1] < times[i] - seconds - 1.0e-10):
        i -= 1
    return i


@lru_cache(maxsize=16)
def static_data(path, count):
    return read_model(path, count)


def sample(track, i, include_attrs=True):
    name = track.names[i]
    if Path(name).name != name:
        raise ValueError("无效帧文件名")
    xyz, faces, attrs = read_frame(track.folder / name)
    if track.expected and len(xyz) != track.expected:
        raise ValueError(f"{name} 与清单中的粒子数不符")
    if include_attrs and track.model and len(xyz):
        model = static_data(str(track.model), len(xyz))
        if (
            "particle_id" in model
            and "particle_id" in attrs
            and not np.array_equal(model["particle_id"], attrs["particle_id"])
        ):
            model = {}
        attrs = {**model, **attrs}
    return xyz, faces, attrs


def put(mesh, name, kind, field, values):
    column = mesh.attributes.get(name)
    if column and (column.domain != "POINT" or column.data_type != kind):
        mesh.attributes.remove(column)
        column = None
    if not column:
        column = mesh.attributes.new(name, kind, "POINT")
    dtype = np.int32 if kind == "INT" else np.float32
    column.data.foreach_set(field, np.ascontiguousarray(values, dtype=dtype).ravel())


def write(obj, sample_data):
    xyz, faces, attrs = sample_data
    mesh = obj.data
    if len(xyz) and bool(len(faces)) != (obj.aquaweft.role == "MESH"):
        raise ValueError("序列中的粒子和网格类型不一致")
    sig = ""
    if len(faces):
        raw = faces if isinstance(faces, np.ndarray) else repr(faces).encode()
        sig = hashlib.blake2s(raw, digest_size=12).hexdigest()
    if len(mesh.vertices) != len(xyz) or mesh.get("aw_faces", "") != sig:
        if mesh.shape_keys:
            raise ValueError("拓扑发生变化，无法写入带形态键的网格")
        mesh.clear_geometry()
        if len(faces):
            mesh.from_pydata(xyz.tolist(), [], faces.tolist() if isinstance(faces, np.ndarray) else faces)
        else:
            mesh.vertices.add(len(xyz))
        mesh["aw_faces"] = sig
    written = []
    if len(xyz):
        mesh.vertices.foreach_set("co", xyz.ravel())
        for key, values in attrs.items():
            if (
                key in {"vx", "vy", "vz", "velocity", "position", "id", "normal", "material_index"}
                or key.startswith(".")
                or len(key.encode()) > 62
            ):
                continue
            if values.dtype.kind in "iu":
                if values.min() < -2147483648 or values.max() > 2147483647:
                    raise ValueError(f"属性 {key} 超出了 Blender 32 位整型范围")
                kind = "INT"
            else:
                kind = "FLOAT"
            put(mesh, key, kind, "value", values)
            written.append(key)
        if all(k in attrs for k in ("vx", "vy", "vz")):
            v = np.column_stack((attrs["vx"], attrs["vy"], attrs["vz"]))
            put(mesh, "velocity", "FLOAT_VECTOR", "vector", v)
            written.append("velocity")
    for key in json.loads(mesh.get("aw_fields", "[]")):
        if key not in written and mesh.attributes.get(key):
            mesh.attributes.remove(mesh.attributes[key])
    mesh["aw_fields"] = json.dumps(written)
    mesh.update()


def refresh(scene, obj, force=False):
    if obj.mode != "OBJECT":
        raise ValueError("请退出编辑或雕刻模式后重载")
    tr = track_of(obj)
    idx = index_at(scene, obj, tr.times)
    target = str(tr.folder / tr.names[idx])
    if force or obj.aquaweft.error or obj.aquaweft.loaded != target:
        write(obj, sample(tr, idx))
        obj.aquaweft.loaded = target
        obj.aquaweft.error = ""
    if obj.aquaweft.idx != idx:
        obj.aquaweft.idx = idx


def preflight(scene, full=False):
    static_data.cache_clear()
    for obj in tracks(scene):
        try:
            tr = track_of(obj)
            validate(tr)
            if tr.model and not tr.model.is_file():
                raise ValueError("找不到模型属性文件 " + tr.model.name)
            if full:
                for i, name in enumerate(tr.names):
                    xyz, faces, _ = sample(tr, i, False)
                    if len(xyz) and bool(len(faces)) != (obj.aquaweft.role == "MESH"):
                        raise ValueError(f"{name} 与首帧类型不同")
            refresh(scene, obj, True)
        except Exception as exc:
            obj.aquaweft.error = str(exc)
            raise ValueError(f"{obj.name} · {exc}") from exc


def sync(scene, force=False):
    for obj in tracks(scene):
        if obj.library or obj.data.library:
            continue
        try:
            refresh(scene, obj, force)
        except Exception as exc:
            msg = str(exc)
            if obj.aquaweft.error != msg:
                print(f"AquaWeft · {obj.name} · {msg}")
                obj.aquaweft.error = msg


@persistent
def frame_change(scene, *args):
    sync(scene)


@persistent
def on_load(*args):
    sequence.cache_clear()
    static_data.cache_clear()
    for scene in bpy.data.scenes:
        legacy.restore(scene)
        if tracks(scene):
            scene.render.use_lock_interface = True
            sync(scene, True)


def handlers(enable):
    for target, fn in [
        (bpy.app.handlers.frame_change_pre, frame_change),
        (bpy.app.handlers.load_post, on_load),
    ]:
        for old in list(target):
            if (getattr(old, "__module__", ""), getattr(old, "__name__", "")) == (fn.__module__, fn.__name__):
                target.remove(old)
        if enable:
            target.append(fn)
    sequence.cache_clear()
    static_data.cache_clear()
