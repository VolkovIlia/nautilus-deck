"""Validate the symbol versions actually required by a release binary."""

import os
from pathlib import Path
import re
import subprocess
import sys


def baseline(report):
    versions = re.findall(r"Name: GLIBC_(\d+(?:\.\d+)+)\b", report)
    if not versions:
        raise ValueError("No versioned glibc dependencies found")
    return max(tuple(map(int, version.split("."))) for version in versions)


def verify(path):
    report = subprocess.check_output(
        ["readelf", "--version-info", "--wide", path],
        env=dict(os.environ, LC_ALL="C"),
        text=True,
    )
    version = baseline(report)
    actual = ".".join(map(str, version))
    if version > (2, 36):
        raise ValueError(f"Requires glibc {actual}, expected at most 2.36")
    print("PASS highest required glibc symbol version", actual)


if __name__ == "__main__":
    try:
        verify(Path(sys.argv[1]))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
