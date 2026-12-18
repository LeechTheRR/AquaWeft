"""Read one frame without bpy, optional wheels, or a Python pickle loader."""

import os
from pathlib import Path
from zipfile import BadZipFile

import numpy as np


_TYPES = {
    "char": "i1",
    "uchar": "u1",
    "short": "i2",
    "ushort": "u2",
    "int": "i4",
    "uint": "u4",
    "float": "f4",
    "double": "f8",
    "int8": "i1",
    "uint8": "u1",
    "int16": "i2",
    "uint16": "u2",
    "int32": "i4",
    "uint32": "u4",
    "int64": "i8",
    "uint64": "u8",
    "float32": "f4",
    "float64": "f8",
}
_ENCODINGS = {"ascii": "=", "binary_little_endian": "<", "binary_big_endian": ">"}
_FACE_KEYS = ("vertex_indices", "vertex_index")
_POSITION_KEYS = ("positions", "points", "vertices", "particle_q", "xyz", "verts", "arr_0")
_VELOCITY_KEYS = ("velocities", "velocity", "particle_qd", "vel")
_MESH_KEYS = ("faces", "triangles", "polygons", "indices")
_INTEGER_LIMIT = np.iinfo(np.int32).max


def _ply_header(f):
    if f.readline(16).strip() != b"ply":
        raise ValueError("文件头缺少 ply 标记")
    order = None
    elements = {}
    while f.tell() < 1024 * 1024:
        line = f.readline(65536)
        if not line:
            break
        fields = line.split()
        if not fields or fields[0] in (b"comment", b"obj_info"):
            continue
        tag, *args = [item.decode("ascii") for item in fields]
        if tag == "format":
            if len(args) != 2 or args[1] != "1.0" or order is not None:
                raise ValueError("PLY 格式声明无效")
            order = _ENCODINGS[args[0]]
        elif tag == "element" and order and len(args) == 2:
            name, n = args[0], int(args[1])
            if name in elements or n < 0 or n > _INTEGER_LIMIT:
                raise ValueError("PLY 元素重复或数量超出范围")
            props = {}
            elements[name] = (n, props)
        elif tag == "property" and elements:
            count = None
            if len(args) == 4 and args[0] == "list":
                count = np.dtype(order + _TYPES[args[1]])
                if count.kind not in "iu":
                    raise ValueError("PLY 列表长度必须为整数")
                args = args[2:]
            if len(args) != 2 or args[1] in props:
                raise ValueError("PLY 属性重复或无效")
            props[args[1]] = (np.dtype(order + _TYPES[args[0]]), count)
        elif tag == "end_header":
            if "vertex" not in elements:
                raise ValueError("找不到 PLY 顶点")
            vertex = elements["vertex"][1]
            if not all(key in vertex and vertex[key][1] is None for key in "xyz"):
                raise ValueError("顶点需要 x、y、z 三个坐标")
            return order == "=", elements
        else:
            raise ValueError("无法识别的 PLY 声明 " + tag)
    raise ValueError("PLY 文件头过长或不完整")


def _read_bytes(f, size):
    data = f.read(size)
    if len(data) != size:
        raise ValueError("PLY 数据意外结束")
    return data


def _integer(token, dtype):
    n = int(token)
    info = np.iinfo(dtype)
    if not info.min <= n <= info.max:
        raise ValueError("PLY 整数超出声明范围")
    return n


def _records(f, ascii_mode, props, index_key, total_size):
    """Read a heterogeneous list record, retaining scalar values and face indices."""
    tokens = f.readline().split() if ascii_mode else None
    cursor = 0
    values, face = {}, None
    for key, (dtype, count_type) in props.items():
        if count_type is not None:
            if ascii_mode:
                n = _integer(tokens[cursor], count_type)
                cursor += 1
                if n < 0 or n > len(tokens) - cursor:
                    raise ValueError("PLY 列表长度与数据不符")
                if key == index_key:
                    face = tuple(_integer(item, dtype) for item in tokens[cursor : cursor + n])
                cursor += n
            else:
                n = int(np.frombuffer(_read_bytes(f, count_type.itemsize), count_type)[0])
                if n < 0 or n * dtype.itemsize > total_size - f.tell():
                    raise ValueError("PLY 列表长度与数据不符")
                raw = _read_bytes(f, n * dtype.itemsize)
                if key == index_key:
                    face = tuple(np.frombuffer(raw, dtype).tolist())
        elif ascii_mode:
            value = tokens[cursor]
            values[key] = _integer(value, dtype) if dtype.kind in "iu" else float(value)
            cursor += 1
        else:
            values[key] = np.frombuffer(_read_bytes(f, dtype.itemsize), dtype)[0]
    if ascii_mode and cursor != len(tokens):
        raise ValueError("PLY 行的列数与声明不符")
    return values, face


