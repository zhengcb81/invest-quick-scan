"""Build a cross-company thin-scan comparison page and copy artifacts."""
from __future__ import annotations

import argparse
import html
import json
import shutil
from pathlib import Path

from iqs_scan.foundation.api import IQSSettings
from iqs_scan.questions import api as question_sets

from .thin_scan import default_basic_questions


def _load_name_overrides(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict) or not all(
        isinstance(key, str) and isinstance(val, str) for key, val in raw.items()
    ):
        raise ValueError("names file must be a JSON object mapping slug to display name")
    return dict(raw)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--date", default=None,
                        help="Optional run date suffix (matches thin-scan-*-<date>; or set IQS_THIN_SCAN_DATE)")
    parser.add_argument("--run-glob", default=None,
                        help="Explicit glob pattern under --runs (default: thin-scan-* or thin-scan-*-<date>; or set IQS_THIN_SCAN_GLOB)")
    parser.add_argument("--names-file", type=Path, default=None,
                        help="Optional JSON mapping from run directory slug to display name")
    args = parser.parse_args(argv)
    run_date = args.date if args.date is not None else (IQSSettings.read_env_str("IQS_THIN_SCAN_DATE") or None)
    run_glob = args.run_glob if args.run_glob is not None else (IQSSettings.read_env_str("IQS_THIN_SCAN_GLOB") or None)
    pattern = run_glob or (f"thin-scan-*-{run_date}" if run_date else "thin-scan-*")
    names = _load_name_overrides(args.names_file)
    args.out.mkdir(parents=True, exist_ok=True)
    companies = []
    for directory in sorted(args.runs.glob(pattern)):
        answers_path = directory / "answers.json"
        if not answers_path.is_file() or "-retest-" in directory.name:
            continue
        document = json.loads(answers_path.read_text(encoding="utf-8"))
        slug = directory.name
        companies.append({"slug": slug, "name": names.get(slug, document.get("company") or slug),
                          "doc": document})
        target = args.out / slug
        target.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(answers_path, target / "answers.json")
        if (directory / "index.html").is_file():
            shutil.copyfile(directory / "index.html", target / "index.html")
    basic = default_basic_questions()
    _, modules = question_sets.load_active_bank()
    aggregate_ids = {q['id'] for q in basic if q.get('aggregation') != 'diagnostic'}
    dimension_of = {q['id']: q['dimension'] for module in modules.values() for q in module['questions']}

    def core_answer(answer):
        if answer.get('comparison_role') == 'diagnostic' or answer.get('aggregation') == 'diagnostic':
            return False
        return answer.get('core', answer['question_id'] in aggregate_ids)
    dimension_order = []
    for q in basic:
        if q["dimension"] not in dimension_order:
            dimension_order.append(q["dimension"])
    questions: dict[str, str] = {}
    for company in companies:
        for answer in company["doc"]["answers"]:
            questions.setdefault(answer["question_id"], answer["question"])
    header = "".join(f"<th>{html.escape(c['name'])}</th>" for c in companies)
    rows = []
    for qid in sorted(questions):
        cells = []
        for company in companies:
            answer = next((a for a in company["doc"]["answers"] if a["question_id"] == qid), None)
            if answer is None:
                cells.append("<td>-</td>")
            elif answer["status"] == "scored":
                cells.append(f"<td class='s'>{answer['score']}</td>")
            else:
                cells.append("<td class='i'>不足</td>")
        rows.append(f"<tr><td>{html.escape(qid)}<br><span class='q'>{html.escape(questions[qid])}</span></td>{''.join(cells)}</tr>")
    summary = []
    for company in companies:
        answers = company["doc"]["answers"]
        scored = [a for a in answers if a["status"] == "scored"]
        aggregate_scored = [a for a in scored if core_answer(a)]
        average = sum(a["score"] for a in aggregate_scored) / len(aggregate_scored) if aggregate_scored else None
        cost = company["doc"]["meta"]["cost_micros"] / 1_000_000
        summary.append(
            "<tr><td>{}</td><td>{}/{}</td><td>{}</td><td>{}</td><td><a href='{}/index.html'>页面</a></td></tr>".format(
                html.escape(company["name"]), len(scored), len(answers),
                "—" if average is None else f"{average:.1f}",
                "$" + f"{cost:.4f}", company["slug"]))
    dimension_rows = []
    for dimension in dimension_order:
        cells = []
        for company in companies:
            values = [a["score"] for a in company["doc"]["answers"]
                      if a["status"] == "scored" and core_answer(a)
                      and dimension_of.get(a["question_id"]) == dimension]
            cells.append("-" if not values else f"{sum(values)/len(values):.1f}")
        dimension_rows.append(f"<tr><td>{html.escape(dimension)}</td>{''.join('<td>'+c+'</td>' for c in cells)}</tr>")
    dimension_table = ("<table><tr><th>维度</th>" + "".join(f"<th>{html.escape(c['name'])}</th>" for c in companies)
                       + "</tr>" + "".join(dimension_rows) + "</table>")
    page = """<!doctype html><html lang="zh"><meta charset="utf-8"><title>薄草稿对比</title>
<style>body{font:14px/1.6 system-ui,"Microsoft YaHei";max-width:1100px;margin:32px auto;padding:0 16px}
table{width:100%;border-collapse:collapse}th,td{border-bottom:1px solid #e5e7eb;padding:6px 8px;text-align:left;vertical-align:top}
.q{color:#6b7280;font-size:12px}.s{color:#0f766e;font-weight:600}.i{color:#b45309}.warn{background:#fffbeb;border:1px solid #fde68a;padding:10px 12px;border-radius:8px}</style>
<h1>薄草稿对比</h1>
<p class="warn">草稿，非正式入账；分数只用于先看方向，不构成投资建议。</p>
<h2>公司汇总</h2><table><tr><th>公司</th><th>已评分</th><th>核心题草稿均分</th><th>搜索成本</th><th>详情</th></tr>__SUMMARY__</table>
<h2>核心维度均分（不含专题与诊断题）</h2>__DIMENSIONS__
<h2>逐题</h2><table><tr><th>问题</th>__HEADER__</tr>__ROWS__</table>
</body></html>"""
    page = (page.replace("__SUMMARY__", "".join(summary))
                .replace("__HEADER__", header)
                .replace("__ROWS__", "".join(rows))
                .replace("__DIMENSIONS__", dimension_table))
    (args.out / "compare.html").write_text(page, encoding="utf-8")
    print(json.dumps({"companies": [c["name"] for c in companies], "out": str(args.out)}, ensure_ascii=False))
    return 0
