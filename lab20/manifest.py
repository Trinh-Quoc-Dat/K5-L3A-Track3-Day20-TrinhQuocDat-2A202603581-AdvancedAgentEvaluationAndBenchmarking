"""Block 3.4 — build, validate and freeze baseline_manifest.yaml (Gate 4)."""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from .common import BENCH_DIR, CONFIG, HARNESS_DIR, ROOT, SLICES, load_yaml
from .preflight import check_lockfile, sha256_file, tree_sha256, verify_harness_pin

SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ICT = timezone(timedelta(hours=7))


def harness_commit_sha(path: Path = HARNESS_DIR) -> dict:
    """Commit SHA of the team harness.
    * inside a git work tree whose top level is this lab folder: ``git rev-parse HEAD`` + ``dirty`` =
      tracked content differs from HEAD or untracked files exist under the harness, source "git";
      compare content rather than index stat so a Windows LF/CRLF checkout cannot mark the pinned release dirty;
    * otherwise (e.g. a zip hand-out, or the lab unpacked inside some unrelated outer repository whose HEAD says
      nothing about this harness): sha1 of the tree_sha256 string of the harness folder, source "content-sha1",
      dirty False.
    Return {"sha": 40-hex, "source": ..., "dirty": bool}."""
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=path, capture_output=True, text=True,
                             check=True).stdout.strip()
        if Path(top).resolve() != ROOT.resolve():
            raise subprocess.CalledProcessError(1, "git")
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True,
                             check=True).stdout.strip()
        diff = subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "."], cwd=path,
                              capture_output=True, check=False)
        untracked = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "--", "."],
                                   cwd=path, capture_output=True, text=True, check=True).stdout.strip()
        dirty = diff.returncode != 0 or bool(untracked)
        if SHA1_RE.match(sha):
            return {"sha": sha, "source": "git", "dirty": dirty}
    except (OSError, subprocess.CalledProcessError):
        pass
    return {"sha": hashlib.sha1(tree_sha256(path).encode()).hexdigest(), "source": "content-sha1", "dirty": False}


def compute_budget_cap(full_run_cost_usd: float, sprint_plan: dict) -> float:
    """Hard budget cap for N21-N23 = full_run_cost x (sum of sprint full_runs + regression_runs) x (1 + safety_margin),
    rounded UP to the next cent (beware float noise: round to 6 decimals before the ceiling)."""
    # TODO(Block 3.13 – budget cap N21-N23): round up to the cent without float noise
    runs = sum(v["full_runs"] for v in sprint_plan["sprints"].values()) + sprint_plan["regression_runs"]
    amount = round(full_run_cost_usd * runs * (1 + sprint_plan["safety_margin"]), 6)
    return math.ceil(amount * 100 - 1e-9) / 100


