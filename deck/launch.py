"""Expose startup errors even when the native module cannot be imported."""

import json
import os
import runpy
import sys
import time
from pathlib import Path

engine = os.environ.pop("DECK_READER_ENGINE", None)
try:
    if engine:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from deck.history_reader import handoff

        handoff(engine, Path(__file__).absolute())
    runpy.run_path(str(Path(__file__).with_name("worker.py")), run_name="__main__")
except BaseException as exc:
    if not Path("status.json").exists():
        # No raw exception messages or configuration fragments cross this boundary.
        Path("initial").write_text(
            json.dumps(
                dict(
                    phase="failed",
                    updated=time.time(),
                    error="Проверьте источник, период и формат часовых свечей."
                    if engine
                    else f"{type(exc).__name__} · проверьте установку движка и версии зависимостей",
                )
            )
        )
        os.replace("initial", "status.json")
    raise
