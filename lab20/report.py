"""Render report_individual.md from the artefacts in reports/ (provided).

The generated report is the engineering skeleton. Sections marked "TEAM NOTE" must be edited by the team
before the gate (the TA reads them): a report that only repeats numbers is "Leaderboard Theatre".
"""
from __future__ import annotations

import json

import yaml

from .common import REPORTS, ROOT, read_csv


def _table(rows: list[dict], cols: list[str]) -> str:
    names = {
        "audit_label": "Nhãn audit", "count": "Số lượng", "share": "Tỷ lệ",
        "trajectory_id": "Mã trajectory", "primary_label": "Nhãn chính", "peer_label": "Nhãn đối soát",
        "final_label": "Nhãn cuối", "rule": "Quy tắc xử lý", "id": "Mã task",
        "reason": "Lý do", "trajectories": "Các trajectory", "run": "Lượt chạy",
        "harness": "Harness", "simulator": "Simulator", "model": "Model",
        "trials": "Số trial", "passes": "Số PASS", "pass_1": "pass^1",
        "delta_passes": "Δ PASS", "delta_pass_1": "Δ pass^1", "attribution": "Tầng đóng góp",
        "rank": "Thứ hạng", "bucket": "Nhóm lỗi", "leverage": "Khả năng khắc phục",
        "priority_score": "Điểm ưu tiên",
    }
    display_values = {
        "Run 0 (Local)": "Lượt 0 (nội bộ)", "Run 1": "Lượt 1", "Run 2": "Lượt 2",
        "Run 3 (Ref)": "Lượt 3 (tham chiếu)", "Gap (Run 3 - Run 0)": "Chênh lệch (lượt 3 − lượt 0)",
        "Reference (GV)": "Mốc giảng viên", "Replication residual (Ref - Run 3)": "Sai lệch tái lập (mốc − lượt 3)",
        "agree": "thống nhất", "ambiguity-wins": "ưu tiên nhãn mơ hồ",
        "evidence-wins": "ưu tiên bằng chứng",
    }
    out = ["| " + " | ".join(names.get(c, c) for c in cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        out.append("| " + " | ".join(str(display_values.get(str(r.get(c, "")), r.get(c, ""))) for c in cols) + " |")
    return "\n".join(out)


def render_report() -> str:
    pre = json.loads((REPORTS / "preflight.json").read_text())
    stats = read_csv(REPORTS / "audit_label_stats.csv")
    excl = json.loads((REPORTS / "audit_exclusions.json").read_text())
    adj = read_csv(REPORTS / "audit_adjudication.csv")
    ofat_rows = read_csv(REPORTS / "ofat_attribution.csv")
    comment = (REPORTS / "ofat_commentary.md").read_text().strip()
    base = json.loads((REPORTS / "baseline_metrics.json").read_text())
    prio = read_csv(REPORTS / "failure_priority.csv")
    man = yaml.safe_load((ROOT / "baseline_manifest.yaml").read_text())
    rel, econ, meta = base["reliability"], base["economics"], base["metadata"]
    fb = pre["fallback"]
    verdict = lambda ok: "Đạt" if ok else "Không đạt"

    lines = [
        f"# Báo cáo cá nhân C-M1 — {man['team_name']}",
        "",
        f"Đóng băng lúc `{man['frozen_at']}` · benchmark `{man['benchmark']['name']}` @ `{man['benchmark']['repo_commit_sha'][:12]}`"
        f" · harness `{man['harness']['git_commit_sha'][:12]}` (nguồn SHA: {man['harness']['sha_source']}; có sửa chưa commit: {'có' if man['harness']['dirty'] else 'không'})",
        "",
        "## 0. Kiểm tra trước khi chạy",
        f"- Benchmark khớp bản pin: **{verdict(pre['pin']['ok'])}** (hash cây `{pre['pin']['computed_tree_sha256'][:16]}…`)",
        f"- Harness khớp bản phát hành `{pre['harness_pin']['release_sha'][:12]}`: **{verdict(pre['harness_pin']['ok'])}**",
        f"- Thư viện khớp requirements.lock: **{verdict(pre['lockfile']['ok'])}** (Python {pre['lockfile']['python']}"
        f"{'; ' + '; '.join(pre['lockfile']['mismatches']) if pre['lockfile']['mismatches'] else ''})",
        f"- Checksum của slice: {', '.join(f'{k}={verdict(v)}' for k, v in pre['checksums'].items())}",
        f"- Chạy thử 3 task (n=1, giới hạn $2): lỗi = {pre['pilot_problems'] or 'không có'}",
        f"- Chuyển dự phòng sang BFCL multi-turn: **{'Có' if fb['use_bfcl_fallback'] else 'Không'}** — {fb['reason']}",
        "",
        "## 1. Audit 60 trajectory hiệu chuẩn (Gate 1)",
        _table(stats, ["audit_label", "count", "share"]),
        "",
        f"Đối soát độc lập 6 trajectory (10%): Cohen's κ = **{excl['cohen_kappa_double_audit']}**",
        "",
        _table(adj, ["trajectory_id", "primary_label", "peer_label", "final_label", "rule"]),
        "",
        "Danh sách loại trừ theo task:",
        "",
        _table([{**e, "trajectories": " ".join(e["trajectories"])} for e in excl["exclusions"]],
               ["id", "reason", "trajectories"]),
        "",
        "> TEAM NOTE: Giải thích một trường hợp Checker-Bug và một trường hợp Simulator-Drift, trích bằng chứng từ trajectory.",
        "",
        "## 2. Phân rã chênh lệch bằng OFAT (Gate 2)",
        _table(ofat_rows, ["run", "harness", "simulator", "model", "trials", "passes", "pass_1", "delta_passes",
                           "delta_pass_1", "attribution"]),
        "",
        "![Biểu đồ thác nước về chênh lệch OFAT](reports/waterfall_gap.png)",
        "",
        comment,
        "",
        "## 3. Baseline trên tập dev (Gate 3)",
        f"Siêu dữ liệu: domain/SHA = `{meta['domain']}`/`{meta['benchmark_commit_sha'][:12]}`, N = {meta['N']}, "
        f"k = {meta['k']}, n = {meta['n']}, simulator = `{meta['simulator']}`, cấu hình = {meta['config']}",
        "",
        "| Chỉ số | Giá trị | Khoảng tin cậy 95% |",
        "|---|---|---|",
        f"| pass^1 | {rel['pass_1']:.4f} | Wilson {[round(x, 4) for x in rel['pass_1_wilson_ci']]} |",
        f"| pass^{rel['k']} | {rel['pass_k']:.4f} | bootstrap {[round(x, 4) for x in rel['pass_k_bootstrap_ci']]} |",
        "",
        "Đường cong pass^j: " + ", ".join(f"j={j}: {v:.3f}" for j, v in rel["pass_curve"].items()),
        "",
        "| Hiệu quả chi phí và thời gian | Giá trị |",
        "|---|---|",
        f"| Số attempts (gồm retry) / trials / trials thành công | {econ['n_attempts']} / {econ['n_trials']} / {econ['n_solved']} |",
        f"| Tổng chi phí target agent, kể cả lần lỗi (USD) | {econ['agent_cost_total_usd']:.4f} |",
        f"| **Chi phí trên mỗi trial thành công (USD)** | {econ['cost_per_solved_task_usd']:.4f} |",
        f"| **Thời gian trên mỗi trial thành công (giây)** | {econ['latency_per_solved_task_sec']:.2f} |",
        f"| Độ trễ P50 / P95 của trial thành công (giây) | {econ['p50_latency_sec']:.2f} / {econ['p95_latency_sec']:.2f} |",
        f"| Chi phí đánh giá — user simulator (USD) | {econ['eval_overhead_usd']:.4f} |",
        "",
        "### Phân nhóm lỗi (5 nhóm chính và Other)",
        _table(prio, ["rank", "bucket", "count", "share", "leverage", "priority_score"]),
        "",
        f"Tỷ lệ 'Other' = {base['other_share']:.1%} (ngưỡng: ≤ 15%). Hai nhóm ưu tiên cho N21: **{base['top2'][0]}**, "
        f"**{base['top2'][1]}**.",
        "",
        "> TEAM NOTE: Với mỗi nhóm lỗi ưu tiên, nêu cách sửa cụ thể trong N21 và chỉ số dự kiến cải thiện.",
        "",
        "## 4. Manifest đóng băng (Gate 4)",
        f"- Model đích `{man['models']['target_model']}`, simulator `{man['models']['user_simulator']}`",
        f"- SHA256 của system prompt `{man['harness']['system_prompt_sha256'][:16]}…`",
        f"- Giao thức k={man['protocol']['k']}, n={man['protocol']['n_trials']}, "
        f"giới hạn chi phí cứng N21–N23 = **${man['protocol']['hard_budget_cap_usd_n21_n23']:.2f}**",
        "",
    ]
    return "\n".join(lines)
