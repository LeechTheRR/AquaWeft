"""Non-destructive surface and instanced particle preview for a point mesh."""

import bpy

_LEGACY_NODES = bpy.app.version < (3, 0, 0)
SDF = all(hasattr(bpy.types, "GeometryNode" + t) for t in ("PointsToSDFGrid", "SDFGridMean", "GridToMesh"))
QUALITY = (
    ("DRAFT", "快速", "体素约为粒子间距的 46%，适合预览动画"),
    ("NORMAL", "均衡", "体素约为粒子间距的 31%，适合大多数缓存"),
    ("FINE", "精细", "体素约为粒子间距的 22%，适合近景，开销增加"),
)
MODES = (
    ("SURFACE", "表面", "视口和渲染都显示流体表面"),
    ("FAST", "轻预览", "视口显示粒子，渲染使用重建表面"),
    ("POINTS", "粒子", "视口和渲染都显示粒子球"),
)
METHODS = (
    ("AUTO", "自动选择", "优先使用可用的 SDF 节点，否则使用体积密度"),
    ("DENSITY", "体积密度", "点转体积后提取等值面并平滑"),
    ("SDF", "有符号距离场", "合并粒子距离场，均值滤波后提取零等值面"),
)


def method(p):
    if p.method == "SDF" and not SDF:
        raise ValueError("此版本缺少 SDF 节点，请用自动或体积密度")
    return "SDF" if SDF and p.method != "DENSITY" else "DENSITY"


def preset(p):
    spacing = 2 * p.radius
    size, steps = {"DRAFT": (0.46, 1), "NORMAL": (0.31, 2), "FINE": (0.22, 3)}[p.quality]
    p.influence = spacing * (1.23 if method(p) == "SDF" else 1.14)
    p.voxel = spacing * size
    p.threshold = 0.10
    p.iterations = steps
    p.adaptivity = 0.0


def group_new(name, kind):
    tree = bpy.data.node_groups.new(name, "GeometryNodeTree")
    tree["aquaweft_generated"] = kind
    if hasattr(tree, "interface"):
        for io in ("INPUT", "OUTPUT"):
            tree.interface.new_socket(name="Geometry", in_out=io, socket_type="NodeSocketGeometry")
    else:
        # Before 4.0 group sockets lived in separate input/output collections.
        tree.inputs.new("NodeSocketGeometry", "Geometry")
        tree.outputs.new("NodeSocketGeometry", "Geometry")
    return tree


def _particle_293(material):
    """Point Instance needs an Object in 2.93. Keep it outside the scene."""
    import bmesh

    for obj in bpy.data.objects:
        if obj.get("aw_particle_293") and obj.active_material == material:
            return obj
    mesh = bpy.data.meshes.new("AW · 粒子球")
    bm = bmesh.new()
    try:
        # In 2.93 the argument named diameter is actually the radius.
        bmesh.ops.create_icosphere(bm, subdivisions=1, diameter=1.0)
        for face in bm.faces:
            face.smooth = True
        bm.to_mesh(mesh)
    finally:
        bm.free()
    mesh.materials.append(material)
    obj = bpy.data.objects.new(mesh.name, mesh)
    obj["aw_particle_293"] = True
    return obj