def build_manifest(team_name: str, baseline: dict, exclusions: list[dict], k: int, n_trials: int,
                   harness: str = "team", simulator: str = "ref", model: str = "team",
                   frozen_at: str | None = None) -> dict:
    """Assemble the manifest following the template in the lab guide (same keys, same order).

    * benchmark.repo_commit_sha  <- PIN.json commit_sha (only if the tree hash still matches PIN.json, else raise)
    * benchmark.task_ids_sha256  <- sha256 of the ORIGINAL slices/retail_dev_task_ids.json (must match SHA256SUMS)
    * benchmark.total_tasks      <- number of ids in that file; also add evaluated_tasks (after exclusions)
    * harness.git_commit_sha     <- harness_commit_sha() (the team's own commit) + sha_source + dirty
    * harness.release_sha / release_tree_match <- agent_harness/PIN.json and verify_harness_pin(HARNESS_DIR)
    * harness.system_prompt_sha256 <- sha256 of the prompt file of the harness used for the baseline
    * models.*                   <- SNAPSHOT ids (never aliases) + params from config/models.yaml
    * protocol.hard_budget_cap_usd_n21_n23 <- compute_budget_cap(baseline full_run_cost_usd, sprint_plan)
    * baseline_metrics           <- rounded: rates 4 d.p., USD 4 d.p., seconds 2 d.p.
    * environment                <- python version, requirements.lock sha256 and the INSTALLED versions
                                    (check_lockfile); refuse to build if the lockfile check fails
    """
    registry = load_yaml(CONFIG / "models.yaml")
    guard = load_yaml(CONFIG / "eval_config.yaml")["guardrails"]
    pin = json.loads((BENCH_DIR / "PIN.json").read_text())
    rel = baseline["reliability"]
    econ = baseline["economics"]
    # TODO(Block 3.14 – build manifest): fill every field; refuse an unpinned benchmark or a wrong lockfile
    from .preflight import verify_pin, verify_checksums
    bench_pin = verify_pin(BENCH_DIR)
    checks = verify_checksums(SLICES / "SHA256SUMS")
    if not bench_pin["ok"] or not all(checks.values()):
        raise ValueError("benchmark pin or original slice checksum mismatch")
    lock = check_lockfile(ROOT / "requirements.lock")
    if not lock["ok"]:
        raise ValueError("requirements.lock mismatch: " + "; ".join(lock["mismatches"]))
    release = verify_harness_pin(HARNESS_DIR)
    if not release["ok"]:
        raise ValueError("harness release tree mismatch")
    commit = harness_commit_sha()
    task_file = SLICES / "retail_dev_task_ids.json"
    ids = json.loads(task_file.read_text(encoding="utf-8"))["task_ids"]
    prompt = ROOT / registry["harnesses"][harness]["system_prompt"]
    return {
        "team_name": team_name, "frozen_at": frozen_at or datetime.now(ICT).isoformat(),
        "benchmark": {"name": "tau2-bench-retail", "repo_commit_sha": pin["commit_sha"],
                      "task_ids_file": "slices/retail_dev_task_ids.json", "task_ids_sha256": sha256_file(task_file),
                      "total_tasks": len(ids), "evaluated_tasks": rel["N_tasks"], "audit_exclusions": exclusions},
        "harness": {"name": harness, "git_commit_sha": commit["sha"], "sha_source": commit["source"],
                    "dirty": commit["dirty"], "release_sha": release["release_sha"],
                    "release_tree_match": release["ok"], "system_prompt_sha256": sha256_file(prompt)},
        "models": {"target_model": registry["targets"][model]["snapshot"],
                   "target_params": registry["targets"][model]["params"],
                   "user_simulator": registry["simulators"][simulator]["snapshot"],
                   "simulator_params": registry["simulators"][simulator]["params"]},
        "protocol": {"k": k, "n_trials": n_trials, "max_turns": guard["max_turns"],
                     "max_retries": guard["max_retries"], "request_timeout_sec": guard["request_timeout_sec"],
                     "max_budget_usd_per_run": guard["max_budget_usd"],
                     "hard_budget_cap_usd_n21_n23": compute_budget_cap(econ["full_run_cost_usd"], load_yaml(CONFIG / "sprint_plan.yaml"))},
        "baseline_metrics": {"pass_1": round(rel["pass_1"], 4), "pass_k": round(rel["pass_k"], 4),
                             "ci_95_pass_k": [round(x, 4) for x in rel["pass_k_bootstrap_ci"]],
                             "cost_per_solved_task_usd": round(econ["cost_per_solved_task_usd"], 4),
                             "latency_per_solved_task_sec": round(econ["latency_per_solved_task_sec"], 2),
                             "p95_latency_sec": round(econ["p95_latency_sec"], 2),
                             "eval_overhead_usd": round(econ["eval_overhead_usd"], 4)},
        "environment": {"python": lock["python"], "requirements_lock_sha256": sha256_file(ROOT / "requirements.lock"),
                        "installed_packages": lock["packages"]},
    }


