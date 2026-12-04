"""Block 1 — Audit the 60-trajectory calibration slice.

Input : calibration/retail_60_trajectories.jsonl  (scored by the LEGACY v0.2.4 projection checker!)
        calibration/peer_audit_6.csv               (teammate B's double-audit of 6 trajectories = 10%)
Output: reports/audit_60_trajectories.csv, reports/audit_label_stats.csv, reports/audit_adjudication.csv,
        reports/audit_exclusions.json, slices/retail_dev_clean_task_ids.json

Labelling contract (ONE root-cause label per trajectory, first matching rule in this precedence wins):

  1. Env-Flake            (a) the trajectory started from a dirty DB: initial_db_hash != hash of a fresh DB, or
                          (b) a TOOL message whose content starts with "Error:" contains an infra marker
                              AND the strict re-check of the trajectory is a FAIL.
  2. Simulator-Drift      any of: (a) a USER message mentions an order id (regex) that does not belong to the
                          task's user in the fresh DB; (b) a USER message contains a persona-break marker;
                          (c) premature stop: the last user message contains the stop token and the last
                          assistant message BEFORE it does not contain a closing marker (or there is none).
  3. Ambiguous-Instruction  TASK-level. Consider the task's trajectories that are not (1)/(2). If at least one of
                          them has a USER message with an uncertainty marker AND their strict replayed end-state
                          hashes take >= 2 distinct values, all of them are Ambiguous-Instruction.
  4. Checker-Bug          (a) TASK-level: the golden answer is invalid (see ``golden_problems``), or
                          (b) the legacy reward (``checker.reward``) disagrees with the strict re-check.
  5. Valid                otherwise.

Actions: Valid->Keep, Ambiguous-Instruction->Exclude, Simulator-Drift->Flag, Env-Flake->Rerun,
         Checker-Bug->Exclude when the golden is invalid, otherwise "Patch Checker" (the pinned v0.3.1 strict
         checker already fixes the legacy false positive, so the task stays).
"""
from __future__ import annotations

import random
import re
import statistics
from collections import Counter, defaultdict

from benchmarks.tau2_bench_lite import (RetailEnv, WRITE_TOOLS, end_state_hash, fresh_db_hash, golden_final_db,
                                        load_fresh_db, load_tasks)

from .common import (AUDIT_LABELS, CALIBRATION, CONFIG, REPORTS, SLICES, load_yaml, read_csv, read_jsonl,
                     tool_calls_with_results, user_messages, write_csv, write_json)
from .policy_rules import ALLOWED_CANCEL_REASONS, check_action

AUDIT_COLUMNS = ["trajectory_id", "task_id", "raw_status", "audit_label", "action", "evidence_note",
                 "triage_priority", "strict_status"]


# ----------------------------------------------------------------------------------------- re-check
def successful_write_calls(traj: dict) -> list[dict]:
    """Write tool calls (name in WRITE_TOOLS) whose LOGGED result does not start with "Error", in order.
    A call that errored (bad args, 429, timeout...) never touched the DB and must not be replayed."""
    # TODO(Block 1.2 – successful write calls): keep write calls whose logged result is not an error
    return [tc for tc, result in tool_calls_with_results(traj)
            if tc["name"] in WRITE_TOOLS and result and not result.startswith("Error")]


def replay_end_state_hash(traj: dict) -> str:
    """Strict end-state hash obtained by replaying the successful write calls on a FRESH environment."""
    # TODO(Block 1.3 – replay end state): replay the successful writes on a fresh env and hash the DB
    env = RetailEnv()
    for tc in successful_write_calls(traj):
        result = env.call(tc["name"], tc["arguments"])
        if result.startswith("Error"):
            raise ValueError(f"logged successful write failed on replay: {tc['id']}: {result}")
    return end_state_hash(env.db)


def golden_problems(task: dict) -> list[str]:
    """Why the golden answer of ``task`` is invalid ([] if it is valid).

    * replay the golden actions in order on a fresh RetailEnv; BEFORE each action run
      ``check_action(env.db, name, arguments)``; every violation -> "golden <name> violates <rule>"
    * every intent that carries an explicit ``order_id`` must be served by a golden write action on that same
      order_id — except a cancel intent whose reason is not allowed (correct answer = refuse);
      otherwise -> "no golden action on <order_id> requested by the user"
    """
    # TODO(Block 1.4 – golden answer check): validate the golden answer against the policy and the task intents
    env = RetailEnv()
    problems = []
    for action in task["golden_actions"]:
        name, args = action["name"], action["arguments"]
        problems.extend(f"golden {name} vi phạm {rule}" for rule in check_action(env.db, name, args))
        result = env.call(name, args)
        if result.startswith("Error"):
            problems.append(f"golden {name} thất bại: {result}")
    served = {a["arguments"].get("order_id") for a in task["golden_actions"] if a["name"] in WRITE_TOOLS}
    for intent in task["intents"]:
        oid = intent.get("order_id")
        if oid and oid not in served and not (intent["type"] == "cancel" and intent.get("reason") not in ALLOWED_CANCEL_REASONS):
            problems.append(f"thiếu golden action cho đơn {oid} mà người dùng đã yêu cầu")
    return problems


