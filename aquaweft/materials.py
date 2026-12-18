"""Editable Blender liquid shaders. All RGB inputs below are scene-linear."""

import math

import bpy


PRESETS = (
    ("AQUA", "浅蓝水", "清透青蓝，随厚度加深，适合观察流体轮廓"),
    ("WATER", "清水", "接近无色的透明水，带微弱的冷色吸收"),
    ("OCEAN", "深海水", "深蓝透射与强烈的厚度变化"),
    ("HONEY", "琥珀蜂蜜", "温暖的金色薄边与琥珀色深部"),
    ("MILK", "牛奶", "柔和的乳白色表面，带次表面散射"),
    ("OIL", "金色油液", "轻微的黄绿色吸收与清晰的高光"),
    ("SILVER", "液态银", "银色金属反射，适合检查曲面连续性"),
)

# IOR, roughness, preview tint, surface tint, relative absorption (RGB).
# Extinction is normalized by object extent, so a uniform change of import units
# produces the same optical depth. These are art-directed, not measured liquids.
_LIQUIDS = {
    "AQUA": (1.333, 0.045, (0.065, 0.58, 0.90), (0.78, 0.97, 1.00), (3.26, 0.45, 0.065)),
    "WATER": (1.333, 0.018, (0.69, 0.90, 0.96), (0.985, 0.998, 1.00), (0.48, 0.075, 0.025)),
    "OCEAN": (1.338, 0.070, (0.012, 0.15, 0.46), (0.52, 0.82, 0.98), (10.0, 3.50, 0.72)),
    "HONEY": (1.490, 0.080, (0.93, 0.29, 0.018), (1.0, 0.81, 0.48), (0.85, 4.30, 13.0)),
    "OIL": (1.467, 0.032, (0.88, 0.75, 0.18), (1.0, 0.98, 0.81), (0.40, 0.73, 4.5)),
}


def _output(nodes, target, x, y):
    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (x, y)
    out.target = target
    return out


def _surface(nodes, label, color, roughness, ior, transmission, x, y):
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.label = label
    bsdf.location = (x, y)
    bsdf.width = 255
    inputs = bsdf.inputs
    inputs["Base Color"].default_value = (*color, 1.0)
    inputs["Roughness"].default_value = roughness
    inputs["IOR"].default_value = ior
    if "Transmission Weight" in inputs:
        inputs["Transmission Weight"].default_value = transmission
    else:
        # Principled v1 uses a separate normal-incidence reflectance control.
        inputs["Transmission"].default_value = transmission
        inputs["Specular"].default_value = ((ior - 1) / (ior + 1)) ** 2 / 0.08
    return bsdf


def _milk_scattering(surface, extent):
    inputs = surface.inputs
    radius = (1.0, 0.74, 0.52)
    scale = extent * 0.018
    if "Subsurface Weight" in inputs:
        inputs["Subsurface Weight"].default_value = 0.6
        inputs["Subsurface Scale"].default_value = scale
    else:
        # Principled v1 has a separate tint and no Scale socket.
        inputs["Subsurface"].default_value = 0.6
        inputs["Subsurface Color"].default_value = inputs["Base Color"].default_value
        radius = tuple(component * scale for component in radius)
    inputs["Subsurface Radius"].default_value = radius


