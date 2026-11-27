"""Remove non-runtime files in the Docker builder, before the final COPY."""

import os
from pathlib import Path
import shutil
import sys


def prune_site_packages(root):
    root = Path(root)
    if root.name != "site-packages" or root.is_symlink() or not root.is_dir():
        raise ValueError("Expected an existing, non-symlink site-packages directory")
    removed_bytes = 0
    for current, directories, files in os.walk(root, followlinks=False):
        current = Path(current)
        relative = current.relative_to(root)
        for name in directories[:]:
            path = current / name
            if path.is_symlink():
                continue
            package_tests = name == "tests" and relative.parts and relative.parts[0] in {
                "numpy", "scipy", "networkx",
            }
            if name == "__pycache__" or package_tests:
                removed_bytes += sum(item.stat().st_size for item in path.rglob("*")
                                     if item.is_file() and not item.is_symlink())
                shutil.rmtree(path)
                directories.remove(name)
        for name in files:
            path = current / name
            if (path.suffix in {".pyc", ".pyo"} and not path.is_symlink()
                    and path.with_suffix(".py").is_file()):
                removed_bytes += path.stat().st_size
                path.unlink()
    print(f"Docker dependency cleanup: removed {removed_bytes / 1024 ** 2:.2f} MiB (uncompressed)")


if __name__ == "__main__":
    prune_site_packages(sys.argv[1])
