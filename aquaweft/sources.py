"""Resolve WanPhys and standalone cache layouts before changing the Blender scene."""

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re

import numpy as np

from .formats import read_frame

EXT = {".ply", ".obj", ".npy", ".npz"}
NUMBER = re.compile(r"^(.*?)(\d+)$")
FRAME_TOKEN = re.compile(r"\{(?:motion_frame|frame)(?::\d*d)?\}")


@dataclass
class Track:
    folder: Path
    names: list
    times: list
    model: Path = None
    expected: int = 0

    def first(self):
        return self.folder / self.names[0]


def files(folder):
    with os.scandir(folder) as entries:
        return [
            Path(f.path)
            for f in entries
            if f.is_file() and Path(f.name).suffix.lower() in EXT and f.name.lower() != "model.npz"
        ]


def group(path, single=False, gaps=False, pattern=None):
    if path.is_dir():
        items = files(path)
        if pattern:
            items = [f for f in items if pattern.fullmatch(f.name)]
        # The lightweight PLY sequence often sits beside raw solver dumps.
        if any(f.suffix.lower() == ".ply" for f in items):
            items = [f for f in items if f.suffix.lower() == ".ply"]
        if not items:
            raise ValueError(f"未找到支持的粒子或网格文件 · {path.name}")
        if len({(NUMBER.sub(r"\1#", f.stem), f.suffix.lower()) for f in items}) > 1:
            raise ValueError("目录内有多组文件，请改用文件入口，选择目标序列中的一帧")
        path = items[0]
    else:
        if not path.is_file() or path.suffix.lower() not in EXT:
            raise ValueError(f"无法读取 · {path.name}")
        if path.name.lower() == "model.npz":
            raise ValueError("model.npz 是粒子属性表，请选择清单或帧文件")
        if single or not NUMBER.match(path.stem):
            return [path.name], [0]
        items = files(path.parent)
    match = NUMBER.match(path.stem)
    if not match:
        return [path.name], [0]
    entries = []
    for other in items:
        m = NUMBER.match(other.stem)
        if m and m[1] == match[1] and other.suffix.lower() == path.suffix.lower():
            entries.append((int(m[2]), other.name))
    entries.sort()
    for (a, _), (b, _) in zip(entries, entries[1:]):
        if b == a:
            raise ValueError(f"帧号 {a} 重复")
        if not single and not gaps and b != a + 1:
            raise ValueError(f"缺少第 {a + 1} 帧。若为主动抽帧，请启用「允许跳号」")
    if single:
        return [entries[0][1]], [0]
    return [n for _, n in entries], [i - entries[0][0] for i, _ in entries]


def sequence(path, fps, single=False, gaps=False, pattern=None):
    names, numbers = group(path, single, gaps, pattern)
    folder = path if path.is_dir() else path.parent
    return Track(folder, names, [i / fps for i in numbers])


def safe(root, relative):
    # Accept Windows manifests on POSIX, keeping both absolute and escaping paths out.
    if not isinstance(relative, str) or not relative or PureWindowsPath(relative).anchor:
        raise ValueError("清单中的文件路径应为数据包内的相对路径")
    p = (root / relative.replace("\\", "/")).resolve()
    if not p.is_relative_to(root.resolve()):
        raise ValueError("清单中的文件超出了数据包目录")
    return p


def numeric(value, positive=True):
    try:
        v = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("无效的清单数值") from exc
    if not math.isfinite(v) or isinstance(value, bool) or (positive and v <= 0):
        raise ValueError("时间和计数必须有限，帧率与时间间隔应为正数")
    return v


def count(value):
    v = numeric(value, False)
    if not v.is_integer() or v < 0:
        raise ValueError("帧号或计数应为非负整数")
    return int(v)


def validate(track):
    if not track.names:
        raise ValueError("空序列")
    if (
        len(track.names) != len(track.times)
        or not all(isinstance(t, (int, float)) and math.isfinite(t) for t in track.times)
        or any(a >= b for a, b in zip(track.times, track.times[1:]))
    ):
        raise ValueError("每帧需对应一个严格递增的有效时间")
    # On Windows a single directory listing is much cheaper than stat'ing every frame.
    names = set(track.names)
    existing = None
    if len(names) > 32:
        with os.scandir(track.folder) as entries:
            existing = {os.path.normcase(f.name) for f in entries if f.is_file()}
    for file in names:
        if not isinstance(file, str) or Path(file).name != file or Path(file).suffix.lower() not in EXT:
            raise ValueError("无效帧文件名")
        found = (
            os.path.normcase(file) in existing if existing is not None else (track.folder / file).is_file()
        )
        if not found:
            raise FileNotFoundError(f"序列不完整 · {track.folder.name}/{file}")


