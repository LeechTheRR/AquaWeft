"""Build the same installable ZIP for Blender 2.93, 3.x, 4.x and 5.x."""

import ast
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
ADDON = ROOT / "aquaweft"


def package():
    module = ast.parse((ADDON / "__init__.py").read_text(encoding="utf-8"))
    info = next(
        ast.literal_eval(n.value)
        for n in module.body
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "bl_info"
    )
    version = ".".join(map(str, info["version"]))
    archive = ROOT / f"AquaWeft-{version}.zip"
    sources = sorted([*ADDON.glob("*.py"), *ADDON.glob("icons/*.png")])
    with ZipFile(archive, "w") as output:
        for path in sources:
            data = path.read_bytes()
            if path.suffix == ".py":
                compile(data, path.name, "exec")
            elif not data.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError(f"Invalid PNG: {path}")
            entry = ZipInfo(path.relative_to(ROOT).as_posix())
            entry.external_attr = 0o100644 << 16
            output.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(archive) as check:
        assert check.testzip() is None
        assert all(check.read(f) == (ROOT / f).read_bytes() for f in check.namelist())
    return archive


if __name__ == "__main__":
    print(package())