def _fixed_faces(f, n, props, key, total_size):
    """One read for common triangle/quad soups. Restore the cursor for mixed polygons."""
    dtype, count_type = props[key]
    start = f.tell()
    width = int(np.frombuffer(_read_bytes(f, count_type.itemsize), count_type)[0])
    f.seek(start)
    if width not in (3, 4):
        return None
    layout = np.dtype([("n", count_type), ("v", dtype, (width,))])
    if n * layout.itemsize > total_size - start:
        return None
    rows = np.fromfile(f, layout, n)
    if len(rows) == n and np.all(rows["n"] == width):
        return rows["v"]
    f.seek(start)
    return None


def _ply(f):
    ascii_mode, elements = _ply_header(f)
    total_size = os.fstat(f.fileno()).st_size
    columns, faces = {}, []
    for name, (n, props) in elements.items():
        min_bytes = sum((count or dt).itemsize for dt, count in props.values())
        if ascii_mode:
            min_bytes = len(props)
        if n and (not props or n * min_bytes > total_size - f.tell()):
            raise ValueError("PLY 元素数量与文件大小不符")
        scalars = [(k, dt) for k, (dt, count) in props.items() if count is None]
        index_key = None
        if name == "face" and n:
            index_key = next((k for k in _FACE_KEYS if k in props), None)
            if not index_key or props[index_key][1] is None or props[index_key][0].kind not in "iu":
                raise ValueError("多边形需要整数型 vertex_indices 列表")
            if not ascii_mode and len(props) == 1:
                array = _fixed_faces(f, n, props, index_key, total_size)
                if array is not None:
                    faces = array
                    continue
        if not ascii_mode and len(scalars) == len(props):
            rows = np.fromfile(f, np.dtype(scalars), n)
            if len(rows) != n:
                raise ValueError("PLY 顶点数据不完整")
            if name == "vertex":
                columns = {key: rows[key] for key, _ in scalars}
            continue
        if name == "vertex":
            columns = {key: np.empty(n, dtype=dt) for key, dt in scalars}
        for i in range(n):
            values, face = _records(f, ascii_mode, props, index_key, total_size)
            if name == "vertex":
                for key, col in columns.items():
                    col[i] = values[key]
            if face is not None:
                faces.append(face)
    xyz = np.column_stack([columns.pop(k) for k in "xyz"])
    return xyz, faces, columns


def _obj(f):
    points, faces, rgb = [], [], []
    for line_number, raw in enumerate(f, 1):
        words = raw.partition(b"#")[0].split()
        if not words:
            continue
        tag = words[0]
        if tag == b"v":
            if len(words) < 4:
                raise ValueError(f"OBJ 第 {line_number} 行缺少顶点坐标")
            points.append(tuple(map(float, words[1:4])))
            if len(words) == 7:
                rgb.append(tuple(map(float, words[4:7])))
        elif tag == b"f":
            face = []
            for item in words[1:]:
                v = int(item.partition(b"/")[0])
                if v == 0:
                    raise ValueError(f"OBJ 第 {line_number} 行不能使用索引 0")
                face.append(v - 1 if v > 0 else len(points) + v)
            faces.append(tuple(face))
    if not points:
        raise ValueError("OBJ 中没有顶点")
    attrs = {}
    if len(rgb) == len(points):
        attrs = dict(zip(("red", "green", "blue"), np.asarray(rgb, dtype=np.float32).T))
    return np.asarray(points, dtype=np.float32), faces, attrs


def _attr_columns(arrays, n):
    attrs = {}
    for key in arrays.files:
        if key in _POSITION_KEYS or key in _MESH_KEYS:
            continue
        arr = arrays[key]
        if arr.dtype.kind not in "fiu":
            continue
        if key in _VELOCITY_KEYS and arr.shape == (n, 3):
            attrs.update(zip(("vx", "vy", "vz"), arr.T))
        elif arr.shape == (n,):
            attrs[key] = arr
    if "particle_radius" in attrs:
        attrs.setdefault("radius", attrs.pop("particle_radius"))
    return attrs


