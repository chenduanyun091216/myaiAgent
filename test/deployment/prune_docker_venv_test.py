from pathlib import Path
import tempfile
import unittest

from scripts.prune_docker_venv import prune_site_packages


class PruneDockerVenvTest(unittest.TestCase):
    def test_removes_only_bytecode_and_allowlisted_package_tests(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "site-packages"
            remove = ["numpy/_core/tests/data/sample.npy", "scipy/spatial/tests/test_distance.py",
                      "networkx/algorithms/tests/test_graph.py", "other/__pycache__/module.pyc",
                      "other/legacy.pyc", "other/legacy.pyo"]
            keep = ["numpy/testing/__init__.py", "scipy/_lib/_testutils.py",
                    "numpy/_core/_multiarray_tests.so", "other/tests/runtime.json",
                    "other/module.py", "other/legacy.py", "other/sourceless.pyc",
                    "other/native.so", "other/data/model.onnx",
                    "scipy-1.0.dist-info/METADATA", "scipy-1.0.dist-info/licenses/LICENSE",
                    "fonts/font.woff2"]
            for name in remove + keep:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"fixture")
            prune_site_packages(root)
            self.assertTrue(all(not (root / name).exists() for name in remove))
            self.assertTrue(all((root / name).read_bytes() == b"fixture" for name in keep))
            prune_site_packages(root)  # Repeated cleanup must be harmless.

    def test_does_not_follow_directory_symlinks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "site-packages"
            external = Path(directory) / "external"
            external.mkdir()
            data = external / "keep.pyc"
            data.write_bytes(b"keep")
            (root / "numpy").mkdir(parents=True)
            (root / "numpy/tests").symlink_to(external, target_is_directory=True)
            (root / "__pycache__").symlink_to(external, target_is_directory=True)
            prune_site_packages(root)
            self.assertEqual(data.read_bytes(), b"keep")
            self.assertTrue((root / "numpy/tests").is_symlink())

    def test_rejects_wrong_root(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                prune_site_packages(Path(directory))


if __name__ == "__main__":
    unittest.main()