def _recorded(root, rows, fps, expected, notes):
    if not all(isinstance(row, dict) and row.get("file") for row in rows):
        raise ValueError("清单中的每帧必须包含 file 路径")
    paths = [safe(root, r["file"]) for r in rows]
    if len({p.parent for p in paths}) != 1:
        raise ValueError("同一序列的帧文件应在同一目录内")
    if len(set(paths)) != len(paths):
        raise ValueError("清单中有重复的粒子帧文件")
    times = [
        numeric(r["sim_time_s"], False) if "sim_time_s" in r else count(r.get("frame", i)) / fps
        for i, r in enumerate(rows)
    ]
    track = Track(paths[0].parent, [p.name for p in paths], [t - times[0] for t in times])

    # A portable bundle may retain a previous particles/ beside its dated replacement.
    def matches(folder):
        first = folder / track.names[0]
        return first.is_file() and (not expected or len(read_frame(first)[0]) == expected)

    if not matches(track.folder):
        candidates = (safe(root, d.name) for d in root.glob("particles_*") if d.is_dir())
        alternatives = [
            d for d in candidates if matches(d) and all((d / name).is_file() for name in track.names)
        ]
        if len(alternatives) != 1:
            raise ValueError("首帧与清单不符，请检查缺失文件或粒子数")
        track.folder = alternatives[0]
        notes.append("按清单粒子数匹配到 " + track.folder.name)
    return track


def _legacy(root, info, fps, single, gaps):
    """Use the declared sequence, even when several prefixes share one folder."""
    for key in ("particle_ply_pattern", "frame_pattern"):
        if key not in info:
            continue
        path = safe(root, info[key])
        parts = FRAME_TOKEN.split(path.name)
        if len(parts) == 2 and path.parent.is_dir():
            pattern = re.compile(re.escape(parts[0]) + r"\d+" + re.escape(parts[1]), re.I)
            if any(pattern.fullmatch(f.name) for f in path.parent.iterdir()):
                return sequence(path.parent, fps, single, gaps, pattern)
    particles = root / "particles"
    if particles.is_dir() and files(particles):
        return sequence(particles, fps, single, gaps)
    if not root.is_dir() or files(root):
        return sequence(root, fps, single, gaps)
    return None


def _model(track, root, info, notes):
    if info.get("model"):
        model = safe(root, info["model"])
        if model.suffix.lower() != ".npz":
            raise ValueError("粒子模型属性应为 NPZ 文件")
        if not model.is_file():
            notes.append("未找到清单中的粒子属性表 " + model.name)
    else:
        model = track.folder / "model.npz"
        if not model.is_file():
            if root.is_dir() and root != track.folder:
                model = root / "model.npz"
            elif track.folder.name.lower().startswith("particles"):
                model = track.folder.parent / "model.npz"
    return model if model.is_file() else None


def _mesh_folders(root, info):
    folder = root / "meshes"
    if not folder.is_dir():
        return []
    objects = info.get("mesh_objects", [])
    if not isinstance(objects, list) or not all(isinstance(r, dict) for r in objects):
        raise ValueError("清单网格列表无效")
    folders = [safe(folder, r["directory"]) for r in objects if r.get("directory")]
    if not folders:
        folders = sorted(d for d in folder.iterdir() if d.is_dir() and files(d))
        if not folders and files(folder):
            folders = [folder]
    return folders


def _align(rig, primary, rows, fps, mesh_fps, notes):
    if len(rig.names) == 1:
        return
    trajectory = rows and all("trajectory_time_s" in r for r in rows)
    if trajectory and (mesh_fps or len(rig.names) != len(primary.names)):
        # Independent motion samples. Hold the final pose when the trajectory ends.
        hz = mesh_fps or fps
        motion = [numeric(r["trajectory_time_s"], False) for r in rows]
        if min(motion) < -1e-6:
            raise ValueError("轨迹时刻无效")
        lookup = {round(t * fps): name for name, t in zip(rig.names, rig.times)}
        last = max(lookup)
        rig.names = [lookup.get(min(last, math.floor(t * hz + 0.5))) for t in motion]
        if None in rig.names:
            raise ValueError("网格轨迹缺少对应的运动帧")
        note = f"按轨迹时间匹配网格 · {hz:g} fps"
        if note not in notes:
            notes.append(note)
    elif len(rig.names) != len(primary.names) or (
        not rows and (_first_number(rig) != _first_number(primary) or rig.times != primary.times)
    ):
        raise ValueError("网格与粒子帧号不匹配且无轨迹时间，请分开导入")
    rig.times = list(primary.times)


