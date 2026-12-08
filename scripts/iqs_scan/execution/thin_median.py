"""Aggregate repeated thin-scan runs by per-question median."""
from __future__ import annotations

import argparse
import json
import re
import statistics
from pathlib import Path

from iqs_scan.foundation.api import IQSSettings

_RETEST_SEGMENT = re.compile(r"-retest(?=(?:-\d{4}-\d{2}-\d{2})?$)")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    parser.add_argument("--markdown", type=Path, required=True)
    parser.add_argument("--date", default=None,
                        help="Optional run date suffix (matches thin-scan-*-<date>; or set IQS_THIN_SCAN_DATE)")
    parser.add_argument("--run-glob", default=None,
                        help="Explicit glob pattern under --runs (default: thin-scan-* or thin-scan-*-<date>; or set IQS_THIN_SCAN_GLOB)")
    args = parser.parse_args(argv)
    run_date = args.date if args.date is not None else (IQSSettings.read_env_str("IQS_THIN_SCAN_DATE") or None)
    run_glob = args.run_glob if args.run_glob is not None else (IQSSettings.read_env_str("IQS_THIN_SCAN_GLOB") or None)
    pattern = run_glob or (f"thin-scan-*-{run_date}" if run_date else "thin-scan-*")
    groups: dict[str, list[dict]] = {}
    for directory in sorted(args.runs.glob(pattern)):
        answers = directory / "answers.json"
        if not answers.is_file():
            continue
        key = _RETEST_SEGMENT.sub("", directory.name)
        document = json.loads(answers.read_text(encoding="utf-8"))
        groups.setdefault(key, []).append(document)
    lines = ["# 重复扫描中位数汇总", "",
             "同一题多次运行取中位数；只在至少一次有分时计入。", ""]
    summary = []
    for key, documents in sorted(groups.items()):
        if len(documents) < 2:
            continue
        questions: dict[str, list[float | None]] = {}
        for document in documents:
            for answer in document["answers"]:
                questions.setdefault(answer["question_id"], []).append(
                    answer["score"] if answer["status"] == "scored" else None)
        medians = []
        for values in questions.values():
            present = [v for v in values if v is not None]
            if present:
                medians.append(statistics.median(present))
        name = documents[0].get("company") or key
        total = max(len(document["answers"]) for document in documents)
        summary.append((name, len(documents), len(medians), total,
                        statistics.mean(medians) if medians else None))
    lines += ["| 公司 | 运行次数 | 有分题 | 中位数均值 |", "|---|---:|---:|---:|"]
    for name, runs, count, total, mean in summary:
        lines.append(f"| {name} | {runs} | {count}/{total} | "
                     f"{'-' if mean is None else f'{mean:.1f}'} |")
    lines += ["", "对比页仍按单次运行展示；中位数用于降低单次噪声。"]
    args.markdown.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps([{"name": n, "runs": r, "answered": c, "total": t,
                       "mean": round(m, 2) if m else None} for n, r, c, t, m in summary], ensure_ascii=False))
    return 0
