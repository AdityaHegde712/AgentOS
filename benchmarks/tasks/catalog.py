"""Catalog of 6 deterministic SWE-bench-inspired Python bugfix tasks.

Each task contains a buggy standalone Python module and an immutable pytest test suite.
Grading executes pytest in a subprocess against the edited sandbox directory.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CodingTask:
    """Single deterministic file-edit benchmark task."""

    task_id: str
    description: str
    filename: str
    initial_code: str
    test_code: str
    find_text: str
    replace_text: str

    def to_file_agent_input(self) -> dict[str, str]:
        """Build the input payload for AgentOS's file_agent baseline."""
        return {
            "path": self.filename,
            "query": self.find_text.splitlines()[0],
            "find": self.find_text,
            "replace": self.replace_text,
        }


TASKS: tuple[CodingTask, ...] = (
    CodingTask(
        task_id="fix-off-by-one-slice",
        description="Fix paginate() so page 1 returns the first `page_size` items.",
        filename="pagination.py",
        initial_code=(
            "def paginate(items: list[int], page: int, page_size: int) -> list[int]:\n"
            "    start = page * page_size\n"
            "    return items[start : start + page_size]\n"
        ),
        test_code=(
            "from pagination import paginate\n\n"
            "def test_paginate_first_page():\n"
            "    assert paginate([1, 2, 3, 4, 5], 1, 2) == [1, 2]\n\n"
            "def test_paginate_second_page():\n"
            "    assert paginate([1, 2, 3, 4, 5], 2, 2) == [3, 4]\n\n"
            "def test_paginate_last_partial_page():\n"
            "    assert paginate([1, 2, 3, 4, 5], 3, 2) == [5]\n"
        ),
        find_text="    start = page * page_size",
        replace_text="    start = (page - 1) * page_size",
    ),
    CodingTask(
        task_id="fix-empty-list-mean",
        description="Fix safe_mean() to return 0.0 when given an empty sequence.",
        filename="stats_util.py",
        initial_code=(
            "def safe_mean(values: list[float]) -> float:\n"
            "    return sum(values) / len(values)\n"
        ),
        test_code=(
            "from stats_util import safe_mean\n\n"
            "def test_safe_mean_empty():\n"
            "    assert safe_mean([]) == 0.0\n\n"
            "def test_safe_mean_values():\n"
            "    assert safe_mean([2.0, 4.0, 6.0]) == 4.0\n"
        ),
        find_text="    return sum(values) / len(values)",
        replace_text="    if not values:\n        return 0.0\n    return sum(values) / len(values)",
    ),
    CodingTask(
        task_id="fix-clamp-bounds",
        description="Fix clamp() so values outside [low, high] are bounded correctly.",
        filename="math_util.py",
        initial_code=(
            "def clamp(value: float, low: float, high: float) -> float:\n"
            "    return max(low, min(low, value))\n"
        ),
        test_code=(
            "from math_util import clamp\n\n"
            "def test_clamp_below():\n"
            "    assert clamp(-5, 0, 10) == 0\n\n"
            "def test_clamp_above():\n"
            "    assert clamp(15, 0, 10) == 10\n\n"
            "def test_clamp_inside():\n"
            "    assert clamp(4, 0, 10) == 4\n"
        ),
        find_text="    return max(low, min(low, value))",
        replace_text="    return max(low, min(high, value))",
    ),
    CodingTask(
        task_id="fix-dedupe-preserve-order",
        description="Fix dedupe() to remove duplicates while preserving first-seen order.",
        filename="seq_util.py",
        initial_code=(
            "def dedupe(items: list[str]) -> list[str]:\n"
            "    return sorted(set(items))\n"
        ),
        test_code=(
            "from seq_util import dedupe\n\n"
            "def test_dedupe_preserves_order():\n"
            "    assert dedupe(['b', 'a', 'b', 'c', 'a']) == ['b', 'a', 'c']\n\n"
            "def test_dedupe_empty():\n"
            "    assert dedupe([]) == []\n"
        ),
        find_text="    return sorted(set(items))",
        replace_text="    return list(dict.fromkeys(items))",
    ),
    CodingTask(
        task_id="fix-parse-port-validation",
        description="Fix parse_port() to reject ports outside 1..65535 with ValueError.",
        filename="net_util.py",
        initial_code=(
            "def parse_port(raw: str) -> int:\n"
            "    port = int(raw.strip())\n"
            "    return port\n"
        ),
        test_code=(
            "import pytest\n"
            "from net_util import parse_port\n\n"
            "def test_valid_port():\n"
            "    assert parse_port(' 8080 ') == 8080\n\n"
            "def test_port_zero_rejected():\n"
            "    with pytest.raises(ValueError):\n"
            "        parse_port('0')\n\n"
            "def test_port_too_large_rejected():\n"
            "    with pytest.raises(ValueError):\n"
            "        parse_port('70000')\n"
        ),
        find_text="    return port",
        replace_text=(
            "    if not 1 <= port <= 65535:\n"
            "        raise ValueError(f'invalid port: {port}')\n"
            "    return port"
        ),
    ),
    CodingTask(
        task_id="fix-retry-cap-bound",
        description="Fix backoff_delay() to cap the computed delay at max_delay.",
        filename="backoff_util.py",
        initial_code=(
            "def backoff_delay(attempt: int, base: float = 0.5, max_delay: float = 8.0) -> float:\n"
            "    return base * (2 ** (attempt - 1))\n"
        ),
        test_code=(
            "from backoff_util import backoff_delay\n\n"
            "def test_backoff_normal():\n"
            "    assert backoff_delay(1, 0.5, 8.0) == 0.5\n"
            "    assert backoff_delay(3, 0.5, 8.0) == 2.0\n\n"
            "def test_backoff_capped():\n"
            "    assert backoff_delay(10, 0.5, 8.0) == 8.0\n"
        ),
        find_text="    return base * (2 ** (attempt - 1))",
        replace_text="    return min(base * (2 ** (attempt - 1)), max_delay)",
    ),
)


def materialize_task(task: CodingTask, sandbox_dir: Path) -> None:
    """Write the buggy source file and immutable test file into sandbox_dir."""
    sandbox_dir.mkdir(parents=True, exist_ok=True)
    (sandbox_dir / task.filename).write_text(task.initial_code, encoding="utf-8")
    (sandbox_dir / f"test_{task.filename}").write_text(task.test_code, encoding="utf-8")


def grade_task(task: CodingTask, sandbox_dir: Path, timeout_s: float = 15.0) -> tuple[bool, str]:
    """Run pytest in a subprocess inside sandbox_dir to grade the task deterministically."""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", f"test_{task.filename}", "-q"],
        cwd=str(sandbox_dir),
        capture_output=True,
        text=True,
        timeout=timeout_s,
    )
    output = (proc.stdout + proc.stderr).strip()
    return proc.returncode == 0, output
