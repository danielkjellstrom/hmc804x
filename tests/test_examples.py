from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

EXAMPLES = sorted((Path(__file__).parent.parent / "examples").glob("[0-9]*.py"))


@pytest.mark.parametrize("script", EXAMPLES, ids=[p.name for p in EXAMPLES])
def test_example(script: Path) -> None:
    r = subprocess.run([sys.executable, str(script), "--sim"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