def _npz(path):
    with np.load(path, allow_pickle=False) as arrays:
        position_key = next((key for key in _POSITION_KEYS if key in arrays.files), None)
        if position_key is None:
            raise ValueError("NPZ 需要 positions 或 particle_q 坐标数组，模型属性表不能当作一帧")
        xyz = arrays[position_key]
        faces = next((arrays[key] for key in _MESH_KEYS if key in arrays.files), [])
        return xyz, faces, _attr_columns(arrays, len(xyz))


def _validate_faces(faces, n):
    if not len(faces):
        return []
    if isinstance(faces, list):
        if any(len(row) != len(faces[0]) for row in faces):
            for row in faces:
                if len(row) < 3 or min(row) < 0 or max(row) >= n or len(set(row)) != len(row):
                    raise ValueError("网格含退化多边形或越界索引")
            return faces
        faces = np.asarray(faces)
    if faces.dtype.kind not in "iu" or faces.ndim != 2 or faces.shape[1] < 3:
        raise ValueError("网格面必须是至少包含三个整数索引的多边形")
    if faces.min() < 0 or faces.max() >= n:
        raise ValueError("网格面索引超出顶点范围")
    contiguous = np.ascontiguousarray(faces, dtype=np.int32)
    ordered = np.sort(contiguous, axis=1)
    degenerate = np.any(ordered[:, 1:] == ordered[:, :-1], axis=1)
    if np.any(degenerate):
        # Some FR3 triangle exports have a few zero-area faces. Keep every
        # original vertex and drop only triangles with repeated indices.
        if contiguous.shape[1] != 3 or np.all(degenerate):
            raise ValueError("网格面存在重复顶点")
        contiguous = contiguous[~degenerate]
    return contiguous


def _attrs(columns):
    result = {}
    for key, a in columns.items():
        if a.dtype.kind == "f" and not np.isfinite(a).all():
            raise ValueError(f"属性 {key} 中存在非有限值")
        result[key] = np.ascontiguousarray(a, dtype=a.dtype.newbyteorder("="))
    return result


def read_model(path, count):
    """Read optional per-particle model data only if it matches this particle count."""
    path = Path(path)
    if not path.is_file():
        return {}
    try:
        with np.load(path, allow_pickle=False) as arrays:
            for k in ("particle_id", "particle_radius", "radius", "droplet_id"):
                if k in arrays.files and arrays[k].shape != (count,):
                    return {}
            return _attrs(_attr_columns(arrays, count))
    except (BadZipFile, OSError, EOFError, ValueError, TypeError, KeyError):
        return {}


def read_frame(path):
    """Return float32 world-space XYZ, zero-based polygons, and per-vertex scalar arrays.

    Homogeneous polygon sets use an int32 matrix. Use len(faces) to test for a mesh.
    Preserves source units, orientation, ordering, and numeric particle IDs.
    """
    path = Path(path)
    suffix = path.suffix.lower()
    try:
        if suffix in (".ply", ".obj"):
            with path.open("rb") as f:
                xyz, faces, columns = _ply(f) if suffix == ".ply" else _obj(f)
        elif suffix == ".npz":
            xyz, faces, columns = _npz(path)
        elif suffix == ".npy":
            xyz, faces, columns = np.load(path, allow_pickle=False), [], {}
        else:
            raise ValueError("仅支持 PLY、OBJ、NPY 和 NPZ")
        if xyz.ndim != 2 or xyz.shape[1] != 3 or xyz.dtype.kind not in "fiu" or len(xyz) > _INTEGER_LIMIT:
            raise ValueError("顶点坐标需要 N×3 实数数组")
        xyz = np.ascontiguousarray(xyz, dtype=np.float32)
        if not np.isfinite(xyz).all():
            raise ValueError("顶点坐标中存在非有限值")
        return xyz, _validate_faces(faces, len(xyz)), _attrs(columns)
    except (BadZipFile, EOFError, IndexError, KeyError, OverflowError, TypeError, ValueError) as error:
        raise ValueError(f"{path.name} 读取失败，{error}") from error
