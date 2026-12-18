"""Run with Blender's standalone Python, without importing bpy or the add-on's __init__."""

import json
from pathlib import Path
import sys
import tempfile
import types
import unittest

import numpy as np


PROJECT = Path(__file__).resolve().parents[1]
PKG = sys.modules["_source_tests"] = types.ModuleType("_source_tests")
PKG.__path__ = [str(PROJECT / "aquaweft")]
from _source_tests.formats import read_model  # noqa: E402
from _source_tests.sources import Track, discover, estimate_radius, validate, safe  # noqa: E402


class TestDiscovery(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "流体 [3]"
        self.root.mkdir()

    def point(self, filename, n=2):
        path = self.root / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        xyz = np.arange(n * 3, dtype=np.float32).reshape(n, 3)
        suffix = path.suffix.lower()
        if suffix == ".npy":
            np.save(path, xyz)
        elif suffix == ".npz":
            np.savez(path, positions=xyz)
        elif suffix == ".obj":
            path.write_text("v 0 0 0\nv 0 0 1\nv 1 0 1\nf 1 2 3\n")
        elif suffix == ".ply":
            path.write_text(
                f"ply\nformat ascii 1.0\nelement vertex {n}\nproperty float x\n"
                "property float y\nproperty float z\nend_header\n" + "0 0 0\n" * n
            )
        return path

    def manifest(self, **info):
        path = self.root / "manifest.json"
        path.write_text(json.dumps(info), encoding="utf-8-sig")
        return path

    def test_single_first_naturally_or_exact_file(self):
        late = self.point("p10.PLY")
        early = self.point("p2.PLY")
        self.assertEqual(discover(self.root, 24, single=True)[0][0].first(), early)
        self.assertEqual(discover(str(late), 24, single=True)[0][0].first(), late)
        with self.assertRaisesRegex(ValueError, "缺少"):
            discover(self.root, 24)
        tr = discover(late, 24, gaps=True)[0][0]
        self.assertEqual(tr.names, [early.name, late.name])
        self.assertEqual(tr.times, [0, 8 / 24])
        self.point("p02.PLY")
        with self.assertRaisesRegex(ValueError, "重复"):
            discover(self.root, 24, gaps=True)

    def test_select_format_and_prefix_in_mixed_directory(self):
        npz = self.point("raw_001.npz")
        ply = self.point("cache_001.ply")
        self.point("cache_002.ply")
        self.assertEqual(discover(self.root, 30)[0][0].first(), ply)
        self.assertEqual(discover(npz, 30)[0][0].first(), npz)
        self.point("other_001.ply")
        with self.assertRaisesRegex(ValueError, "多组"):
            discover(self.root, 30)
        manifest = self.manifest(particle_ply_pattern="cache_{motion_frame:03d}.ply", exported_frame_count=2)
        self.assertEqual(discover(manifest, 30)[0][0].names, ["cache_001.ply", "cache_002.ply"])

    def test_missing_ply_can_use_raw_declared_sequence(self):
        self.point("particles/misc.npy")
        self.point("other.npz")
        source = self.point("raw/f02.npz")
        self.manifest(
            particle_ply_pattern="particles/f{frame}.ply",
            frame_pattern="raw/f{frame:02d}.npz",
            exported_frame_count=1,
            first_exportable_frame=2,
        )
        self.assertEqual(discover(self.root, 24)[0][0].first(), source)

    def test_custom_model_is_relative_to_manifest(self):
        source = self.point("path/sub/p1.npy")
        attrs = self.root / "model/prop.npz"
        attrs.parent.mkdir()
        np.savez(attrs, particle_radius=np.array([0.4, 0.7]))
        self.manifest(frames=[{"file": "path/sub/p1.npy"}], model="model/prop.npz")
        tr = discover(self.root, 24)[0][0]
        self.assertEqual(tr.model, attrs)
        self.assertEqual(tr.first(), source)
        self.assertAlmostEqual(estimate_radius([], read_model(tr.model, 2)), 0.55)
        self.manifest(frames=[{"file": "path/sub/p1.npy"}], model="lost.npz")
        tracks, _, notes = discover(self.root, 24)
        self.assertIsNone(tracks[0].model)
        self.assertTrue(notes)

    def test_parent_model_and_static_mesh(self):
        xyz = self.point("particles/f001.npy")
        self.point("particles/f002.npy")
        model = self.root / "model.npz"
        np.savez(model, particle_radius=np.array([1.0, 1.0]))
        mesh = self.point("meshes/bowl/object.obj")
        self.assertEqual(discover(xyz, 24)[0][0].model, model)
        tracks, _, _ = discover(self.root, 24)
        self.assertEqual([len(t.names) for t in tracks], [2, 1])
        self.assertEqual(tracks[1].first(), mesh)
        self.assertIsNone(tracks[1].model)
        with self.assertRaisesRegex(ValueError, "属性表"):
            discover(model, 24)

    def test_manifest_time_and_gaps(self):
        names = [self.point(f"p{i}.npy").name for i in (2, 4, 8)]
        rows = [{"file": n, "frame": i} for i, n in zip((2, 4, 8), names)]
        self.manifest(frames=rows, frame_dt_s=0.25)
        tracks, fps, _ = discover(self.root, 30)
        self.assertEqual(fps, 4)
        self.assertEqual(tracks[0].times, [0, 0.5, 1.5])
        for row, t in zip(rows, (5, 5.125, 5.5)):
            row["sim_time_s"] = t
        self.manifest(frames=rows)
        tracks, fps, _ = discover(self.root, 30)
        self.assertEqual(fps, 8)
        self.assertEqual(tracks[0].times, [0, 0.125, 0.5])
        self.assertEqual(discover(self.root, 30, single=True)[0][0].names, names[:1])

    def test_irregular_mesh_samples_and_initial_pose(self):
        names = [self.point(f"p{i}.npy").name for i in (0, 1)]
        rows = [{"file": n, "trajectory_time_s": t} for n, t in zip(names, (0.25, 0.75))]
        for i in range(4):
            self.point(f"meshes/m/f{i}.obj")
        self.manifest(frames=rows, frame_dt_s=0.5)
        tracks, _, _ = discover(self.root, 30, mesh_fps=4)
        self.assertEqual(tracks[1].names, ["f1.obj", "f3.obj"])
        tracks, _, _ = discover(self.root, 30, single=True, mesh_fps=4)
        self.assertEqual(tracks[1].names, ["f1.obj"])

    def test_mesh_gaps_and_index_offsets_are_not_silently_paired(self):
        for i in (0, 2):
            self.point(f"particles/p{i}.npy")
            self.point(f"meshes/m/f{i + 1}.obj")
        with self.assertRaisesRegex(ValueError, "帧号"):
            discover(self.root, 24, gaps=True)
        self.assertEqual(len(discover(self.root, 24, gaps=True, meshes=False)[0]), 1)

    def test_reject_invalid_manifest(self):
        self.point("p.npy")
        self.point("q.npy")
        row = {"file": "p.npy"}
        bad_values = [
            {"completed": False},
            {"frames": []},
            {"frames": [None]},
            {"frames": [{}]},
            {"frames": [row], "frame_count": 2},
            {"frame_dt_s": 0},
            {"motion_fps": "nan"},
            {"particle_count": -1},
            {"particle_count": 1.8},
            {"export_fps": float("inf")},
            {"frames": [row, row]},
            {"frames": [row, {"file": "q.npy", "sim_time_s": 0}]},
            {"frames": [{"file": "../x.ply"}]},
            {"model": "../model.npz", "frames": [row]},
            {"frames": [row, {"file": "q.npy", "sim_time_s": float("nan")}]},
        ]
        for info in bad_values:
            with self.subTest(info=info), self.assertRaises(ValueError):
                discover(self.manifest(**info), 24)

    def test_validate_tracks(self):
        self.point("f.npy")
        validate(Track(self.root, ["f.npy", "f.npy"], [0, 1]))
        for times in ([], [0], [0, 0], [1, 0], [0, float("nan")]):
            with self.subTest(times=times), self.assertRaises(ValueError):
                validate(Track(self.root, ["f.npy", "f.npy"], times))
        with self.assertRaises(ValueError):
            validate(Track(self.root, ["../f.npy"], [0]))
        with self.assertRaises(FileNotFoundError):
            validate(Track(self.root, ["missing.npy"], [0]))

    def test_estimate_radius_without_bpy(self):
        xyz = np.array([[0, 0, 0], [0, 0, 2], [0, 0, 4]], dtype=np.float32)
        self.assertEqual(estimate_radius(xyz, {"particle_radius": [np.nan, 0, -1]}), 1.0)
        self.assertEqual(estimate_radius(xyz, {"radius": [0.25, 0.5, 1.0]}), 0.5)
        self.assertEqual(estimate_radius([], {}), 0.001)


class TestPortablePaths(unittest.TestCase):
    def test_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            self.assertEqual(safe(root, r"data\frame.npy"), root / "data" / "frame.npy")
            for value in (r"..\outside.npy", "../escape", "/root", r"C:\frames\x", r"\\host\file"):
                with self.assertRaises(ValueError):
                    safe(root, value)


if __name__ == "__main__":
    unittest.main()
