"""Restrict a prebuilt installation to its verified public files."""

import hashlib
import os
import re
from pathlib import Path

from fastapi.staticfiles import StaticFiles


def identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


class WebAssets(StaticFiles):
    def __init__(self, root: Path):
        directory = root / "web/dist"
        # Serve only the explicit root index, never nested index or 404 files.
        super().__init__(directory=directory, check_dir=False)
        self.files = None
        manifest = root / "WEB-SHA256SUMS"
        if not (os.path.lexists(root / "RELEASE") or os.path.lexists(manifest)):
            return
        self.files = {}
        if directory.resolve() != directory.absolute() or manifest.is_symlink():
            raise ValueError("Invalid web release path")
        for line in manifest.read_text(encoding="utf-8").splitlines():
            match = re.fullmatch(r"([0-9a-f]{64})  web/dist/([a-zA-Z0-9_./-]+)", line)
            if not match:
                raise ValueError("Invalid web asset record")
            digest, name = match.groups()
            path = directory / name
            if (
                name in self.files
                or name != os.path.normpath(name)
                or name.startswith(("/", "../"))
                or path.resolve() != path
                or not path.is_file()
            ):
                raise ValueError("Invalid web asset path")
            with path.open("rb") as stream:
                info = os.fstat(stream.fileno())
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    raise ValueError("Web asset checksum mismatch")
            self.files[name] = identity(info)
        if "index.html" not in self.files:
            raise ValueError("Missing web index")

    def lookup_path(self, path):
        if path == ".":
            path = "index.html"
        if self.files is not None and path not in self.files:
            return "", None
        full_path, info = super().lookup_path(path)
        if self.files is not None and info and identity(info) != self.files[path]:
            return "", None
        return full_path, info


if __name__ == "__main__":
    assets = WebAssets(Path(__file__).resolve().parents[1])
    if not assets.files:
        raise SystemExit("Missing web release manifest")
    print(f"PASS {len(assets.files)} verified web assets")