def _transparent(mat, liquid, extent):
    ior, roughness, preview, color, absorption = liquid
    nodes = mat.node_tree.nodes
    connect = mat.node_tree.links.new

    # The generic output is used by Cycles. Keep the water boundary nearly
    # neutral and let the actual transmitted path length determine the dye.
    surface = _surface(nodes, "Cycles · 液面", color, roughness, ior, 0.985, -430, 470)
    out = _output(nodes, "ALL", 270, 470)
    volume = nodes.new("ShaderNodeVolumeAbsorption")
    volume.label = "体积吸收 · 厚度着色"
    volume.location = (-50, 75)
    volume.width = 225
    # Blender uses sigma_a = density * (1 - color).
    peak = max(absorption)
    volume.inputs["Density"].default_value = peak / extent
    volume.inputs["Color"].default_value = (*[1.0 - v / peak for v in absorption], 1.0)
    connect(volume.outputs[0], out.inputs["Volume"])

    # A transparent shadow boundary retains the volume attenuation even if
    # refractive caustics are disabled. Camera rays still see the true BSDF.
    path = nodes.new("ShaderNodeLightPath")
    path.label = "阴影射线"
    path.location = (-430, 680)
    path.hide = True
    shadow = nodes.new("ShaderNodeBsdfTransparent")
    shadow.label = "透光阴影"
    shadow.location = (-430, 605)
    shadow.hide = True
    shadow.inputs[0].default_value = (0.94, 0.94, 0.94, 1.0)
    mix = nodes.new("ShaderNodeMixShader")
    mix.label = "Cycles · 折射与透光阴影"
    mix.location = (-50, 470)
    mix.width = 225
    connect(path.outputs["Is Shadow Ray"], mix.inputs[0])
    connect(surface.outputs[0], mix.inputs[1])
    connect(shadow.outputs[0], mix.inputs[2])
    connect(mix.outputs[0], out.inputs["Surface"])

    # Eevee's screen refraction cannot measure a transmitted path through the
    # complete volume. A separate, tinted surface keeps the material readable.
    eevee = _surface(nodes, "EEVEE · 液面近似", preview, roughness, ior, 0.79, -430, -210)
    eevee_out = _output(nodes, "EEVEE", 270, -210)
    connect(eevee.outputs[0], eevee_out.inputs["Surface"])
    if hasattr(mat, "use_screen_refraction"):
        mat.use_screen_refraction = True
    if hasattr(mat, "use_raytrace_refraction"):
        mat.use_raytrace_refraction = True
    if hasattr(mat, "refraction_depth"):
        mat.refraction_depth = extent * 0.15
    out.is_active_output = True
    mat.diffuse_color = (*preview, 1.0)
    mat.roughness = roughness
    return surface


def make_material(preset: str, scale: float = 1.0) -> bpy.types.Material:
    """Build an independent material, normalized to the longest side in world units."""
    title = next((name for key, name, _ in PRESETS if key == preset), None)
    if title is None:
        raise ValueError(f"未知流体材质 {preset!r}")
    extent = float(scale)
    if not math.isfinite(extent) or extent <= 0.0:
        raise ValueError("流体材质的参考尺寸必须为正数")
    extent = max(1.0e-7, extent)
    mat = bpy.data.materials.new(f"AquaWeft · {title}")
    try:
        if mat.node_tree is None:
            mat.use_nodes = True
        mat["aw_fluid_preset"] = preset
        mat["aw_fluid_scale"] = extent
        tree = mat.node_tree
        tree.nodes.clear()
        if preset in _LIQUIDS:
            surface = _transparent(mat, _LIQUIDS[preset], extent)
        else:
            milk = preset == "MILK"
            color = (0.94, 0.90, 0.78) if milk else (0.88, 0.91, 0.95)
            roughness = 0.22 if milk else 0.10
            surface = _surface(tree.nodes, title, color, roughness, 1.35 if milk else 1.5, 0, -330, 300)
            if milk:
                _milk_scattering(surface, extent)
            else:
                surface.inputs["Metallic"].default_value = 1.0
                mat.metallic = 1.0
            out = _output(tree.nodes, "ALL", 100, 300)
            tree.links.new(surface.outputs[0], out.inputs["Surface"])
            mat.diffuse_color = (*color, 1.0)
            mat.roughness = roughness
        for node in tree.nodes:
            node.select = node == surface
        tree.nodes.active = surface
        return mat
    except Exception:
        bpy.data.materials.remove(mat)
        raise
