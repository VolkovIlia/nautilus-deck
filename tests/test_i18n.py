"""Keep RU source strings and the EN catalog aligned."""

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "web" / "src"


def test_english_catalog():
    strings = set()
    for path in [*SRC.glob("*.svelte"), *SRC.glob("*.ts")]:
        strings.update(re.findall(r"'([^'\n]*[а-яё][^'\n]*)'", path.read_text(), re.I))
    strings.discard("Русский")
    for name in (
        "api",
        "runtime",
        "profiles",
        "launch",
        "worker",
        "broker",
        "sandbox",
        "adapters",
        "iss",
        "reference",
        "runtime_errors",
        "standard",
        "versions",
    ):
        path = ROOT / "deck" / f"{name}.py"
        if path.exists():
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if re.search("[а-яё]", node.value, re.I):
                        strings.add(node.value.strip())
    catalog = json.loads((SRC / "en.json").read_text())
    assert not strings.difference(catalog)
    assert all(
        value.strip() and not re.search("[а-яё]", value, re.I)
        for value in catalog.values()
    )


def test_command_refusals_are_localized():
    tree = ast.parse((ROOT / "deck/worker.py").read_text())
    reasons = {
        literal.value
        for call in ast.walk(tree)
        if isinstance(call, ast.Call) and getattr(call.func, "id", None) == "Blocked"
        for literal in ast.walk(call.args[0])
        if isinstance(literal, ast.Constant) and isinstance(literal.value, str)
    }
    source = (SRC / "i18n.ts").read_text().split("const refusals =", 1)[1]
    translated = set(re.findall(r"\[\s*'([^']+)',\s*'[^']*[а-яё][^']*'", source, re.I))
    assert reasons and reasons <= translated
