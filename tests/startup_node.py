"""Feed an isolated Sandbox launch envelope to the native offline Training worker."""

import io
import json
import runpy
import sys
from pathlib import Path

job = json.load(sys.stdin)
assert job["token"] == "startup-fixture" and job["mode"] == "Sandbox"
assert job["startup_check"] and job["manual"]
job.update(mode="Training", token="", account="")
sys.stdin = io.StringIO(json.dumps(job))
runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "deck/launch.py"), run_name="__main__"
)
