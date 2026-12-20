"""Unit tests for the SWE-bench-inspired coding task catalog."""

from pathlib import Path

import pytest

from benchmarks.tasks.catalog import TASKS, CodingTask, grade_task, materialize_task


def test_task_catalog_has_unique_ids() -> None:
    ids = [t.task_id for t in TASKS]
    assert len(ids) == len(set(ids))
    assert len(TASKS) >= 5


@pytest.mark.parametrize("task", TASKS, ids=lambda t: t.task_id)
def test_task_fails_before_edit_and_passes_after(tmp_path: Path, task: CodingTask) -> None:
    materialize_task(task, tmp_path)

    passed_before, _ = grade_task(task, tmp_path)
    assert passed_before is False, f"Task {task.task_id} should fail before edit"

    target = tmp_path / task.filename
    content = target.read_text(encoding="utf-8")
    assert task.find_text in content
    target.write_text(content.replace(task.find_text, task.replace_text, 1), encoding="utf-8")

    passed_after, output = grade_task(task, tmp_path)
    assert passed_after is True, f"Task {task.task_id} failed after edit:\n{output}"
