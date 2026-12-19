"""Run the AgentOS benchmark suite and write docs/BENCHMARK_REPORT.md.

Usage: python -m benchmarks.run_suite [--seeds 5] [--runs 100] [--out docs/BENCHMARK_REPORT.md]

Everything runs on the virtual-time model in ``benchmarks.sim`` (deterministic per seed).
"""

from __future__ import annotations

import argparse
import datetime as dt
import random
from dataclasses import dataclass
from pathlib import Path

from benchmarks.sim import (
    BACKOFF,
    FAILURE_MODELS,
    IMMEDIATE,
    LLM_COST_USD,
    TOOL_LATENCY_S,
    SimConfig,
    percentile,
    run_sim,
)

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "docs" / "BENCHMARK_TEMPLATE.md"


@dataclass
class Row:
    experiment: str
    policy: str
    failure_model: str
    completion: float
    p50_ms: float
    p95_ms: float
    duplicates: int
    avg_cost: float

    def md(self) -> str:
        return (
            f"| {self.experiment} | {self.policy} | `{self.failure_model}` | "
            f"{self.completion * 100:.1f}% | {self.p50_ms:.0f} | {self.p95_ms:.0f} | "
            f"{self.duplicates} | {self.avg_cost:.4f} |"
        )


def aggregate(experiment, policy, model, results, *, extra_cost: float = 0.0) -> Row:
    lat = [x for r in results for x in r.latencies]
    total = sum(r.total for r in results)
    return Row(
        experiment,
        policy,
        model,
        sum(r.completed for r in results) / total,
        percentile(lat, 50) * 1000,
        percentile(lat, 95) * 1000,
        sum(r.duplicates for r in results),
        (sum(r.cost_usd for r in results) + extra_cost) / total,
    )


def uniform_workload(n: int, steps: int = 3) -> list[tuple[float, int]]:
    return [(i * 0.05, steps) for i in range(n)]


def mixed_workload(n: int, seed: int) -> list[tuple[float, int]]:
    """80% light (2-step) and 20% heavy (30-step) runs arriving within the first second."""
    rng = random.Random(seed)
    return sorted((rng.uniform(0, 1.0), 30 if rng.random() < 0.2 else 2) for _ in range(n))


def sweep(experiment, variants, models, seeds, n, workload="uniform") -> list[Row]:
    rows = []
    for model in models:
        for label, overrides in variants:
            results = []
            for seed in range(seeds):
                runs = mixed_workload(n, seed) if workload == "mixed" else uniform_workload(n)
                results.append(
                    run_sim(SimConfig(runs=runs, failure_model=model, seed=seed, **overrides))
                )
            rows.append(aggregate(experiment, label, model, results))
    return rows


def exp_retry(seeds, n):
    return sweep(
        "1. Retry",
        [("immediate", {"retry": IMMEDIATE}), ("exp backoff + jitter", {"retry": BACKOFF})],
        FAILURE_MODELS,
        seeds,
        n,
    )


def exp_idempotency(seeds, n):
    return sweep(
        "2. Idempotency",
        [("keys ON", {"idempotency": True}), ("keys OFF", {"idempotency": False})],
        FAILURE_MODELS,
        seeds,
        n,
    )


def exp_replay(seeds, n):
    return sweep(
        "3. LLM replay",
        [("replay ON", {"llm_replay": True}), ("replay OFF", {"llm_replay": False})],
        FAILURE_MODELS,
        seeds,
        n,
    )


def exp_scheduling(seeds, n):
    return sweep(
        "4. Scheduling (2 vs 30-step mix)",
        [("FIFO", {"scheduling": "fifo"}), ("round-robin", {"scheduling": "rr"})],
        FAILURE_MODELS,
        seeds,
        n,
        workload="mixed",
    )


# --- Quota burst: 200 calls at t=0 against a downstream that serves 10 calls per 1s window.
DOWNSTREAM_LIMIT_PER_S = 10


def _quota_off(rng: random.Random, calls: int):
    served: dict[int, int] = {}
    pending = [(0.0, i, 1) for i in range(calls)]
    latencies, rejected, failed = [], 0, 0
    while pending:
        pending.sort()
        t, i, attempt = pending.pop(0)
        window = int(t)
        if served.get(window, 0) < DOWNSTREAM_LIMIT_PER_S:
            served[window] = served.get(window, 0) + 1
            latencies.append(t + TOOL_LATENCY_S)
        else:
            rejected += 1  # downstream 429
            if attempt >= BACKOFF.max_attempts:
                failed += 1
            else:
                pending.append((t + BACKOFF.compute_delay(attempt, rng), i, attempt + 1))
    return latencies, rejected, failed


