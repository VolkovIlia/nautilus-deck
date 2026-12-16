"""Inspect native Linux libraries without loading target code on the build host."""

import argparse
import platform
from pathlib import Path

MACHINES = {"aarch64": 183, "x86_64": 62}


def verify(root, arch, engine=False):
    binaries = sorted(root.rglob("*.so"))
    if not binaries:
        raise ValueError(f"No native extensions in {root}")
    engines = [p for p in binaries if p.name.startswith("_libnautilus")]
    if engine and len(engines) != 1:
        raise ValueError(f"Expected one _libnautilus extension in {root}")
    for path in binaries:
        with path.open("rb") as stream:
            header = stream.read(20)
        if (
            len(header) != 20
            or header[:6] != b"\x7fELF\x02\x01"
            or int.from_bytes(header[18:20], "little") != MACHINES[arch]
        ):
            raise ValueError(f"Expected 64-bit Linux {arch} library: {path}")
    return len(binaries)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--arch", choices=MACHINES, default=platform.machine())
    parser.add_argument("--engine", action="store_true")
    args = parser.parse_args()
    if args.arch not in MACHINES:
        parser.error(f"Unsupported CPU: {args.arch}")
    try:
        count = verify(args.root, args.arch, args.engine)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"PASS {count} Linux {args.arch} native extensions in {args.root}")
