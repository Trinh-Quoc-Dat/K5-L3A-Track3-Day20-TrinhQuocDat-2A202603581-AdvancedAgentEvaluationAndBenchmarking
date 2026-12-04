"""Block 3.3 — 5-bucket MECE failure breakdown of the dev-baseline run.

Every FAILED trial (final attempt status 'fail' or 'error') gets exactly ONE bucket: the first rule that fires.

  5a Harness / Infra Error        status == 'error' OR termination_reason in {'infra_error', 'max_turns'}
  4 Simulator / Ambiguity Breakdown   audit.sim_drift_evidence(...) fires OR audit.has_uncertainty(...)
  2 Tool Schema / Arg Error       a WRITE tool call returned "Error: ..." and no LATER call to the same tool name
                                  succeeded (the agent never recovered)
  1 Policy / Reasoning Violation  replaying the successful write calls in order on a fresh env, at least one
                                  violates policy_rules.check_action (evaluated on the DB *before* that call)
  5b Harness / Infra Error        some TOOL message contains "[truncated by harness]" AND the trajectory has no
                                  successful write call (the agent never saw the data it needed)
  3 Context / State Tracking Loss  the agent performed FEWER successful write calls than the golden answer has,
                                  or wrote to an order that no golden action touches
  Other                           none of the above (should stay < 15 %)

Evaluation order: 5a -> 4 -> 2 -> 1 -> 5b -> 3 -> Other (MECE by construction).
"""
from __future__ import annotations

from collections import Counter

from benchmarks.tau2_bench_lite import RetailEnv, WRITE_TOOLS, load_fresh_db

from . import audit
from .common import FAILURE_BUCKETS, OTHER_BUCKET, tool_calls_with_results
from .ofat import final_attempts
from .policy_rules import check_action

TRUNC = "[truncated by harness]"


def classify_failure(rec: dict, task: dict, rules: dict, fresh_db: dict | None = None) -> tuple[str, str]:
    """Return (bucket, evidence) for ONE failed final attempt."""
    fresh_db = fresh_db or load_fresh_db()
    calls = tool_calls_with_results(rec)
    good_writes = audit.successful_write_calls(rec)
    # TODO(Block 3.8 – failure rules: infra & simulator): rules 5a and 4
    if rec["status"] == "error" or rec.get("termination_reason") in ("infra_error", "max_turns"):
        return FAILURE_BUCKETS[4], f"Trạng thái={rec['status']}, lý do kết thúc={rec.get('termination_reason')}"
    drift = audit.sim_drift_evidence(rec, task, fresh_db, rules)
    if drift or audit.has_uncertainty(rec, rules):
        return FAILURE_BUCKETS[3], drift or "User bày tỏ sự không chắc chắn"
    # TODO(Block 3.9 – failure rule: tool error): rule 2 (unrecovered tool error)
    for index, (tc, result) in enumerate(calls):
        if tc["name"] in WRITE_TOOLS and result.startswith("Error:") and not any(
                later["name"] == tc["name"] and not response.startswith("Error")
                for later, response in calls[index+1:]):
            return FAILURE_BUCKETS[1], f"Lỗi {tc['name']} chưa được khắc phục: {result[:150]}"
    # TODO(Block 3.10 – failure rule: policy): rule 1 (replay, check before applying each write)
    env = RetailEnv()
    for tc in good_writes:
        violations = check_action(env.db, tc["name"], tc["arguments"])
        if violations:
            return FAILURE_BUCKETS[0], f"{tc['name']} vi phạm {', '.join(violations)} trên đơn {tc['arguments'].get('order_id')}"
        env.call(tc["name"], tc["arguments"])
    # TODO(Block 3.11 – failure rules: truncation & state): rule 5b, rule 3, else Other
    if not good_writes and any(m["role"] == "tool" and TRUNC in m.get("content", "") for m in rec["messages"]):
        return FAILURE_BUCKETS[4], "Harness cắt ngắn kết quả tool; chưa có write thành công"
    golden_orders = {a["arguments"].get("order_id") for a in task["golden_actions"]}
    if len(good_writes) < len(task["golden_actions"]) or any(tc["arguments"].get("order_id") not in golden_orders for tc in good_writes):
        return FAILURE_BUCKETS[2], f"Write thành công {len(good_writes)} so với golden {len(task['golden_actions'])}; sai đơn={any(tc['arguments'].get('order_id') not in golden_orders for tc in good_writes)}"
    return OTHER_BUCKET, "Trạng thái cuối strict thất bại nhưng không khớp các quy tắc lỗi trước đó"


def failure_breakdown(records: list[dict], tasks: dict, rules: dict) -> list[dict]:
    """One row per failed trial, sorted by (task_id, trial): task_id, trial, attempt, status, bucket, evidence."""
    fresh = load_fresh_db()
    rows = []
    for (tid, trial), r in sorted(final_attempts(records).items()):
        if r["status"] == "pass":
            continue
        bucket, ev = classify_failure(r, tasks[tid], rules, fresh)
        rows.append({"task_id": tid, "trial": trial, "attempt": r["attempt"], "status": r["status"],
                     "bucket": bucket, "evidence": ev})
    return rows


def prioritise(rows: list[dict], leverage: dict[str, float]) -> list[dict]:
    """Frequency x Fix-Leverage matrix. One row per bucket in FAILURE_BUCKETS + [OTHER_BUCKET] with keys
    bucket, count, share (= count / total failures, round 4), leverage, priority_score (= share * leverage,
    round 4), rank (1 = highest score; ties broken by higher count, then bucket name). Sorted by rank."""
    # TODO(Block 3.12 – prioritisation): Frequency x Fix-Leverage ranking
    counts = Counter(r["bucket"] for r in rows)
    n = len(rows)
    out = [{"bucket": b, "count": counts[b], "share": round(counts[b]/n, 4) if n else 0.0,
            "leverage": leverage[b], "priority_score": round((counts[b]/n)*leverage[b], 4) if n else 0.0}
           for b in FAILURE_BUCKETS + [OTHER_BUCKET]]
    out.sort(key=lambda r: (-r["priority_score"], -r["count"], r["bucket"]))
    for i, r in enumerate(out, 1):
        r["rank"] = i
    return out
