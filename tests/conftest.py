from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pypatch

HEADER = "# pypatch v1\n"


def patch_text(body: str) -> str:
    return HEADER + body


def write_patch(directory: Path, body: str, name: str = "test.pypatch") -> Path:
    path = directory / name
    path.write_bytes(patch_text(body).encode("utf-8"))
    return path


def run_cli(
    *args: str,
    cwd: Path | None = None,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["NO_COLOR"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "pypatch.py"), *args],
        cwd=str(cwd) if cwd is not None else str(PROJECT_ROOT),
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=120,
        check=False,
    )


@pytest.fixture
def sample_patch() -> str:
    return patch_text(
        "--- hello.txt\n"
        "+++ hello.txt\n"
        "2- second\n"
        "2+ SECOND\n"
    )


def make_document(data: bytes):
    return pypatch.decode_text_document(data, "test")
