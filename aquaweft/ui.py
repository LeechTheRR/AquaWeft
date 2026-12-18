import bpy
from bpy.props import BoolProperty, StringProperty
from . import workflow as wf, playback as pb, surface, materials, studio


class AQUAWEFT_Action:
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        try:
            msg = self.run(context)
        except Exception as exc:
            import traceback

            traceback.print_exc()
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if msg:
            self.report({"INFO"}, msg)
        return {"FINISHED"}


def options(box, opts):
    box.prop(opts, "single")
    box.prop(opts, "meshes")
    box.prop(opts, "sync_fps")
    box.prop(opts, "start")
    box.prop(opts, "fps")
    box.prop(opts, "rig_fps")
    box.prop(opts, "gaps")


class AQUAWEFT_OT_import(AQUAWEFT_Action, bpy.types.Operator):
    bl_idname = "aquaweft.load"
    bl_label = "导入文件或序列"
    bl_description = "打开清单或任意帧，自动寻找同名连续序列。支持 PLY、OBJ、NPZ 和 NPY"

    filepath: StringProperty(subtype="FILE_PATH")
    filter_glob: StringProperty(default="*.json;*.ply;*.obj;*.npz;*.npy", options={"HIDDEN"})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def draw(self, context):
        opts = context.scene.aquaweft
        for key in ("material", "quality", "mode"):
            self.layout.prop(opts, key)
        self.layout.prop(opts, "quick")
        if opts.quick:
            self.layout.prop(opts, "projection")
        options(self.layout, opts)

    def run(self, context):
        if not self.filepath:
            raise ValueError("请选择一个清单或帧文件")
        return wf.load(context, self.filepath)


class AQUAWEFT_OT_folder(AQUAWEFT_Action, bpy.types.Operator):
    bl_idname = "aquaweft.folder"
    bl_label = "导入文件夹"
    bl_description = "选择含有 manifest.json、particles 或一组序列的目录"
    directory: StringProperty(subtype="DIR_PATH")
    filter_folder: BoolProperty(default=True, options={"HIDDEN"})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def run(self, context):
        if not self.directory:
            raise ValueError("请选择一个序列文件夹")
        return wf.load(context, self.directory)


class AQUAWEFT_OT_update(AQUAWEFT_Action, bpy.types.Operator):
    bl_idname = "aquaweft.rebuild"
    bl_label = "更新流体表面"
    bl_description = "重新生成插件管理的几何节点组，保留源粒子和材质"
    auto: BoolProperty(default=True, options={"HIDDEN"})

    def run(self, context):
        obj = wf.target(context)
        if not obj or obj.aquaweft.role != "PARTICLES":
            raise ValueError("请选择已导入的粒子")
        p = obj.aquaweft
        if self.auto:
            surface.preset(p)
        surface.rebuild(obj)
        return "已重建 · " + ("SDF" if p.applied == "SDF" else "体积密度")


class AQUAWEFT_OT_material(AQUAWEFT_Action, bpy.types.Operator):
    bl_idname = "aquaweft.material"
    bl_label = "应用材质"
    bl_description = "为当前对象生成独立可编辑的材质，替换首个材质槽"

    def run(self, context):
        obj = wf.target(context)
        if not obj:
            raise ValueError("请选择缓存对象")
        low, high = wf.bounds([obj], False)
        mat = materials.make_material(context.scene.aquaweft.material, max(max(high - low), 0.000001))
        surface.assign(obj, mat)
        return mat.name


class AQUAWEFT_OT_studio(AQUAWEFT_Action, bpy.types.Operator):
    bl_idname = "aquaweft.studio"
    bl_label = "创建独立摄影棚"
    bl_description = "在新场景复制选定对象并建立相机、地面与灯光，原场景保持原样"

    def run(self, context):
        obj = wf.target(context)
        if not obj:
            raise ValueError("请选择缓存对象")
        return wf.make_studio(context, obj)


class AQUAWEFT_OT_cycles_gpu(AQUAWEFT_Action, bpy.types.Operator):
    bl_idname = "aquaweft.cycles_gpu"
    bl_label = "使用 Cycles GPU"
    bl_description = "为当前场景启用 Cycles GPU 计算，沿用系统偏好中的设备勾选。未配置后端时自动检测"

    def run(self, context):
        return studio.set_cycles_gpu(context.scene)


class AQUAWEFT_OT_full_hd(AQUAWEFT_Action, bpy.types.Operator):
    bl_idname = "aquaweft.full_hd"
    bl_label = "设为 1080p"
    bl_description = "当前场景设为 1920 × 1080、100% 和方形像素，关闭局部渲染"

    def run(self, context):
        studio.set_full_hd(context.scene)
        return "当前场景已设为 1920 × 1080，100%"


