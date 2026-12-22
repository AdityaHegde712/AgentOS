# AgentOS SWE-bench-Inspired Task Catalog

Source: [../benchmarks/tasks/catalog.py](../benchmarks/tasks/catalog.py)

Each task materializes a standalone buggy Python module and an immutable `pytest` test file inside an isolated temporary directory. Real LLMs receive only `task` (the description) and `path` (the filename) — never the fix hints — and must use `read_file` and `edit_file` to make `pytest` pass.

---

## 1. `fix-off-by-one-slice` (`pagination.py`)
- **Bug**: `paginate(items, page, page_size)` computes `start = page * page_size` (0-indexed) instead of 1-indexed.
- **Expected Fix**: `start = (page - 1) * page_size`.
- **Grader Checks**: First page (`page=1`), second page (`page=2`), and partial last page (`page=3`).

## 2. `fix-empty-list-mean` (`stats_util.py`)
- **Bug**: `safe_mean([])` raises `ZeroDivisionError`.
- **Expected Fix**: Return `0.0` when `values` is empty.
- **Grader Checks**: Empty list returns `0.0`; `[2.0, 4.0, 6.0]` returns `4.0`.

## 3. `fix-clamp-bounds` (`math_util.py`)
- **Bug**: `clamp(value, low, high)` calls `max(low, min(low, value))`, ignoring `high`.
- **Expected Fix**: `max(low, min(high, value))`.
- **Grader Checks**: Below `low` → `low`, above `high` → `high`, inside range → `value`.

## 4. `fix-dedupe-preserve-order` (`seq_util.py`)
- **Bug**: `dedupe(items)` uses `sorted(set(items))`, destroying first-seen insertion order.
- **Expected Fix**: `list(dict.fromkeys(items))`.
- **Grader Checks**: `['b', 'a', 'b', 'c', 'a']` → `['b', 'a', 'c']`; empty list → `[]`.

## 5. `fix-parse-port-validation` (`net_util.py`)
- **Bug**: `parse_port(raw)` accepts invalid ports (`0`, `70000`).
- **Expected Fix**: Raise `ValueError` when `not 1 <= port <= 65535`.
- **Grader Checks**: `' 8080 '` → `8080`; `'0'` and `'70000'` raise `ValueError`.

## 6. `fix-retry-cap-bound` (`backoff_util.py`)
- **Bug**: `backoff_delay(attempt, base, max_delay)` grows unbounded without capping at `max_delay`.
- **Expected Fix**: `min(base * (2 ** (attempt - 1)), max_delay)`.
- **Grader Checks**: `attempt=1` → `0.5`, `attempt=3` → `2.0`, `attempt=10` → `8.0`.