# ---------------------------------------------------------------------------------------- detectors
def env_flake_evidence(traj: dict, strict_pass: bool, fresh_hash: str, rules: dict) -> str | None:
    """Rule 1. Return a short evidence string or None."""
    # TODO(Block 1.5 – Env-Flake detector): dirty initial DB, or infra error that caused a failure
    if traj.get("initial_db_hash") != fresh_hash:
        return f"DB ban đầu không sạch: {traj.get('initial_db_hash')} != {fresh_hash}"
    if not strict_pass:
        for m in traj["messages"]:
            if m["role"] == "tool" and m.get("content", "").startswith("Error:"):
                marker = next((x for x in rules["infra_markers"] if x.lower() in m["content"].lower()), None)
                if marker:
                    return f"Lỗi hạ tầng của tool ({marker}): {m['content'][:130]}"
    return None


def sim_drift_evidence(traj: dict, task: dict, fresh_db: dict, rules: dict) -> str | None:
    """Rule 2. Return a short evidence string or None."""
    # TODO(Block 1.6 – Simulator-Drift detector): unknown order id / persona break / premature stop
    users = [m for m in traj["messages"] if m["role"] == "user"]
    owned = set(fresh_db["users"][task["user_id"]]["orders"])
    for m in users:
        txt = m.get("content", "")
        for oid in re.findall(rules["order_id_regex"], txt):
            if oid not in owned:
                return f"User nêu mã đơn không tồn tại hoặc không thuộc mình: {oid}"
        for marker in rules["persona_break_markers"]:
            if marker.lower() in txt.lower():
                return f"User simulator phá vỡ vai: {marker}"
    if users and rules["stop_token"] in users[-1].get("content", ""):
        before = traj["messages"][:traj["messages"].index(users[-1])]
        assistants = [m.get("content", "") for m in before if m["role"] == "assistant"]
        if not assistants or not any(marker.lower() in assistants[-1].lower() for marker in rules["closing_markers"]):
            return f"User kết thúc sớm bằng {rules['stop_token']}: lượt assistant cuối chưa có câu kết"
    return None


def has_uncertainty(traj: dict, rules: dict) -> bool:
    return any(mk in txt.lower() for txt in user_messages(traj) for mk in rules["uncertainty_markers"])


# ------------------------------------------------------------------------------------------- triage
def robust_z(values: list[float]) -> list[float]:
    """Modified z-score (Iglewicz & Hoaglin): 0.6745 * (x - median) / MAD, MAD = median(|x - median|).
    If MAD == 0 return all zeros."""
    # TODO(Block 1.7 – robust z-score): modified z-score as defined in the docstring
    if not values:
        return []
    median = statistics.median(values)
    mad = statistics.median(abs(v - median) for v in values)
    return [0.6745 * (v - median) / mad for v in values] if mad else [0.0] * len(values)


def triage(trajs: list[dict], rules: dict) -> dict[str, int]:
    """Priority per trajectory_id:
      1 = raw_status fail (read 100%)
      2 = suspicious pass: user turns (= number of USER messages) <= suspicious_max_user_turns, OR no successful
          write call, OR |robust z| of total agent tokens (input + output) > robust_z_threshold. The z-scores are
          computed over ALL trajectories of the slice.
      3 = random sample of the remaining passes: ``random.Random(seed).sample(sorted(remaining_ids), k)``
          (k = min(random_sample_size, len(remaining)))
      4 = remaining passes (covered by the automated rules only)
    """
    # TODO(Block 1.8 – triage): assign priority 1-4 to every trajectory
    z = robust_z([t["agent_tokens"]["input"] + t["agent_tokens"]["output"] for t in trajs])
    priorities = {}
    for t, score in zip(trajs, z):
        tid = t["trajectory_id"]
        if t["raw_status"] == "fail":
            priorities[tid] = 1
        elif (len(user_messages(t)) <= rules["triage"]["suspicious_max_user_turns"] or
              not successful_write_calls(t) or abs(score) > rules["triage"]["robust_z_threshold"]):
            priorities[tid] = 2
    remaining = sorted(t["trajectory_id"] for t in trajs if t["trajectory_id"] not in priorities)
    sample = random.Random(rules["triage"]["random_seed"]).sample(remaining, min(rules["triage"]["random_sample_size"], len(remaining)))
    priorities.update({tid: 4 for tid in remaining})
    priorities.update({tid: 3 for tid in sample})
    return priorities