class AQUAWEFT_OT_perspective(AQUAWEFT_Action, bpy.types.Operator):
    bl_idname = "aquaweft.perspective"
    bl_label = "新增透视相机并取景"
    bl_description = "沿用当前视角，按可渲染缓存范围新建并启用 50 mm 透视相机，保留原相机"

    def run(self, context):
        return wf.perspective_camera(context)


class AQUAWEFT_OT_check(AQUAWEFT_Action, bpy.types.Operator):
    bl_idname = "aquaweft.check"
    bl_label = "检查并重载"
    bl_description = "检查场景的全部缓存路径，清空属性缓存并重载当前帧"
    full: BoolProperty(default=False, options={"HIDDEN"})
    fit: BoolProperty(default=False, options={"HIDDEN"})

    def run(self, context):
        pb.preflight(context.scene, self.full)
        if self.fit:
            wf.time_range(context.scene, pb.root_of(wf.target(context)))
        return "已校验全部帧数据" if self.full else "路径正常，已刷新当前帧"


class AQUAWEFT_OT_freeze(AQUAWEFT_Action, bpy.types.Operator):
    bl_idname = "aquaweft.freeze"
    bl_label = "提取当前帧网格"
    bl_description = "保留原动画并新建静态网格，便于修改、导出或雕刻"

    def run(self, context):
        obj = wf.target(context)
        if not obj or obj.aquaweft.role != "PARTICLES":
            raise ValueError("请选择已导入的粒子")
        return wf.snapshot(context, obj)


class AQUAWEFT_OT_render(bpy.types.Operator):
    bl_idname = "aquaweft.render"
    bl_label = "校验后渲染"
    bl_description = "使用当前场景相机及输出设置。动画会在渲染前完整读取一次以排查坏帧"
    animation: BoolProperty(default=False)

    def execute(self, context):
        try:
            scene = context.scene
            if not scene.camera:
                raise ValueError("请先创建摄影棚或指定相机")
            if self.animation and scene.render.filepath.startswith("//") and not bpy.data.filepath:
                raise ValueError("请先保存工程或使用绝对输出路径")
            if hasattr(bpy.app, "is_job_running") and bpy.app.is_job_running("RENDER"):
                raise ValueError("已有渲染任务正在运行")
            pb.preflight(scene, self.animation)
            if scene.aquaweft.studio and scene.render.engine == "CYCLES" and scene.cycles.device == "GPU":
                # A saved GPU studio may have moved to another computer.
                status = studio.set_cycles_gpu(scene)
                if scene.cycles.device == "CPU":
                    self.report({"WARNING"}, status)
            scene.render.use_lock_interface = True
            if bpy.app.background:
                result = bpy.ops.render.render(animation=self.animation)
            else:
                result = bpy.ops.render.render("INVOKE_DEFAULT", animation=self.animation)
            if "CANCELLED" in result:
                raise ValueError("渲染已取消")
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


def toggle(box, data, name):
    expanded = getattr(data, name)
    box.prop(data, name, emboss=False, icon="TRIA_DOWN" if expanded else "TRIA_RIGHT")
    return expanded


