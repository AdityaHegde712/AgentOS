"""Sandboxed basic file search, read, and edit tools for validating the generic runtime."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agentos.testing.fault_injection import FaultInjector, NoOpFaultInjector


def _resolve_sandboxed(root: Path, rel_path: str) -> Path:
    resolved_root = root.resolve()
    target = (resolved_root / rel_path).resolve()
    if target != resolved_root and resolved_root not in target.parents:
        raise ValueError(f"Path '{rel_path}' escapes sandbox root")
    return target


class SearchFilesTool:
    """Safe, read-only tool that searches for a query string across sandboxed files."""

    name = "search_files"
    is_side_effect = False

    def __init__(self, root_dir: Path, injector: FaultInjector | None = None) -> None:
        self.root_dir = root_dir
        self._injector = injector or NoOpFaultInjector()

    async def execute(self, args: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        self._injector.maybe_fail_before(self.name)
        query = str(args.get("query", ""))
        glob_pattern = str(args.get("glob", "**/*"))
        matches: list[str] = []

        for path in sorted(self.root_dir.glob(glob_pattern)):
            if path.is_file():
                text = path.read_text(encoding="utf-8", errors="ignore")
                if not query or query in text:
                    matches.append(path.relative_to(self.root_dir).as_posix())

        result = {"query": query, "matches": matches}
        self._injector.maybe_fail_after(self.name)
        return result


class ReadFileTool:
    """Safe, read-only tool that reads a file within the sandboxed root."""

    name = "read_file"
    is_side_effect = False

    def __init__(self, root_dir: Path, injector: FaultInjector | None = None) -> None:
        self.root_dir = root_dir
        self._injector = injector or NoOpFaultInjector()

    async def execute(self, args: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        self._injector.maybe_fail_before(self.name)
        rel_path = str(args["path"])
        target = _resolve_sandboxed(self.root_dir, rel_path)
        content = target.read_text(encoding="utf-8")
        result = {"path": rel_path, "content": content}
        self._injector.maybe_fail_after(self.name)
        return result


class EditFileTool:
    """Side-effecting file edit tool with deterministic idempotency-key protection."""

    name = "edit_file"
    is_side_effect = True

    def __init__(
        self,
        root_dir: Path,
        *,
        enforce_idempotency: bool = True,
        injector: FaultInjector | None = None,
    ) -> None:
        self.root_dir = root_dir
        self.enforce_idempotency = enforce_idempotency
        self._injector = injector or NoOpFaultInjector()
        self.applied_keys: dict[str, dict[str, Any]] = {}
        self.edit_count: int = 0

    async def execute(self, args: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        self._injector.maybe_fail_before(self.name)

        if self.enforce_idempotency and idempotency_key in self.applied_keys:
            cached = self.applied_keys[idempotency_key]
            self._injector.maybe_fail_after(self.name)
            return cached

        rel_path = str(args["path"])
        target = _resolve_sandboxed(self.root_dir, rel_path)
        find_text = args.get("find")
        replace_text = str(args.get("replace", ""))

        if find_text is None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(replace_text, encoding="utf-8")
            updated = replace_text
        else:
            existing = target.read_text(encoding="utf-8")
            if str(find_text) not in existing:
                raise ValueError(f"Target text not found in '{rel_path}'")
            updated = existing.replace(str(find_text), replace_text, 1)
            target.write_text(updated, encoding="utf-8")

        self.edit_count += 1
        result = {"path": rel_path, "bytes_written": len(updated.encode("utf-8"))}
        if self.enforce_idempotency:
            self.applied_keys[idempotency_key] = result

        self._injector.maybe_fail_after(self.name)
        return result
