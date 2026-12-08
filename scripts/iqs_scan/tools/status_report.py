"""One-page project status from verified artifacts (read-only)."""
from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

from iqs_scan import REPO_ROOT

from ..foundation.api import IQSSettings, RuntimeArgumentParser

ROOT = REPO_ROOT


def _optional_env_path(key: str) -> Path | None:
    raw = IQSSettings.read_env_str(key)
    return Path(raw) if raw else None


def main(argv=None) -> int:
    parser = RuntimeArgumentParser(description=__doc__)
    parser.add_argument("--dashboard-dir", type=Path, default=_optional_env_path("IQS_STATUS_DASHBOARD_DIR"),
                        help="Generated offline dashboard directory (or set IQS_STATUS_DASHBOARD_DIR)")
    parser.add_argument("--workspace", type=Path, default=_optional_env_path("IQS_STATUS_WORKSPACE_DIR"),
                        help="Owner workspace directory containing scan_observations.sqlite (or set IQS_STATUS_WORKSPACE_DIR)")
    parser.add_argument("--acceptance-dir", type=Path, default=_optional_env_path("IQS_STATUS_ACCEPTANCE_DIR"),
                        help="Optional acceptance markdown directory (or set IQS_STATUS_ACCEPTANCE_DIR)")
    parser.add_argument("--thin-scan-dir", type=Path, default=_optional_env_path("IQS_STATUS_THIN_SCAN_DIR"),
                        help="Optional thin-scan review directory (or set IQS_STATUS_THIN_SCAN_DIR)")
    parser.add_argument("--scored-review", type=Path, default=_optional_env_path("IQS_STATUS_SCORED_REVIEW"),
                        help="Optional scored review HTML entry path (or set IQS_STATUS_SCORED_REVIEW)")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--delivery-handoff", type=Path, help="Published delivery owner handoff, if supplied")
    parser.add_argument("--timeline-evidence", type=Path, help="Published timeline evidence pack, if supplied")
    args = parser.parse_args(argv)
    if args.dashboard_dir is None:
        parser.error("--dashboard-dir (or IQS_STATUS_DASHBOARD_DIR) is required")
    if args.workspace is None:
        parser.error("--workspace (or IQS_STATUS_WORKSPACE_DIR) is required")

    dash = args.dashboard_dir.expanduser().resolve()
    ws = args.workspace.expanduser().resolve()
    roster = json.loads((dash / "roster-status.json").read_text(encoding="utf-8-sig"))
    gaps = json.loads((dash / "coverage-gaps/gaps.json").read_text(encoding="utf-8-sig"))
    fin = json.loads((dash / "financial-check/check.json").read_text(encoding="utf-8-sig"))
    prov = json.loads((dash / "provenance-check/check.json").read_text(encoding="utf-8-sig"))
    db = sqlite3.connect((ws / "data/quick_scan/scan_observations.sqlite").resolve().as_uri() + "?mode=ro", uri=True)
    try:
        observations = [(row[0], row[1]) for row in db.execute("SELECT question_id, import_sequence FROM quick_scan_observation ORDER BY import_sequence")]
    finally:
        db.close()

    acceptance_dir = args.acceptance_dir.expanduser().resolve() if args.acceptance_dir else None
    acceptance = sorted(p.stem for p in acceptance_dir.glob("*.md")) if acceptance_dir and acceptance_dir.is_dir() else []

    thin_rows = []
    thin_dir = args.thin_scan_dir.expanduser().resolve() if args.thin_scan_dir else None
    if thin_dir is not None and thin_dir.is_dir():
        for directory in sorted(thin_dir.iterdir()):
            answers = directory / "answers.json"
            if not answers.is_file():
                continue
            doc = json.loads(answers.read_text(encoding="utf-8"))
            scored = [a for a in doc.get("answers", []) if a.get("status") == "scored"]
            if scored:
                avg = sum(a["score"] for a in scored) / len(scored)
                thin_rows.append((doc.get("company") or directory.name, len(scored),
                                  len(doc.get("answers", [])), avg))
    thin_rows.sort(key=lambda row: -row[3])
    lines = [
        f"# 项目状态快照（{date.today().isoformat()}）",
        "",
        "由 scripts/status_report.py 从已落盘工件生成；不构成评分或投资结论。",
        "",
        "## 公司与覆盖",
        "",
        f"- 公司：{roster['entities']} 家（verified {roster['verified']}）",
        f"- 已有观察：{roster['by_next_action'].get('has_observations', 0)} 家 · search-backed {roster.get('search_backed_entities', 0)} 家 / {roster.get('search_backed_observations', 0)} 条",
        f"- 需 owner 准入：{gaps['waiting_owner_admission']} 家（subject ready {gaps.get('subject_ready', 0)}）{json.dumps(gaps['by_market'], ensure_ascii=False)}",
        "",
        "## 观察库",
        "",
        f"- 共 {len(observations)} 条：" + "、".join(f"{q}(#{seq})" for q, seq in observations),
        "",
        "## 检查",
        "",
        f"- 金融机械检查：{fin['observations']} 条 · pass {fin['mechanical_pass']} / fail {fin['mechanical_fail']}",
        f"- 引用溯源：{prov['observations']} 条 · pass {prov['pass']} / fail {prov['fail']} / research_only {prov['research_only']}",
        "",
        "## 薄草稿扫描",
        "",
    ]
    if thin_rows and thin_dir is not None:
        scored_total = sum(r[1] for r in thin_rows)
        asked_total = sum(r[2] for r in thin_rows)
        lines.append(f"- {len(thin_rows)} 家；有分题数 {scored_total}/{asked_total}")
        lines.append("- 平均分（仅有分数的题）：" + "、".join(f"{n} {a:.1f}({c})" for n, c, _, a in thin_rows[:6]))
        lines.append(f"- 完整对比：{(thin_dir / 'compare.html').as_posix()}")
    else:
        lines.append("- 尚无薄草稿结果")
    lines += [
        "",
        "## 外部包验收",
        "",
        "- " + "、".join(acceptance) if acceptance else "- 无",
        "",
        "## 历史阻塞（计划 v2 下已暂停）",
        "",
    ]
    blockers = []
    if args.delivery_handoff is None or not args.delivery_handoff.is_file():
        blockers.append("DELIVERY-AUDIT-11：尚无正式 handoff.json，保持隔离")
    if args.timeline_evidence is None or not args.timeline_evidence.is_file():
        blockers.append("EVIDENCE-TIMELINE-11：evidence-pack 占位未出现，出现后需复跑 baseline/evaluate")
    blockers.append("已交付题重跑：需要 owner retry decision（owd1）与原始派发凭证，历史 attempt 不可用")
    blockers.append("第二家公司（飞亚达 000026）：subject 就绪，但缺 route decision/manifest，route-refresh 报 route_current_unavailable")
    lines.extend("- " + b for b in blockers)
    lines.append("- 计划 v2 以薄草稿为主线，上述 owner 前置件不再阻塞扫描；EVIDENCE evidence-pack 出现后仍建议复跑一次。")
    lines += [
        "",
        "## 关键入口",
        "",
        f"- 看板：{(dash / 'index.html').as_posix()}",
        f"- 覆盖缺口：{(dash / 'coverage-gaps/index.html').as_posix()}",
    ]
    if args.scored_review is not None:
        lines.append(f"- scored 审阅：{args.scored_review.expanduser().resolve().as_posix()}")
    lines.append("")
    text = "\n".join(lines)
    out = args.output or (ROOT / f"docs/implementation/status-{date.today().isoformat()}.md")
    out.write_text(text, encoding="utf-8")
    print(text[:600])
    return 0