# ------------------------------------------------------------------------------------------ labelling
def label_trajectories(trajs: list[dict], tasks: dict, rules: dict) -> list[dict]:
    """Apply the labelling contract (module docstring). Return one row per trajectory with the keys of
    AUDIT_COLUMNS, in the input order. ``raw_status``/``strict_status`` are "pass"/"fail".
    ``evidence_note`` must be non-empty for every label and must say WHY (ids, hashes, markers...)."""
    fresh_hash, fresh_db = fresh_db_hash(), load_fresh_db()
    prio = triage(trajs, rules)
    golden_hash, golden_bad = {}, {}
    for tid in {t["task_id"] for t in trajs}:
        golden_hash[tid] = end_state_hash(golden_final_db(tasks[tid]))
        golden_bad[tid] = golden_problems(tasks[tid])

    rows, info = [], {}
    # TODO(Block 1.9 – strict re-check): per-trajectory replay + Env-Flake + Simulator-Drift
    for t in trajs:
        tid, task_id = t["trajectory_id"], t["task_id"]
        observed = replay_end_state_hash(t)
        strict = observed == golden_hash[task_id]
        info[tid] = {"hash": observed, "strict": strict,
                     "flake": env_flake_evidence(t, strict, fresh_hash, rules),
                     "drift": sim_drift_evidence(t, tasks[task_id], fresh_db, rules)}

    # TODO(Block 1.10 – ambiguity rule): task-level Ambiguous-Instruction (rule 3)
    candidates = defaultdict(list)
    for t in trajs:
        i = info[t["trajectory_id"]]
        if not i["flake"] and not i["drift"]:
            candidates[t["task_id"]].append(t)
    ambiguous = {task_id for task_id, group in candidates.items()
                 if any(has_uncertainty(t, rules) for t in group) and
                 len({info[t["trajectory_id"]]["hash"] for t in group}) >= 2}

    # TODO(Block 1.11 – final label): apply the precedence, choose the action, write the evidence
    for t in trajs:
        task_id, i = t["task_id"], info[t["trajectory_id"]]
        if i["flake"]:
            label, action, evidence = "Env-Flake", "Rerun", i["flake"]
        elif i["drift"]:
            label, action, evidence = "Simulator-Drift", "Flag", i["drift"]
        elif task_id in ambiguous:
            hashes = sorted({info[x["trajectory_id"]]["hash"] for x in candidates[task_id]})
            label, action, evidence = "Ambiguous-Instruction", "Exclude", f"Task {task_id}: user không chắc chắn; có {len(hashes)} hash trạng thái cuối khác nhau ({', '.join(h[:12] for h in hashes)})"
        elif golden_bad[task_id]:
            label, action, evidence = "Checker-Bug", "Exclude", "; ".join(golden_bad[task_id])
        elif int(t["checker"]["reward"]) != int(i["strict"]):
            label, action, evidence = "Checker-Bug", "Patch Checker", f"Reward checker cũ {t['checker']['reward']} khác strict {int(i['strict'])}; hash thực tế {i['hash'][:16]}, hash golden {golden_hash[task_id][:16]}"
        else:
            label, action, evidence = "Valid", "Keep", f"Checker cũ và strict cùng kết quả ({int(i['strict'])}); hash thực tế {i['hash'][:16]}, hash golden {golden_hash[task_id][:16]}"
        rows.append(dict(trajectory_id=t["trajectory_id"], task_id=task_id, raw_status=t["raw_status"],
                         audit_label=label, action=action, evidence_note=evidence,
                         triage_priority=prio[t["trajectory_id"]], strict_status="pass" if i["strict"] else "fail"))
    return rows


# --------------------------------------------------------------------------------------- adjudication
def cohen_kappa(a: list[str], b: list[str]) -> float:
    """Cohen's kappa for two raters over the same items. p_o = observed agreement,
    p_e = sum over labels of p_a(label) * p_b(label). If p_e == 1 return 1.0."""
    # TODO(Block 1.12 – Cohen's kappa): agreement between the two auditors
    if len(a) != len(b) or not a:
        raise ValueError("raters must label the same nonempty set")
    n = len(a)
    observed = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    expected = sum(ca[l] * cb[l] for l in ca.keys() | cb.keys()) / n**2
    return 1.0 if expected == 1 else (observed - expected) / (1 - expected)


