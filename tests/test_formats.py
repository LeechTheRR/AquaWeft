"""Run with Blender's bundled Python, without starting bpy or a renderer."""

import struct
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "aquaweft"))
from formats import read_frame, read_model  # noqa: E402


class TestFormats(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def file(self, body, suffix=".ply"):
        path = self.root / ("粒子 - 数据" + suffix)
        path.write_bytes(body)
        return path

    def ply(self, mode, n, tail="", extra=""):
        return (
            f"ply\nformat {mode} 1.0\ncomment source\nelement vertex {n}\n"
            f"property float x\nproperty float y\nproperty float z\n{extra}{tail}end_header\n"
        ).encode()

    def test_ascii_mixed_faces_and_extra_lists(self):
        content = self.ply(
            "ascii",
            4,
            "element edge 1\nproperty int index\nelement face 2\n"
            "property int material\nproperty list uchar uint vertex_index\nproperty list uchar float texcoord\n",
            "property uint32 particle_id\nproperty list uchar float unused\n",
        )
        content += (
            b"0 0 0 9 0\n1 0 0 12 1 1.5\n1 1 0 10 0\n0 1 0 7 0\n8\n0 3 0 1 2 0\n1 4 3 2 1 0 2 0.1 0.3\n"
        )
        points, faces, attrs = read_frame(str(self.file(content, ".PLY")))
        self.assertEqual(points.shape, (4, 3))
        self.assertEqual(faces, [(0, 1, 2), (3, 2, 1, 0)])
        np.testing.assert_array_equal(attrs["particle_id"], [9, 12, 10, 7])
        self.assertNotIn("unused", attrs)

    def test_binary_big_endian_mixed_faces(self):
        content = self.ply(
            "binary_big_endian",
            4,
            "element face 2\nproperty list uchar int vertex_indices\n",
            "property uchar red\nproperty double radius\n",
        )
        content += b"".join(struct.pack(">fffBd", 0, i, i + 1, 32, 0.002) for i in range(4))
        content += struct.pack(">BiiiBiiii", 3, 0, 1, 2, 4, 0, 1, 3, 2)
        points, faces, attrs = read_frame(self.file(content))
        self.assertEqual(points.dtype, np.float32)
        self.assertTrue(points.flags.c_contiguous)
        np.testing.assert_array_equal(points[:, 1], np.arange(4))
        self.assertEqual(faces, [(0, 1, 2), (0, 1, 3, 2)])
        self.assertTrue(attrs["radius"].dtype.isnative)
        np.testing.assert_allclose(attrs["radius"], 0.002)

    def test_fast_triangle_path(self):
        content = self.ply(
            "binary_little_endian",
            3,
            "element face 1\nproperty list uchar int vertex_indices\n",
        )
        content += struct.pack("<9fBiii", 0, 0, 0, 1, 0, 0, 0, 1, 0, 3, 0, 1, 2)
        points, faces, attrs = read_frame(self.file(content))
        self.assertEqual(points.shape, (3, 3))
        self.assertEqual(faces.dtype, np.int32)
        self.assertTrue(faces.flags.c_contiguous)
        np.testing.assert_array_equal(faces, [[0, 1, 2]])
        self.assertFalse(attrs)
        with self.assertRaises(ValueError):
            read_frame(self.file(content[:-1]))

    def test_reordered_ascii_properties(self):
        content = (
            b"ply\nformat ascii 1.0\nelement vertex 1\nproperty float z\nproperty ushort id\n"
            b"property float y\nproperty double x\nend_header\n3 65535 2 1\n"
        )
        points, faces, attrs = read_frame(self.file(content))
        np.testing.assert_array_equal(points, [[1, 2, 3]])
        np.testing.assert_array_equal(attrs["id"], [65535])
        self.assertFalse(len(faces))

    def test_obj_negative_and_uv_normal_syntax(self):
        obj = (
            b"v 0 0 0 1 0 0\nv 0 1 0 0 1 0\nv 1 1 0 0 0 1\n"
            b"f -3/1/1 -2//1 -1/2 # comment\nv 1 0 0 1 1 1\nf 1 3 4\n"
        )
        xyz, faces, attrs = read_frame(self.file(obj, ".obj"))
        self.assertEqual(xyz.shape, (4, 3))
        np.testing.assert_array_equal(faces, [[0, 1, 2], [0, 2, 3]])
        np.testing.assert_array_equal(attrs["red"], [1, 0, 0, 1])

    def test_npz_and_model(self):
        xyz = np.arange(12).reshape(4, 3).astype(np.float32)
        p = self.root / "frame.npz"
        np.savez_compressed(
            p, particle_q=xyz, particle_qd=xyz + 3, triangles=[[0, 1, 2]], particle_id=np.arange(4)
        )
        points, faces, attrs = read_frame(p)
        np.testing.assert_array_equal(points, xyz)
        np.testing.assert_array_equal(faces, [[0, 1, 2]])
        np.testing.assert_array_equal(attrs["vz"], xyz[:, 2] + 3)
        model = self.root / "model.npz"
        np.savez(model, particle_radius=np.ones(4), droplet_id=[0, 0, 1, 1])
        self.assertFalse(read_model(model, 2))
        np.testing.assert_array_equal(read_model(model, 4)["radius"], np.ones(4))
        with self.assertRaises(ValueError):
            read_frame(model)
        npy = self.root / "frame.npy"
        np.save(npy, xyz)
        np.testing.assert_array_equal(read_frame(npy)[0], xyz)
        np.save(npy, np.array([{"not": "geometry"}], dtype=object))
        with self.assertRaises(ValueError):
            read_frame(npy)

    def test_invalid_frames(self):
        for body in (
            b"ply\nformat ascii 1.0\n",
            self.ply("ascii", 1) + b"1 2 nan\n",
            self.ply("ascii", 1) + b"1 2\n",
            self.ply("ascii", 1, extra="property uchar id\n") + b"1 2 3 257\n",
            self.ply("binary_little_endian", 1000000000),
            self.ply("ascii", 3, "element face 1\nproperty list uchar int vertex_indices\n")
            + b"0 0 0\n1 0 0\n1 1 0\n3 1 2 9\n",
        ):
            with self.subTest(body=body), self.assertRaises(ValueError):
                read_frame(self.file(body))
        for face in (b"0 2 3", b"1 1 3", b"1 2", b"-4 -2 -1"):
            with self.subTest(face=face), self.assertRaises(ValueError):
                read_frame(self.file(b"v 0 0 0\nv 1 0 0\nv 1 1 0\nf " + face, ".obj"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
