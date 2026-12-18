"""Exercise studio projection in a fresh Blender 4.0 or 5.2 background process."""

from itertools import product
from math import isclose
from pathlib import Path
import sys

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aquaweft import studio  # noqa: E402


CASES = (
    ("flat", (-4, -0.5, 0), (4, 0.5, 0)),
    ("tall", (-0.08, -0.06, -4), (0.08, 0.06, 4)),
    ("centimeters", (-0.024, -0.012, 0.2), (0.024, 0.012, 0.219)),
    ("offset-y", (131, -75, 39), (131.5, -68, 40.5)),
    ("cube", (-1, -1, -1), (1, 1, 1)),
)


def check_scene(scene, low, high):
    studio.setup(scene, low, high)
    bpy.context.view_layer.update()
    r = scene.render
    assert (r.resolution_x, r.resolution_y, r.resolution_percentage) == (1920, 1080, 100)
    assert r.pixel_aspect_x == r.pixel_aspect_y == 1 and not r.use_border
    camera = scene.camera
    assert camera is not None, scene.name
    data = camera.data
    assert data.type == "PERSP", (scene.name, data.type)
    assert isclose(data.lens, 50.0, abs_tol=1e-5), (scene.name, data.lens)
    assert 0 < data.clip_start < data.clip_end, scene.name

    # Use Blender's own projection to test all eight corners, including the
    # nearest ones, whose perspective magnification can otherwise crop them.
    margin = 1.0
    for point in product(*zip(low, high)):
        u, v, depth = world_to_camera_view(scene, camera, Vector(point))
        assert data.clip_start < depth < data.clip_end, (scene.name, point, depth)
        edge = min(u, 1.0 - u, v, 1.0 - v)
        assert edge >= 0.04 - 1e-6, (scene.name, point, u, v, edge)
        margin = min(margin, edge)

    # No subject was added. Every corner ray must hit the finite studio floor
    # within the clipping range, particularly the shallow rays at the top.
    graph = bpy.context.evaluated_depsgraph_get()
    origin = camera.matrix_world.translation
    rotation = camera.matrix_world.to_quaternion()
    for corner in data.view_frame(scene=scene):
        ray = rotation @ corner.normalized()
        hit, point, _, _, obj, _ = scene.ray_cast(graph, origin, ray)
        assert hit and obj.type == "MESH", (scene.name, "uncovered background", tuple(corner))
        depth = world_to_camera_view(scene, camera, point).z
        assert data.clip_start < depth < data.clip_end, (scene.name, "floor clipped", depth)
    print(f"CAMERA {scene.name} minimum margin {margin:.2%}")


if __name__ == "__main__":
    window = bpy.context.window
    original = window.scene
    for label, low, high in CASES:
        scene = bpy.data.scenes.new(label)
        try:
            window.scene = scene
            check_scene(scene, low, high)
        finally:
            window.scene = original
            bpy.data.scenes.remove(scene)
    print("CAMERA_OK", bpy.app.version, len(CASES))
