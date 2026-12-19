"""Virtual-time model of the AgentOS turn loop (W1-W8) used by the benchmark suite.

This is a *model*, not the real runner: time is virtual (fast, deterministic) and the
queue/worker behaviour is simulated. It reuses Track A's real ``RetryPolicy`` and fault
injectors so failure behaviour matches the runtime's building blocks. Swap ``run_sim`` for
a driver of the real runner once it lands.
"""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field

from agentos.core.retry import RetryPolicy
from agentos.testing.fault_injection import (
    InjectedFailureError,
    LostReplyInjector,
    OutageInjector,
    RandomFailureInjector,
)

LLM_LATENCY_S = 0.05
TOOL_LATENCY_S = 0.02
LLM_COST_USD = 0.002  # matches SimulatedLLMAdapter default

FAILURE_MODELS = ("random_20pct", "outage_10s", "lost_reply")
IMMEDIATE = RetryPolicy(max_attempts=6, immediate=True)
BACKOFF = RetryPolicy(max_attempts=6, base_delay_s=0.5, max_delay_s=16.0, jitter=True)


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def make_injector(model: str, clock: Clock, seed: int):
    if model == "random_20pct":
        return RandomFailureInjector(0.2, seed=seed)
    if model == "outage_10s":
        return OutageInjector(10.0, clock=clock)
    if model == "lost_reply":
        return LostReplyInjector(0.2, seed=seed)
    if model == "none":
        return None
    raise ValueError(f"unknown failure model {model}")


@dataclass
class Run:
    run_id: int
    arrival: float
    num_steps: int
    next_step: int = 0
    attempt: int = 1
    done_at: float | None = None
    failed: bool = False
    saved_plans: set[int] = field(default_factory=set)


@dataclass
class SimResult:
    latencies: list[float]
    completed: int
    total: int
    duplicates: int
    cost_usd: float
    llm_calls: int


@dataclass
class SimConfig:
    runs: list[tuple[float, int]]  # (arrival_time, num_steps)
    workers: int = 4
    retry: RetryPolicy = BACKOFF
    idempotency: bool = True
    llm_replay: bool = True
    scheduling: str = "rr"  # "fifo" | "rr"
    failure_model: str = "none"
    seed: int = 0


def run_sim(cfg: SimConfig) -> SimResult:
    rng = random.Random(cfg.seed)
    clock = Clock()
    injector = make_injector(cfg.failure_model, clock, cfg.seed)
    runs = [Run(i, a, n) for i, (a, n) in enumerate(cfg.runs)]
    queue: deque[tuple[float, Run]] = deque((r.arrival, r) for r in runs)
    workers = [0.0] * cfg.workers
    effects: dict[str, int] = {}
    cost = 0.0
    llm_calls = 0

    def attempt_step(run: Run, t: float) -> tuple[float, float | None]:
        """One attempt at the current step. Returns (end_time, retry_delay or None)."""
        nonlocal cost, llm_calls
        step = run.next_step
        key = f"run{run.run_id}-step{step + 1}"
        if not (cfg.llm_replay and step in run.saved_plans):
            t += LLM_LATENCY_S
            cost += LLM_COST_USD
            llm_calls += 1
            run.saved_plans.add(step)
        t += TOOL_LATENCY_S
        clock.now = t
        try:
            if injector:
                injector.maybe_fail_before(key)
            if not (cfg.idempotency and key in effects):
                effects[key] = effects.get(key, 0) + 1
            if injector:
                injector.maybe_fail_after(key)
        except InjectedFailureError:
            if run.attempt >= cfg.retry.max_attempts:
                run.failed = True
                return t, None
            delay = cfg.retry.compute_delay(run.attempt, rng)
            run.attempt += 1
            return t, delay
        run.next_step += 1
        run.attempt = 1
        return t, None

    while queue:
        w = min(range(len(workers)), key=workers.__getitem__)
        t = workers[w]
        idx = next((i for i, (ready, _) in enumerate(queue) if ready <= t), None)
        if idx is None:
            idx = min(range(len(queue)), key=lambda i: queue[i][0])
            t = queue[idx][0]
        _, run = queue[idx]
        del queue[idx]
        ready_at = None
        if cfg.scheduling == "fifo":
            # The worker owns the run until it finishes, so backoff sleeps block the worker.
            while run.next_step < run.num_steps and not run.failed:
                t, delay = attempt_step(run, t)
                if delay:
                    t += delay
        else:
            # Turn-based: one attempt per turn; a retry is re-enqueued with a delay and
            # does not hold a worker.
            t, delay = attempt_step(run, t)
            ready_at = t + (delay or 0.0)
        workers[w] = t
        if run.failed:
            continue
        if run.next_step >= run.num_steps:
            run.done_at = t
        else:
            queue.append((ready_at if ready_at is not None else t, run))

    done = [r for r in runs if r.done_at is not None]
    return SimResult(
        latencies=[r.done_at - r.arrival for r in done],
        completed=len(done),
        total=len(runs),
        duplicates=sum(max(0, c - 1) for c in effects.values()),
        cost_usd=cost,
        llm_calls=llm_calls,
    )


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return float("nan")
    s = sorted(values)
    k = (len(s) - 1) * pct / 100
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)
