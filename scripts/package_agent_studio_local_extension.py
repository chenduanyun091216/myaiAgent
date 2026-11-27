import json
import os
from urllib.parse import urlsplit
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "static/manager/agent-studio/local-file-extension"
OUTPUT_DIR = ROOT / "static/manager/agent-studio"
VERSION = "1.0.15"
DEFAULT_ORIGIN = "http://127.0.0.1:28091"


def build_package(mode, output=None):
    if mode not in {"testing", "production"}:
        raise ValueError("mode must be 'testing' or 'production'")
    origin = os.getenv("MYAI_EXTENSION_ORIGIN", DEFAULT_ORIGIN)
    parts = urlsplit(origin)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.path or parts.query or parts.fragment or parts.username:
        raise ValueError("MYAI_EXTENSION_ORIGIN 必须是有效的 HTTP 或 HTTPS 来源")
    pattern = f"{parts.scheme}://{parts.hostname}/myai/manager*"
    output = Path(output) if output else OUTPUT_DIR / f"local-file-extension-{mode}.zip"
    package_root = "local-file-extension"
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path in sorted(SOURCE.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                relative_path = path.relative_to(SOURCE)
                content = path.read_bytes()
                if relative_path.as_posix() == "manifest.json":
                    manifest = json.loads(content)
                    manifest["name"] = f"MyAIAgent Agent Studio 本地文件桥接（{'生产版' if mode == 'production' else '测试版'}）"
                    manifest["version"] = VERSION
                    manifest["content_scripts"][0]["matches"] = [pattern]
                    if mode == "production":
                        manifest.pop("optional_host_permissions", None)
                    content = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                elif mode == "production" and relative_path.as_posix() in {"options.js", "service-worker.js"}:
                    source = content.decode("utf-8")
                    marker = "const ALLOW_CUSTOM_ORIGIN = true;"
                    if source.count(marker) != 1:
                        raise ValueError(f"expected exactly one custom-origin flag in {relative_path}")
                    content = source.replace(marker, "const ALLOW_CUSTOM_ORIGIN = false;").encode("utf-8")
                if path.suffix in {".js", ".html", ".md"}:
                    content = content.replace(DEFAULT_ORIGIN.encode(), origin.encode())
                archive.writestr((Path(package_root) / relative_path).as_posix(), content)
    return output


def main():
    for mode in ("testing", "production"):
        print(build_package(mode))


if __name__ == "__main__":
    main()
