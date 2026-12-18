"""Read WanPhys Fluid 1.0 tracks on first load. No source file is written."""

from .materials import PRESETS


def _settings(item):
    # Blender 5 separates RNA properties and user ID properties. A project
    # saved across versions may contain both, with newer values on the RNA side.
    system = getattr(item, "bl_system_properties_get", None)
    data = system() if system else None
    old = data.get("wpf") if data else None
    if old is None:
        old = item.get("wpf")
    return old.to_dict() if hasattr(old, "to_dict") else {}


def _transfer(item, values):
    settings = item.aquaweft
    for key, value in values.items():
        prop = settings.bl_rna.properties.get(key)
        if not prop or prop.is_readonly or key in {"loaded", "error"}:
            continue
        if prop.type == "ENUM":
            if key == "material":
                if not 0 <= value < len(PRESETS):
                    continue
                value = PRESETS[value][0]
            else:
                value = next((v.identifier for v in prop.enum_items if v.value == value), None)
                if value is None:
                    continue
        elif prop.type == "BOOLEAN":
            value = bool(value)
        setattr(settings, key, value)


def restore(scene):
    """Preserve existing object names, group transforms, shaders and modifier references."""
    if scene.library:
        return
    migrated = False
    for obj in scene.objects:
        if obj.type != "MESH" or obj.library or obj.data.library:
            continue
        if "wp_sequence" not in obj or "aw_sequence" in obj:
            continue
        try:
            clip = _settings(obj)
            root = obj.parent
            if not root or root.library or clip.get("role") not in (2, 3):
                continue
            control = _settings(root)
            if control.get("role") != 1:
                continue
            if root.aquaweft.role == "NONE":
                _transfer(root, control)
            _transfer(obj, clip)
            # Retain the topology hash to avoid replacing existing geometry.
            for old, new in (("wp_faces", "aw_faces"), ("wp_fields", "aw_fields")):
                if old in obj.data and new not in obj.data:
                    obj.data[new] = obj.data[old]
            obj["aw_sequence"] = obj["wp_sequence"]
            migrated = True
        except (ValueError, TypeError, RuntimeError, AttributeError) as error:
            print(f"AquaWeft · 旧轨道 {obj.name} 读取失败 · {error}")
    if migrated and not scene.is_property_set("aquaweft"):
        _transfer(scene, _settings(scene))
