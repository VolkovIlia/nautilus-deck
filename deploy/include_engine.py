"""Include only the verified files of a trusted Deck engine archive."""

import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deck.engine import inspect
from deploy.check_native import verify


def include(source: Path, release: Path, arch: str = "aarch64"):
    tag = {"aarch64": "ARM64", "x86_64": "X86_64"}[arch]
    root = release / ".engine"
    root.mkdir(mode=0o700)
    with tarfile.open(source, "r:gz") as archive:
        for member in archive:
            name = Path(member.name)
            if (
                not member.isfile()
                or name.parts[:1] != (".engine",)
                or ".." in name.parts
                or name.as_posix() != member.name
            ):
                raise ValueError(f"Unexpected member {member.name}")
            path = release / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as data, path.open("xb") as target:
                while block := data.read(1024 * 1024):
                    target.write(block)
    identity, files = inspect(root)
    expected = {name for name, *_ in files}
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    if identity["status"] != "verified" or expected != actual:
        raise ValueError("Incomplete or unexpected snapshot content")
    verify(root, arch, True)
    with (release / f"{tag}-ENGINE").open("x") as marker:
        marker.write(f"{identity['manifest']}  .engine/SHA256SUMS\n")
    print(f"Bundled {tag} MOEX/T-Bank snapshot", identity)


if __name__ == "__main__":
    include(
        Path(sys.argv[1]), Path.cwd(), sys.argv[2] if len(sys.argv) > 2 else "aarch64"
    )
