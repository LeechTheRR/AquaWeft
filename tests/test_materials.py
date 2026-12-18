"""Run with Blender in background mode and --python-exit-code 1."""

import math
import runpy
from pathlib import Path

import bpy

module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "aquaweft" / "materials.py"))
make = module["make_material"]
assert module["PRESETS"][0][0] == "AQUA"
for key, _, _ in module["PRESETS"]:
    small, large = make(key, 0.15), make(key, 15)
    assert small != large
    for mat in (small, large):
        tree = mat.node_tree
        cycles = tree.get_output_node("CYCLES")
        eevee = tree.get_output_node("EEVEE")
        assert all(o.inputs["Surface"].is_linked for o in (cycles, eevee))
        assert all(link.is_valid for link in tree.links)
        if key in module["_LIQUIDS"]:
            assert cycles != eevee
            assert cycles.inputs["Volume"].is_linked and not eevee.inputs["Volume"].is_linked
            vol = cycles.inputs["Volume"].links[0].from_node
            for i, sigma in enumerate(module["_LIQUIDS"][key][-1]):
                optical_depth = vol.inputs["Density"].default_value * (
                    1 - vol.inputs["Color"].default_value[i]
                )
                assert math.isclose(optical_depth * mat["aw_fluid_scale"], sigma, rel_tol=1e-5)
        elif key == "MILK":
            inputs = tree.nodes.active.inputs
            assert (
                inputs["Subsurface Weight" if "Subsurface Weight" in inputs else "Subsurface"].default_value
                > 0
            )
        else:
            assert tree.nodes.active.inputs["Metallic"].default_value == 1
    print("PASS", key)
    bpy.data.materials.remove(small)
    bpy.data.materials.remove(large)
for key, extent in (("INVALID", 1), ("AQUA", -1), ("SILVER", float("nan"))):
    try:
        make(key, extent)
    except ValueError:
        continue
    raise AssertionError((key, extent))
print("PASS invalid input")