def _first_number(track):
    match = NUMBER.match(track.first().stem)
    return int(match[2]) if match else None


def discover(path, fps, single=False, meshes=True, gaps=False, mesh_fps=0):
    """Return tracks timed in seconds from the first stored sample, nominal FPS and notes."""
    path = Path(path).resolve()
    notes = []
    if path.is_file() and path.suffix.lower() == ".json":
        manifest = path
    elif path.is_dir():
        data = path / "data"
        if not (path / "manifest.json").is_file() and (
            (data / "manifest.json").is_file() or (data / "particles").is_dir()
        ):
            path = data
        manifest = path / "manifest.json"
    else:
        manifest = None
    if manifest and manifest.is_file():
        info = json.loads(manifest.read_text(encoding="utf-8-sig"))
        path = manifest.parent
    else:
        info = {}
    if not isinstance(info, dict):
        raise ValueError("请选择有效的粒子与网格序列清单")
    if info.get("completed") is False:
        raise ValueError("源导出未完成，请检查清单或直接选择有效的序列文件")
    # Legacy dumps track motion_time, not the solver's substep clock.
    if "frame_dt_s" in info:
        fps = numeric(1 / numeric(info["frame_dt_s"]))
    else:
        fps = numeric(info.get("export_fps", info.get("motion_fps", fps)))
    if mesh_fps:
        mesh_fps = numeric(mesh_fps)
    rows = info.get("frames", [])
    if not isinstance(rows, list) or ("frames" in info and not rows):
        raise ValueError("清单中的帧记录为空或格式无效")
    expected = count(info.get("particle_count", 0))
    if rows:
        primary = _recorded(path, rows, fps, expected, notes)
        if (
            not any(k in info for k in ("frame_dt_s", "export_fps", "motion_fps"))
            and len(rows) > 1
            and all("sim_time_s" in r for r in rows)
        ):
            fps = numeric(1 / numeric(primary.times[1]))
    else:
        primary = _legacy(path, info, fps, single, gaps)
    tracks = []
    for key in ("frame_count", "exported_frame_count"):
        if key in info and (not single or rows) and (not primary or count(info[key]) != len(primary.names)):
            raise ValueError("粒子序列与清单帧数不一致")
    if primary:
        if (
            not rows
            and "first_exportable_frame" in info
            and _first_number(primary) != count(info["first_exportable_frame"])
        ):
            raise ValueError("粒子序列起始帧与清单不符")
        primary.expected = expected
        primary.model = _model(primary, path, info, notes)
        tracks.append(primary)
    if meshes and path.is_dir():
        for folder in _mesh_folders(path, info):
            rig = sequence(folder, fps, single and not rows, gaps)
            if primary:
                _align(rig, primary, rows, fps, mesh_fps, notes)
            tracks.append(rig)
    if not tracks:
        raise ValueError("找不到可导入的数据，请选择清单或序列文件")
    for tr in tracks:
        if single:
            tr.names, tr.times = tr.names[:1], [0.0]
        validate(tr)
    return tracks, fps, notes


def estimate_radius(points, attrs):
    radius = attrs.get("radius", attrs.get("particle_radius"))
    if radius is not None:
        radius = np.asarray(radius)
        ok = radius[np.isfinite(radius) & (radius > 0)]
        if len(ok):
            return float(np.median(ok))
    if len(points) < 2:
        return 0.001
    try:
        from mathutils.kdtree import KDTree
    except ImportError:
        KDTree = None
    if KDTree and len(points) < 300000:
        tree = KDTree(len(points))
        for i, p in enumerate(points):
            tree.insert(p, i)
        tree.balance()
        pick = np.linspace(0, len(points) - 1, min(384, len(points)), dtype=int)
        distances = [row[2] for i in pick for row in tree.find_n(points[i], 2)[1:] if row[2] > 0]
    else:
        # Outside Blender or for huge clouds, bound the probe count and temporary memory.
        points = np.asarray(points)
        distances = []
        for i in np.linspace(0, len(points) - 1, min(32, len(points)), dtype=int):
            nearest = math.inf
            for j in range(0, len(points), 100000):
                v = points[j : j + 100000] - points[i]
                d = np.einsum("ij,ij->i", v, v)
                pos = d[d > 0]
                if len(pos):
                    nearest = min(nearest, float(pos.min()))
            if math.isfinite(nearest):
                distances.append(math.sqrt(nearest))
    return float(np.median(distances)) * 0.5 if distances else 0.001
