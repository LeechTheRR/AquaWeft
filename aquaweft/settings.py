import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from . import surface
from .materials import PRESETS


def switch_mode(self, context):
    if self.role == "PARTICLES":
        surface.visibility(self.id_data)


# Keep the enum strings alive as long as RNA can query them.
_preview = None
_items = [(*row, 0, i) for i, row in enumerate(PRESETS)]


def gallery(enable):
    global _preview
    import bpy.utils.previews
    from pathlib import Path

    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None
    _items[:] = [(*row, 0, i) for i, row in enumerate(PRESETS)]
    if enable and not bpy.app.background:
        _preview = bpy.utils.previews.new()
        folder = Path(__file__).parent / "icons"
        for i, row in enumerate(PRESETS):
            path = folder / (row[0] + ".png")
            if path.is_file():
                icon = _preview.load(row[0], str(path), "IMAGE")
                _items[i] = (*row, icon.icon_id, i)


def items(self, context):
    return _items


class AQUAWEFT_Options(bpy.types.PropertyGroup):
    fps: FloatProperty(
        name="源帧率", default=24, min=0.01, max=10000, description="无清单时间信息时，每秒的帧号增量"
    )
    rig_fps: FloatProperty(
        name="独立网格帧率", default=0, min=0, description="有轨迹时间时使用，0 表示自动匹配"
    )
    start: IntProperty(name="起始帧", default=1, min=0, max=1048574)
    sync_fps: BoolProperty(
        name="同步场景帧率与范围", default=True, description="多帧导入时更新当前场景的帧率、起止帧和当前帧"
    )
    single: BoolProperty(
        name="仅导入一帧", default=False, description="选择文件时读取指定帧，选择清单或目录时读取首帧"
    )
    meshes: BoolProperty(
        name="包含配套网格", default=True, description="导入数据包内 meshes 文件夹中的网格序列"
    )
    gaps: BoolProperty(
        name="允许跳号", default=False, description="直接导入时保留原帧号的时间间隔，用最近帧填补"
    )
    quality: EnumProperty(name="精度", items=surface.QUALITY, default="NORMAL")
    mode: EnumProperty(name="显示", items=surface.MODES, default="SURFACE")
    material: EnumProperty(name="材质", items=items, default=0)
    quick: BoolProperty(
        name="导入后直接创建摄影棚", default=False, description="另建带灯光与相机的场景，默认聚焦首个流体对象"
    )
    advanced: BoolProperty(name="导入选项", default=False)
    whole: BoolProperty(
        name="包含同组网格", default=False, description="同时展示同组粒子和网格，关闭时只为目标对象布光"
    )
    motion: BoolProperty(
        name="按动画范围取景",
        default=True,
        description="扫描缓存的所有帧，计算全程固定的取景框，长序列需要等待",
    )
    projection: EnumProperty(
        name="新建相机",
        items=(
            ("PERSP", "透视", "50 mm 透视镜头，自动计算取景距离"),
            ("ORTHO", "正交", "平行投影，适合比较物体尺寸"),
        ),
        default="PERSP",
        description="用于下一次创建摄影棚，不改变现有相机",
    )
    studio: BoolProperty(default=False)


class AQUAWEFT_Clip(bpy.types.PropertyGroup):
    role: EnumProperty(items=[(v, v, "") for v in ("NONE", "ROOT", "PARTICLES", "MESH")])
    folder: StringProperty(
        name="缓存目录",
        subtype="DIR_PATH",
        options=(
            {"PATH_SUPPORTS_BLEND_RELATIVE"}
            if "is_path_supports_blend_relative" in bpy.types.StringProperty.bl_rna.properties
            else set()
        ),
        description="改为该对象的实际帧目录后点击重载",
    )
    model: StringProperty()
    idx: IntProperty()
    samples: IntProperty()
    expected: IntProperty()
    loaded: StringProperty(options={"SKIP_SAVE"})
    error: StringProperty(options={"SKIP_SAVE"})
    start: IntProperty(name="起始帧", default=1, min=0, max=1048574)
    speed: FloatProperty(name="播放倍率", default=1, min=0.001, soft_max=4)
    mode: EnumProperty(name="显示", items=surface.MODES, default="SURFACE", update=switch_mode)
    quality: EnumProperty(name="精度", items=surface.QUALITY, default="NORMAL")
    method: EnumProperty(name="算法", items=surface.METHODS)
    applied: StringProperty()
    radius: FloatProperty(
        name="粒子半径",
        precision=6,
        default=0.001,
        min=1e-8,
        description="原始坐标单位，推荐参数以两倍半径作为间距",
    )
    influence: FloatProperty(
        name="影响半径", precision=6, min=1e-8, description="增大会连接相邻液滴，也会增大表面体积"
    )
    voxel: FloatProperty(name="体素大小", precision=6, min=1e-8, description="越小细节越多，占用的内存越大")
    padding: FloatProperty()
    threshold: FloatProperty(name="密度阈值", default=0.1, min=0.0001, soft_max=1)
    iterations: IntProperty(
        name="平滑强度",
        default=2,
        min=0,
        max=10,
        description="SDF 为均值滤波次数，密度法会按体素大小折算为网格平滑次数",
    )
    adaptivity: FloatProperty(name="自适应减面", default=0, min=0, max=1)
    preview_mod: StringProperty()
    surface_mod: StringProperty()
    polish_mod: StringProperty()
    details: BoolProperty(name="手动微调")
    cache_details: BoolProperty(name="时间与路径")
