"""Test Cycles discovery without probing hardware or changing Blender preferences."""

from collections import namedtuple
from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aquaweft import studio  # noqa: E402


# Immutable entries catch attempts to toggle the user's CPU/GPU checkboxes.
Device = namedtuple("Device", "type use name", defaults=["Test device"])
CPU = Device("CPU", True)
CUDA = Device("CUDA", True)
OPTIX = Device("OPTIX", True)


class Preferences:
    def __init__(self, current, devices):
        self.compute_device_type = current
        self.devices_by_type = devices

    def get_device_types(self, context):
        return [(key, key, "", i) for i, key in enumerate(("NONE", *self.devices_by_type))]

    def get_devices_for_type(self, backend):
        devices = self.devices_by_type[backend]
        if isinstance(devices, Exception):
            raise devices
        return devices


def check(current, expected, **devices):
    prefs = Preferences(current, devices)
    result = studio.select_backend(prefs)
    assert result == expected, (current, devices, result, expected)
    assert prefs.compute_device_type == (expected or current), (current, prefs.compute_device_type)


if __name__ == "__main__":
    check("CUDA", "CUDA", CUDA=[CUDA, CPU], OPTIX=[OPTIX])
    check("CUDA", None, CUDA=[Device("CUDA", False), CPU], OPTIX=[OPTIX])
    check("NONE", "OPTIX", CUDA=[CUDA], OPTIX=[OPTIX])
    check("NONE", "CUDA", CUDA=[CUDA], OPTIX=[])
    for backend in ("METAL", "HIP", "ONEAPI"):
        check("NONE", backend, **{backend: [Device(backend, True), CPU]})
    check("NONE", None)
    check("NONE", None, CUDA=[CPU], OPTIX=[])
    check("NONE", None, CUDA=[Device("CUDA", False), CPU])
    check("NONE", None, OPTIX=RuntimeError("GPU driver unavailable"))
    print("GPU_PREFS_OK", bpy.app.version)