def _populate_293(new, link, p, material, preview):
    # These nodes consume mesh vertices directly. Several sockets share a name.
    def value(node, name, kind="VALUE"):
        return next(s for s in node.inputs if s.name == name and s.type == kind)

    source = new("NodeGroupInput", -870)
    if preview:
        scale = new("GeometryNodePointScale", -650)
        scale.input_type = "FLOAT"
        value(scale, "Factor").default_value = p.radius
        instance = new("GeometryNodePointInstance", -430)
        instance.name = "AquaWeft Particle"
        instance.inputs["Object"].default_value = _particle_293(material)
        chain = (source, scale, instance, new("NodeGroupOutput", -205))
    else:
        grid = new("GeometryNodePointsToVolume", -650)
        grid.resolution_mode = "VOXEL_SIZE"
        grid.input_type_radius = "FLOAT"
        value(grid, "Radius").default_value = p.influence
        grid.inputs["Voxel Size"].default_value = p.voxel
        grid.inputs["Density"].default_value = 1.0
        mesh = new("GeometryNodeVolumeToMesh", -430)
        mesh.resolution_mode = "GRID"
        mesh.inputs["Threshold"].default_value = p.threshold
        mesh.inputs["Adaptivity"].default_value = p.adaptivity
        shade = new("GeometryNodeAttributeFill", -205)
        shade.data_type = "BOOLEAN"
        shade.domain = "FACE"
        shade.inputs["Attribute"].default_value = "shade_smooth"
        value(shade, "Value", "BOOLEAN").default_value = True
        chain = (source, grid, mesh, shade, new("NodeGroupOutput", 20))
    for a, b in zip(chain, chain[1:]):
        link(a, "Geometry", b, "Geometry")


def populate(tree, p, material, preview=False):
    def new(node_id, x, y=0):
        node = tree.nodes.new(node_id)
        node.location = x, y
        node.width = 172
        return node

    def link(a, a_name, b, b_name):
        tree.links.new(a.outputs[a_name], b.inputs[b_name])

    if _LEGACY_NODES:
        return _populate_293(new, link, p, material, preview)

    source = new("NodeGroupInput", -870)
    points = new("GeometryNodeMeshToPoints", -650)
    link(source, "Geometry", points, "Mesh")
    points.inputs["Radius"].default_value = p.radius
    if preview:
        ico = new("GeometryNodeMeshIcoSphere", -650, -270)
        ico.inputs["Radius"].default_value = p.radius
        ico.inputs["Subdivisions"].default_value = 1
        shade = new("GeometryNodeSetShadeSmooth", -430, -270)
        link(ico, "Mesh", shade, "Geometry")
        assign = new("GeometryNodeSetMaterial", -205, -270)
        link(shade, "Geometry", assign, "Geometry")
        inst = new("GeometryNodeInstanceOnPoints", 20)
        link(assign, "Geometry", inst, "Instance")
        link(points, "Points", inst, "Points")
        link(inst, "Instances", new("NodeGroupOutput", 260), "Geometry")
    else:
        if method(p) == "SDF":
            grid = new("GeometryNodePointsToSDFGrid", -430)
            mesh = new("GeometryNodeGridToMesh", 20)
            mesh.inputs["Threshold"].default_value = 0
            if p.iterations:
                mean = new("GeometryNodeSDFGridMean", -205)
                mean.inputs["Width"].default_value = 1
                mean.inputs["Iterations"].default_value = p.iterations
                link(grid, "SDF Grid", mean, "Grid")
                link(mean, "Grid", mesh, "Grid")
            else:
                link(grid, "SDF Grid", mesh, "Grid")
        else:
            grid = new("GeometryNodePointsToVolume", -430)
            mesh = new("GeometryNodeVolumeToMesh", -205)
            for node, identifier, title in ((grid, "VOXEL_SIZE", "Size"), (mesh, "GRID", "Grid")):
                if hasattr(node, "resolution_mode"):
                    node.resolution_mode = identifier
                else:
                    node.inputs["Resolution Mode"].default_value = title
            grid.inputs["Density"].default_value = 1.0
            mesh.inputs["Threshold"].default_value = p.threshold
            link(grid, "Volume", mesh, "Volume")
        link(points, "Points", grid, "Points")
        grid.inputs["Radius"].default_value = p.influence
        grid.inputs["Voxel Size"].default_value = p.voxel
        mesh.inputs["Adaptivity"].default_value = p.adaptivity
        shade = new("GeometryNodeSetShadeSmooth", 255)
        assign = new("GeometryNodeSetMaterial", 480)
        link(mesh, "Mesh", shade, "Geometry")
        link(shade, "Geometry", assign, "Geometry")
        link(assign, "Geometry", new("NodeGroupOutput", 710), "Geometry")
    assign.name = "AquaWeft Material"
    assign.inputs["Material"].default_value = material