class AQUAWEFT_PT_fluid(bpy.types.Panel):
    bl_idname = "AQUAWEFT_PT_fluid"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AquaWeft"
    bl_label = "AquaWeft · 水织"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        opts = scene.aquaweft
        obj = wf.target(context)
        box = layout.box()
        box.label(text="01    导入缓存", icon="IMPORT")
        if not obj:
            box.prop(opts, "material")
            box.prop(opts, "quality")
            box.prop(opts, "mode", expand=True)
        box.prop(opts, "quick")
        if opts.quick:
            box.prop(opts, "whole")
            box.prop(opts, "projection")
        if toggle(box, opts, "advanced"):
            if obj:
                box.prop(opts, "quality")
                box.prop(opts, "mode", expand=True)
            options(box, opts)
        row = box.row(align=True)
        row.scale_y = 1.35
        row.operator("aquaweft.load", text="清单 / 文件", icon="FILE")
        row.operator("aquaweft.folder", text="目录", icon="FILE_FOLDER")
        if context.mode != "OBJECT":
            layout.label(text="请切回物体模式", icon="INFO")
            return
        errors = [o for o in pb.tracks(scene) if o.aquaweft.error]
        if errors:
            col = layout.box()
            col.alert = True
            col.label(text="缓存异常 · " + errors[0].name, icon="ERROR")
            col.label(text=errors[0].aquaweft.error[-42:])
            col.operator("aquaweft.check")
        if obj:
            p = obj.aquaweft
            root = pb.root_of(obj)
            col = box.column(align=True)
            col.label(text=obj.name, icon="OUTLINER_OB_MESH")
            col.label(text=f"{p.idx + 1} / {p.samples} 帧    ·    {len(obj.data.vertices):,} 点")
            if toggle(col, p, "cache_details"):
                if root:
                    col.prop(root.aquaweft, "start")
                    col.prop(root.aquaweft, "speed")
                    col.operator("aquaweft.check", text="按本组重设播放范围").fit = True
                col.prop(p, "folder", text="")
                col.operator("aquaweft.check", icon="FILE_REFRESH")
                col.operator("aquaweft.check", text="逐帧检查全部缓存").full = True
            if p.role == "PARTICLES":
                box = layout.box()
                box.label(text="02    表面重建", icon="MOD_FLUIDSIM")
                box.prop(p, "mode", expand=True)
                box.prop(p, "method")
                box.prop(p, "quality")
                box.operator("aquaweft.rebuild", text="按推荐参数重建", icon="NODETREE").auto = True
                label = "SDF" if p.applied == "SDF" else "体积密度"
                box.label(text=f"当前算法    {label}")
                if toggle(box, p, "details"):
                    col = box.column(align=True)
                    for key in ("radius", "influence", "voxel", "iterations", "adaptivity"):
                        col.prop(p, key)
                    if p.method == "DENSITY" or not surface.SDF:
                        col.prop(p, "threshold")
                    col.operator("aquaweft.rebuild", text="应用手动参数").auto = False
                box.operator("aquaweft.freeze", icon="MESH_DATA")
            box = layout.box()
            box.label(text="03    流体材质", icon="MATERIAL")
            row = box.row(align=True)
            row.template_icon_view(opts, "material", show_labels=True, scale=2.6, scale_popup=5)
            col = row.column(align=True)
            col.prop(opts, "material", text="")
            col.operator("aquaweft.material", text="应用到当前对象")
        elif pb.tracks(scene):
            layout.label(text="选中已导入对象即可调整", icon="INFO")
        else:
            layout.label(text="可选清单或任意一帧", icon="INFO")
            layout.label(text="PLY   ·   OBJ   ·   NPZ   ·   NPY")
            return
        box = layout.box()
        box.label(text="04    布光与渲染", icon="RENDER_STILL")
        can_convert = opts.studio and scene.camera and scene.camera.data.type == "ORTHO"
        if obj:
            box.prop(opts, "whole")
        if obj or can_convert:
            box.prop(opts, "motion")
        if obj:
            box.prop(opts, "projection")
            box.operator("aquaweft.studio", icon="SCENE_DATA")
        if can_convert:
            box.operator("aquaweft.perspective", icon="CAMERA_DATA")
        if scene.camera:
            cycles = scene.render.engine == "CYCLES"
            gpu = cycles and scene.cycles.device == "GPU"
            label = studio.gpu_label() if gpu else ""
            if label:
                box.label(text=label)
            else:
                if cycles:
                    box.label(text="Cycles · GPU 待配置" if gpu else "Cycles · CPU")
                box.operator("aquaweft.cycles_gpu")
            if cycles:
                box.prop(scene.cycles, "samples", text="采样")
            row = box.row(align=True)
            row.prop(scene.render, "resolution_x", text="宽")
            row.prop(scene.render, "resolution_y", text="高")
            row = box.row(align=True)
            row.prop(scene.render, "resolution_percentage", text="缩放")
            row.operator("aquaweft.full_hd")
            box.prop(scene.render, "filepath", text="")
            row = box.row(align=True)
            row.scale_y = 1.35
            row.operator("aquaweft.render", text="当前帧", icon="RENDER_STILL").animation = False
            row.operator("aquaweft.render", text="动画", icon="RENDER_ANIMATION").animation = True


def menu(self, context):
    self.layout.operator("aquaweft.load", text="AquaWeft (.json / .ply / .obj / .npz / .npy)")


CLASSES = (
    AQUAWEFT_OT_import,
    AQUAWEFT_OT_folder,
    AQUAWEFT_OT_update,
    AQUAWEFT_OT_material,
    AQUAWEFT_OT_studio,
    AQUAWEFT_OT_perspective,
    AQUAWEFT_OT_full_hd,
    AQUAWEFT_OT_cycles_gpu,
    AQUAWEFT_OT_check,
    AQUAWEFT_OT_freeze,
    AQUAWEFT_OT_render,
    AQUAWEFT_PT_fluid,
)
