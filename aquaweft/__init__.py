"""AquaWeft, a cache-to-render Blender add-on."""

bl_info = {
    "name": "AquaWeft",
    "author": "AquaWeft",
    "version": (1, 1, 0),
    "blender": (2, 93, 0),
    "doc_url": "https://github.com/LeechTheRR/AquaWeft",
    "tracker_url": "https://github.com/LeechTheRR/AquaWeft/issues",
    "location": "3D Viewport > Sidebar > AquaWeft",
    "description": "水织 · 粒子与网格序列导入、流体表面重建、材质及摄影棚渲染",
    "category": "Import-Export",
}

import bpy  # noqa: E402
from . import settings, playback, ui  # noqa: E402

CLASSES = (settings.AQUAWEFT_Options, settings.AQUAWEFT_Clip, *ui.CLASSES)


def register():
    settings.gallery(True)
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Object.aquaweft = bpy.props.PointerProperty(type=settings.AQUAWEFT_Clip)
    bpy.types.Scene.aquaweft = bpy.props.PointerProperty(type=settings.AQUAWEFT_Options)
    bpy.types.TOPBAR_MT_file_import.append(ui.menu)
    playback.handlers(True)
    # Also handle add-ons enabled after opening a file. Blender restricts
    # access to scene data inside register(), so run this on the next tick.
    if not bpy.app.background:
        bpy.app.timers.register(playback.on_load)


def unregister():
    if bpy.app.timers.is_registered(playback.on_load):
        bpy.app.timers.unregister(playback.on_load)
    playback.handlers(False)
    settings.gallery(False)
    bpy.types.TOPBAR_MT_file_import.remove(ui.menu)
    del bpy.types.Scene.aquaweft
    del bpy.types.Object.aquaweft
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