def mods(obj):
    p = obj.aquaweft
    return tuple(
        obj.modifiers.get(name) if name else None for name in (p.preview_mod, p.surface_mod, p.polish_mod)
    )


def visibility(obj):
    preview, surface, polish = mods(obj)
    mode = obj.aquaweft.mode
    if preview and surface:
        preview.show_viewport = mode != "SURFACE"
        preview.show_render = mode == "POINTS"
        surface.show_viewport = mode == "SURFACE"
        surface.show_render = mode != "POINTS"
        if polish:
            enable = polish.iterations > 0 and polish.factor > 0
            polish.show_viewport = enable and surface.show_viewport
            polish.show_render = enable and surface.show_render
        obj.update_tag()


def assign(obj, material):
    if not len(obj.data.materials):
        obj.data.materials.append(material)
    else:
        obj.data.materials[0] = material
    if _LEGACY_NODES and obj.aquaweft.role == "PARTICLES":
        # Volume to Mesh discards mesh slots in 2.93, but object slots survive.
        obj.material_slots[0].link = "OBJECT"
        obj.material_slots[0].material = material
    for modifier in mods(obj)[:2]:
        if modifier and modifier.type == "NODES" and modifier.node_group:
            if modifier.node_group.users > 1:
                modifier.node_group = modifier.node_group.copy()
            nodes = modifier.node_group.nodes
            if _LEGACY_NODES and "AquaWeft Particle" in nodes:
                socket = nodes["AquaWeft Particle"].inputs["Object"]
                ball = socket.default_value
                if ball and ball.users == 1 and ball.get("aw_particle_293") and not ball.library:
                    ball.active_material = material
                else:
                    socket.default_value = _particle_293(material)
            node = nodes.get("AquaWeft Material") or nodes.get("WanPhys Material")
            if node:
                node.inputs["Material"].default_value = material


def rebuild(obj):
    p = obj.aquaweft
    backend = method(p)
    if p.influence / p.voxel > 20 or p.radius / p.voxel > 10:
        raise ValueError("体素相对粒径过小，有内存不足风险，请增大体素或使用推荐参数")
    material = obj.data.materials[0] if obj.data.materials else None
    layers = (("preview_mod", "AW · 粒子预览"), ("surface_mod", "AW · 流体表面"))
    trees = []
    try:
        for key, title in layers:
            tree = group_new(title, key)
            trees.append(tree)
            populate(tree, p, material, key == "preview_mod")
    except Exception:
        for tree in trees:
            bpy.data.node_groups.remove(tree)
        raise
    for (key, title), tree in zip(layers, trees):
        modifier = obj.modifiers.get(getattr(p, key))
        if (
            not modifier
            or modifier.type != "NODES"
            or (
                modifier.node_group
                and modifier.node_group.get(
                    "aquaweft_generated", modifier.node_group.get("wanphys_generated")
                )
                != key
            )
        ):
            modifier = obj.modifiers.new(title, "NODES")
            setattr(p, key, modifier.name)
        old = modifier.node_group
        modifier.node_group = tree
        if old and old.users == 0:
            bpy.data.node_groups.remove(old)
    polish = obj.modifiers.get(p.polish_mod)
    if not polish or polish.type != "SMOOTH":
        polish = obj.modifiers.new("AW · 网格平滑", "SMOOTH")
        p.polish_mod = polish.name
    polish.factor = 0.62 if backend == "DENSITY" and p.iterations else 0
    # Increase the number of smoothing passes at higher resolutions.
    passes = min(12, max(3, round(0.75 * (2 * p.radius / p.voxel) ** 2)))
    polish.iterations = max(1, p.iterations * passes)
    p.applied = backend
    p.padding = p.influence
    visibility(obj)