def _quota_on(calls: int, capacity: int = 10, rate: float = 10.0):
    """Burst of ``calls`` at t=0: the first ``capacity`` go at once, then one per 1/rate s."""
    return [max(0.0, (i - capacity + 1) / rate) + TOOL_LATENCY_S for i in range(calls)]


def exp_quota(seeds, n):
    calls = 200
    off_lat, off_429, off_fail = [], 0, 0
    for seed in range(seeds):
        lat, rej, fail = _quota_off(random.Random(seed), calls)
        off_lat += lat
        off_429 += rej
        off_fail += fail
    on_lat = [x for _ in range(seeds) for x in _quota_on(calls)]
    total = calls * seeds
    cost = LLM_COST_USD
    return [
        Row(
            "5. Quota burst (200 calls, limit 10/s)",
            f"quota OFF ({off_429 // seeds} 429s/seed)",
            "burst",
            1 - off_fail / total,
            percentile(off_lat, 50) * 1000,
            percentile(off_lat, 95) * 1000,
            0,
            cost,
        ),
        Row(
            "5. Quota burst (200 calls, limit 10/s)",
            "token bucket 10 cap, 10/s (0 429s)",
            "burst",
            1.0,
            percentile(on_lat, 50) * 1000,
            percentile(on_lat, 95) * 1000,
            0,
            cost,
        ),
    ]


# --- Lease tuning: single-step runs, 10% worker crash, step duration ~ Exp(mean 3s).
def _lease(rng: random.Random, n: int, visibility: float, heartbeat: float | None):
    lat, dups = [], 0
    for _ in range(n):
        d = min(rng.expovariate(1 / 3.0), 60.0)
        crash = rng.random() < 0.10
        hb_works = heartbeat is not None and heartbeat < visibility
        if not crash:
            lat.append(d)
            if not hb_works and d > visibility:
                dups += 1  # message reappears mid-step; second worker repeats the effect
            continue
        c = rng.uniform(0, d)
        last_beat = (c // heartbeat) * heartbeat if hb_works else 0.0
        reappear = last_beat + visibility
        effect_applied = rng.random() < 0.5  # crash after tool call but before DB write
        dups += 1 if effect_applied else 0
        lat.append(max(reappear, c) + min(rng.expovariate(1 / 3.0), 60.0))
    return lat, dups


def exp_lease(seeds, n):
    rows = []
    for vis in (10, 30, 120):
        for hb in (None, vis / 3):
            lat, dups = [], 0
            for seed in range(seeds):
                ls, ds = _lease(random.Random(seed), n, vis, hb)
                lat += ls
                dups += ds
            label = f"visibility {vis}s, " + (f"heartbeat {hb:.0f}s" if hb else "no heartbeat")
            rows.append(
                Row(
                    "6. Lease tuning (idempotency OFF)",
                    label,
                    "crash_10pct",
                    1.0,
                    percentile(lat, 50) * 1000,
                    percentile(lat, 95) * 1000,
                    dups,
                    LLM_COST_USD,
                )
            )
    return rows


def render(rows: list[Row], seeds: int, n: int) -> str:
    text = TEMPLATE.read_text(encoding="utf-8")
    text = text.replace("`<seed>`", f"`0..{seeds - 1}`").replace("`<n>`", f"`{n}`")
    text = text.replace("`<date>`", f"`{dt.date.today().isoformat()}`")
    lines = text.splitlines()
    out = []
    for line in lines:
        if line.startswith("| `<experiment>`"):
            out.extend(r.md() for r in rows)
        else:
            out.append(line)
    out += [
        "- Results come from the virtual-time model in `benchmarks/sim.py`, not the live runner.",
        "- Latencies are virtual ms; duplicates are summed and cost averaged over all seeds.",
        "- Percentiles cover completed runs only; failed runs show up in Completion Rate.",
        "- Round-robin retries are re-enqueued with a delay; FIFO workers block during backoff.",
        "- The quota experiment models the bucket analytically; the real Lua script is unit-tested.",
        "- Regenerate: `python -m benchmarks.run_suite`.",
    ]
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--runs", type=int, default=100)
    ap.add_argument("--out", default=str(ROOT / "docs" / "BENCHMARK_REPORT.md"))
    a = ap.parse_args()
    rows: list[Row] = []
    for exp in (exp_retry, exp_idempotency, exp_replay, exp_scheduling, exp_quota, exp_lease):
        rows += exp(a.seeds, a.runs)
    Path(a.out).write_text(render(rows, a.seeds, a.runs), encoding="utf-8", newline="\n")
    print(f"wrote {a.out} ({len(rows)} rows)")


if __name__ == "__main__":
    main()
