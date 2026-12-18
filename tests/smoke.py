"""Run from the repository root with a factory-startup Blender:

blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python tests/smoke.py
"""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import aquaweft  # noqa: E402


def write_cache(folder):
    """Move a small fluid block and a triangular mesh in opposite directions."""
    particles = folder / "particles"
    meshes = folder / "meshes" / "plate"
    particles.mkdir()
    meshes.mkdir(parents=True)
    block = np.indices((4, 4, 4), dtype=np.float32).reshape(3, -1).T * 0.1
    plate = np.array([[0, 0, -0.1], [0.4, 0, -0.1], [0, 0.4, -0.1]], dtype=np.float32)
    frames = []
    for i in range(3):
        delta = np.array([0.05 * i, 0, 0], dtype=np.float32)
        points, vertices = block + delta, plate - delta
        np.save(particles / f"fluid_{i:04d}.npy", points)
        np.savez(meshes / f"plate_{i:04d}.npz", positions=vertices, faces=[[0, 1, 2]])
        frames.append((points, vertices))
    return frames


def check_frame(obj, expected):
    assert len(obj.data.vertices) == len(expected)
    actual = np.empty_like(expected, order="C")
    obj.data.vertices.foreach_get("co", actual.ravel())
    np.testing.assert_array_equal(actual, expected)


def check_surface(obj):
    bpy.context.view_layer.update()
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    faces = evaluated.data.polygons
    assert len(faces) > 0, "Surface reconstruction returned an empty mesh"
    slot = evaluated.material_slots[faces[0].material_index]
    assert slot.material and slot.material.name == obj.data.materials[0].name


def render_frame(scene, folder):
    # Keep this runnable on headless workers without GPU drivers.
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.render.resolution_percentage = 5
    output = folder / "render.png"
    scene.render.filepath = str(output)
    assert bpy.ops.aquaweft.render() == {"FINISHED"}
    assert scene.cycles.device == "CPU"
    bpy.data.images["Render Result"].save_render(str(output), scene=scene)
    image = bpy.data.images.load(str(output), check_existing=False)
    try:
        assert tuple(image.size) == (96, 54)
        pixels = np.asarray(image.pixels[:]).reshape(-1, 4)
        assert np.isfinite(pixels).all() and np.ptp(pixels[:, 0]) > 0
    finally:
        bpy.data.images.remove(image)


def run(folder):
    frames = write_cache(folder)
    ctx, op = bpy.context, bpy.ops.aquaweft
    source = ctx.scene
    assert op.folder(directory=str(folder)) == {"FINISHED"}
    assert op.check(full=True) == {"FINISHED"}
    assert (source.frame_start, source.frame_end) == (1, len(frames))
    fluid = ctx.active_object
    plate = next(o for o in aquaweft.playback.tracks(source) if o.aquaweft.role == "MESH")
    assert fluid.aquaweft.role == "PARTICLES"
    for frame in (1, 2, 3, 1):
        source.frame_set(frame)
        points, vertices = frames[frame - 1]
        check_frame(fluid, points)
        check_frame(plate, vertices)
        assert len(plate.data.polygons) == 1

    assert op.rebuild() == {"FINISHED"}
    check_surface(fluid)
    presets = aquaweft.materials.PRESETS
    assert len(presets) == 7
    for preset, _, _ in presets:
        source.aquaweft.material = preset
        assert op.material() == {"FINISHED"}
        assert fluid.data.materials[0].get("aw_fluid_preset") == preset
        check_surface(fluid)

    assert op.studio() == {"FINISHED"}
    studio = ctx.scene
    assert studio != source and studio.camera.data.type == "PERSP"
    assert studio.camera.data.lens == 50
    r = studio.render
    assert r.engine == "CYCLES"
    assert (r.resolution_x, r.resolution_y, r.resolution_percentage) == (1920, 1080, 100)
    studio.frame_set(2)
    check_frame(ctx.active_object, frames[1][0])
    check_surface(ctx.active_object)
    render_frame(studio, folder)


if __name__ == "__main__":
    assert bpy.app.background and not bpy.data.filepath, "Use a fresh background Blender process"
    assert Path(aquaweft.__file__).resolve().parent == ROOT / "aquaweft"
    with TemporaryDirectory(prefix="aquaweft-") as directory:
        aquaweft.register()
        try:
            run(Path(directory))
        finally:
            aquaweft.unregister()
    print("SMOKE_OK", bpy.app.version_string, flush=True)