def validate_manifest(m: dict) -> list[str]:
    """Gate 4 checks. Return problems (empty == OK):
      * team_name set and not a template placeholder (contains '<' or '>');
      * frozen_at parses as ISO-8601 WITH a timezone offset;
      * benchmark.repo_commit_sha and harness.git_commit_sha are 40 lowercase hex;
        benchmark.task_ids_sha256 and harness.system_prompt_sha256 are 64 lowercase hex;
      * models.target_model / models.user_simulator present and contain neither 'latest' nor 'preview';
      * protocol: 1 <= k <= n_trials (ints) and hard_budget_cap_usd_n21_n23 > 0;
      * baseline_metrics: pass_1, pass_k in [0, 1]; ci_95_pass_k = [lo, hi] with lo <= pass_k <= hi;
        cost/latency/overhead values >= 0;
      * every audit_exclusions entry has id and reason in {Ambiguous-Instruction, Checker-Bug}.
      * harness.dirty is not True: a manifest frozen from uncommitted harness changes is not reproducible.
    """
    # TODO(Block 3.15 – validate manifest): Gate 4 checks listed in the docstring
    problems = []
    def get(*keys):
        v = m
        for key in keys:
            if not isinstance(v, dict) or key not in v:
                problems.append("missing " + ".".join(keys))
                return None
            v = v[key]
        return v
    name = get("team_name")
    if not isinstance(name, str) or not name.strip() or "<" in name or ">" in name:
        problems.append("invalid team_name")
    stamp = get("frozen_at")
    try:
        if datetime.fromisoformat(stamp).utcoffset() is None:
            problems.append("frozen_at needs timezone")
    except (TypeError, ValueError):
        problems.append("invalid frozen_at")
    for keys, regex in ((('benchmark','repo_commit_sha'), SHA1_RE), (('harness','git_commit_sha'), SHA1_RE),
                        (('benchmark','task_ids_sha256'), SHA256_RE), (('harness','system_prompt_sha256'), SHA256_RE)):
        val = get(*keys)
        if not isinstance(val, str) or not regex.fullmatch(val):
            problems.append("invalid " + ".".join(keys))
    for key in ("target_model", "user_simulator"):
        val = get("models", key)
        if not isinstance(val, str) or not val or any(x in val.lower() for x in ("latest", "preview")):
            problems.append("invalid models." + key)
    k, n, cap = (get("protocol", key) for key in ("k", "n_trials", "hard_budget_cap_usd_n21_n23"))
    if type(k) is not int or type(n) is not int or not (1 <= k <= n):
        problems.append("invalid k or n_trials")
    if type(cap) not in (int, float) or cap <= 0:
        problems.append("invalid hard budget cap")
    b = get("baseline_metrics")
    if isinstance(b, dict):
        for key in ("pass_1", "pass_k"):
            val = get("baseline_metrics", key)
            if type(val) not in (int, float) or not 0 <= val <= 1:
                problems.append("invalid " + key)
        ci = get("baseline_metrics", "ci_95_pass_k")
        if not isinstance(ci, list) or len(ci) != 2 or any(type(x) not in (float, int) for x in ci) or not isinstance(b.get("pass_k"), (float, int)) or not 0 <= ci[0] <= b["pass_k"] <= ci[1] <= 1:
            problems.append("invalid ci_95_pass_k")
        for key in ("cost_per_solved_task_usd", "latency_per_solved_task_sec", "p95_latency_sec", "eval_overhead_usd"):
            val = get("baseline_metrics", key)
            if type(val) not in (int, float) or not math.isfinite(val) or val < 0:
                problems.append("invalid " + key)
    excl = get("benchmark", "audit_exclusions")
    if not isinstance(excl, list) or any(not isinstance(e, dict) or not e.get("id") or e.get("reason") not in ("Ambiguous-Instruction", "Checker-Bug") for e in excl):
        problems.append("invalid audit_exclusions")
    if isinstance(m.get("harness"), dict) and m["harness"].get("dirty") is True:
        problems.append("dirty harness")
    return problems


def write_manifest(m: dict, path: Path) -> None:
    problems = validate_manifest(m)
    if problems:
        raise ValueError("manifest invalid:\n - " + "\n - ".join(problems))
    path.write_text("# Frozen baseline contract — Milestone C-M1. Do NOT edit by hand after the freeze.\n"
                    + yaml.safe_dump(m, sort_keys=False, allow_unicode=True), encoding="utf-8")
