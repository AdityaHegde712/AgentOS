from benchmarks.run_suite import _quota_off, _quota_on, mixed_workload, percentile, uniform_workload
from benchmarks.sim import BACKOFF, IMMEDIATE, SimConfig, run_sim


def _run(**kw):
    kw.setdefault("runs", uniform_workload(50))
    return run_sim(SimConfig(**kw))


def test_deterministic_for_same_seed():
    a = _run(failure_model="random_20pct", seed=3)
    b = _run(failure_model="random_20pct", seed=3)
    assert (a.latencies, a.cost_usd, a.duplicates) == (b.latencies, b.cost_usd, b.duplicates)


def test_no_failures_completes_everything_without_duplicates():
    r = _run(failure_model="none")
    assert r.completed == r.total == 50 and r.duplicates == 0


def test_idempotency_prevents_duplicates_under_lost_reply():
    on = _run(failure_model="lost_reply", idempotency=True)
    off = _run(failure_model="lost_reply", idempotency=False)
    assert on.duplicates == 0
    assert off.duplicates > 0


def test_llm_replay_saves_llm_calls():
    on = _run(failure_model="random_20pct", llm_replay=True)
    off = _run(failure_model="random_20pct", llm_replay=False)
    assert on.llm_calls == 50 * 3  # exactly one LLM call per step
    assert off.llm_calls > on.llm_calls


def test_immediate_retry_cannot_outlast_outage_but_backoff_can():
    imm = _run(failure_model="outage_10s", retry=IMMEDIATE)
    back = _run(failure_model="outage_10s", retry=BACKOFF)
    assert imm.completed == 0
    assert back.completed > 0


def test_round_robin_improves_median_on_mixed_workload():
    runs = mixed_workload(100, seed=1)
    fifo = run_sim(SimConfig(runs=runs, scheduling="fifo"))
    rr = run_sim(SimConfig(runs=runs, scheduling="rr"))
    assert percentile(rr.latencies, 50) < percentile(fifo.latencies, 50)


def test_quota_paces_burst_without_rejections():
    import random

    _, rejected, _ = _quota_off(random.Random(0), 200)
    assert rejected > 0
    lat = _quota_on(200)
    assert len(lat) == 200 and max(lat) > 10  # 200 calls at 10/s take ~19s