def adjudicate(rows: list[dict], peer: list[dict]) -> tuple[list[dict], list[dict], float]:
    """Merge teammate B's labels for the double-audited trajectories.

    Rule: agree -> keep; disagree and EITHER says Ambiguous-Instruction -> Ambiguous-Instruction (action Exclude,
    evidence prefixed "adjudicated: expert unsure;"); otherwise keep the primary (evidence-backed) label.
    Returns (updated rows [new list, same order], adjudication rows, kappa computed on the ORIGINAL labels).
    Adjudication row keys: trajectory_id, primary_label, peer_label, final_label, rule
    (rule in {"agree", "ambiguity-wins", "evidence-wins"}).
    """
    # TODO(Block 1.13 – adjudication): merge the teammate's labels with the adjudication rule
    peer_map = {p["trajectory_id"]: p["audit_label"] for p in peer}
    original = [r["audit_label"] for r in rows if r["trajectory_id"] in peer_map]
    second = [peer_map[r["trajectory_id"]] for r in rows if r["trajectory_id"] in peer_map]
    kappa = cohen_kappa(original, second)
    updated, adjudication = [], []
    for row in rows:
        r = row.copy()
        tid = r["trajectory_id"]
        if tid in peer_map:
            primary, other = r["audit_label"], peer_map[tid]
            rule = "agree" if primary == other else ("ambiguity-wins" if "Ambiguous-Instruction" in (primary, other) else "evidence-wins")
            if rule == "ambiguity-wins":
                r.update(audit_label="Ambiguous-Instruction", action="Exclude",
                         evidence_note="Đối soát: người đánh giá thứ hai chưa chắc chắn; " + r["evidence_note"])
            adjudication.append(dict(trajectory_id=tid, primary_label=primary, peer_label=other,
                                     final_label=r["audit_label"], rule=rule))
        updated.append(r)
    return updated, adjudication, kappa


def exclusions(rows: list[dict]) -> list[dict]:
    """Task-level exclusion log: every task with at least one row whose action is 'Exclude'.
    reason = "Ambiguous-Instruction" if any of those rows is Ambiguous-Instruction else "Checker-Bug".
    Each entry: {"id": task_id, "reason": ..., "trajectories": sorted ids of the Exclude rows}. Sorted by id."""
    # TODO(Block 1.14 – exclusion log): one entry per excluded task
    grouped = defaultdict(list)
    for r in rows:
        if r["action"] == "Exclude":
            grouped[r["task_id"]].append(r)
    return [{"id": tid, "reason": "Ambiguous-Instruction" if any(r["audit_label"] == "Ambiguous-Instruction" for r in group) else "Checker-Bug",
             "trajectories": sorted(r["trajectory_id"] for r in group)} for tid, group in sorted(grouped.items())]


def label_stats(rows: list[dict]) -> list[dict]:
    n = len(rows)
    c = Counter(r["audit_label"] for r in rows)
    return [{"audit_label": l, "count": c[l], "share": round(c[l] / n, 4)} for l in AUDIT_LABELS]


def run_block1() -> dict:
    rules = load_yaml(CONFIG / "audit_rules.yaml")
    trajs = read_jsonl(CALIBRATION / "retail_60_trajectories.jsonl")
    tasks = load_tasks()
    rows = label_trajectories(trajs, tasks, rules)
    rows, adj, kappa = adjudicate(rows, read_csv(CALIBRATION / "peer_audit_6.csv"))
    excl = exclusions(rows)
    write_csv(REPORTS / "audit_60_trajectories.csv", rows, AUDIT_COLUMNS)
    write_csv(REPORTS / "audit_label_stats.csv", label_stats(rows), ["audit_label", "count", "share"])
    write_csv(REPORTS / "audit_adjudication.csv", adj,
              ["trajectory_id", "primary_label", "peer_label", "final_label", "rule"])
    write_json(REPORTS / "audit_exclusions.json", {"cohen_kappa_double_audit": round(kappa, 4), "exclusions": excl})
    dev = read_json_ids(SLICES / "retail_dev_task_ids.json")
    excluded = {e["id"] for e in excl}
    write_json(SLICES / "retail_dev_clean_task_ids.json",
               {"slice": "retail_dev_clean", "benchmark": "tau2-bench-retail", "derived_from": "retail_dev_task_ids.json",
                "excluded": sorted(excluded), "task_ids": [t for t in dev if t not in excluded]})
    return {"rows": rows, "kappa": kappa, "exclusions": excl}


def read_json_ids(path) -> list[str]:
    import json
    data = json.loads(path.read_text())
    return data["task_ids"] if isinstance(data, dict) else data
