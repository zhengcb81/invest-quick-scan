"""Unit tests for the read-only IQS strategy reports catalog, detail, and HTML API."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from iqs_scan.workbench.dashboard_configuration import ProductError  # noqa: E402
from iqs_scan.workbench.dashboard_strategy_reports import (  # noqa: E402
    CATALOG_SCHEMA_VERSION,
    DETAIL_SCHEMA_VERSION,
    get_strategy_report,
    list_strategy_reports,
    read_strategy_report_html,
    write_report_manifest,
)


def _seed_reports(root: Path) -> Path:
    reports = root / "reports"
    d1 = reports / "2026-12-27_v420_ai_frontier_rescan"
    d1.mkdir(parents=True)
    (d1 / "v420_ai_frontier_scope_b_report.html").write_text(
        "<!doctype html><html><head><title>IQS v4.2.0 跨行业AI正负冲击全生态升级</title></head>"
        "<body><h1>AI Frontier</h1><script>window.__ok = true;</script></body></html>",
        encoding="utf-8",
    )
    (d1 / "v420_ai_frontier_scope_b_report.md").write_text(
        "# IQS v4.2.0 跨行业AI正负冲击\n\n完成 1,194 家 A+H 全量双向 AI 雷达扫描，路径 C:\\Users\\secret\\foo.txt 应脱敏。\n",
        encoding="utf-8",
    )
    (d1 / "stockwiki_onboarding_handoff_v420_track5.json").write_text(
        json.dumps({"pending_onboarding_count": 10, "already_tracked_count": 0}),
        encoding="utf-8",
    )

    d2 = reports / "2026-12-26_buy_side_inversion_v312"
    d2.mkdir(parents=True)
    (d2 / "v312_buy_side_inversion_portfolios.html").write_text(
        "<!doctype html><html><head><title>IQS v4.2.0 买方投委会持仓 &amp; 备选决策书</title></head><body>ok</body></html>",
        encoding="utf-8",
    )
    (d2 / "v312_buy_side_inversion_portfolios.md").write_text(
        "# 买方投委会决策书\n\n四大 ¥100 万实盘模型组合与 79 张单页决策卡。\n",
        encoding="utf-8",
    )
    return reports


def test_lists_and_filters_paired_strategy_reports_pathlessly(tmp_path: Path) -> None:
    reports = _seed_reports(tmp_path)
    catalog = list_strategy_reports(reports)
    assert catalog["schema_version"] == CATALOG_SCHEMA_VERSION
    assert catalog["total"] == 2
    assert catalog["total_all"] == 2

    first = catalog["items"][0]
    assert first["report_date"] == "2026-12-27"
    assert first["category"] == "stress_test"
    assert first["iqs_version"] == "v4.2.0"
    assert first["has_html"] is True
    assert first["has_markdown"] is True
    assert first["has_handoff"] is True
    assert first["handoff_pending_count"] == 10
    assert "C:\\Users" not in first["summary"]
    assert "[redacted-path]" in first["summary"]

    second = catalog["items"][1]
    assert second["category"] == "ic_book"
    assert "&" in second["title"] and "&amp;" not in second["title"]

    by_cat = list_strategy_reports(reports, category="ic_book")
    assert by_cat["total"] == 1
    assert by_cat["items"][0]["report_id"] == second["report_id"]

    by_query = list_strategy_reports(reports, query="投委会")
    assert by_query["total"] == 1


def test_reads_markdown_detail_and_raw_html_and_rejects_traversal(tmp_path: Path) -> None:
    reports = _seed_reports(tmp_path)
    catalog = list_strategy_reports(reports)
    rid = catalog["items"][0]["report_id"]

    detail = get_strategy_report(reports, rid)
    assert detail["schema_version"] == DETAIL_SCHEMA_VERSION
    assert detail["report"]["report_id"] == rid
    assert "1,194 家" in (detail["markdown"] or "")
    assert "C:\\Users" not in (detail["markdown"] or "")

    raw_html, sha256, filename = read_strategy_report_html(reports, rid)
    assert b"window.__ok = true" in raw_html
    assert len(sha256) == 64
    assert filename == "v420_ai_frontier_scope_b_report.html"

    with pytest.raises(ProductError) as exc_info:
        read_strategy_report_html(reports, "../secret")
    assert exc_info.value.status == 400


def test_indexes_markdown_only_report_cleanly(tmp_path: Path) -> None:
    reports = tmp_path / "reports"
    d = reports / "2026-12-28_v420_adjudication"
    d.mkdir(parents=True)
    (d / "p3_veto_primary_adjudication.md").write_text(
        "# IQS v4.2.0 P3 排雷裁决书\n\n基于官方一手年报核验 P3 否决标的。\n",
        encoding="utf-8",
    )
    catalog = list_strategy_reports(reports)
    assert catalog["total"] == 1
    item = catalog["items"][0]
    assert item["has_markdown"] is True
    assert item["has_html"] is False
    detail = get_strategy_report(reports, item["report_id"])
    assert "官方一手年报核验" in (detail["markdown"] or "")


def test_html_primary_report_sorts_ahead_of_markdown_only_addendum_same_day(tmp_path: Path) -> None:
    reports = tmp_path / "reports"
    d = reports / "2026-12-28_v420_top85_live_retest"
    d.mkdir(parents=True)
    (d / "p3_veto_primary_adjudication.md").write_text(
        "# IQS v4.2.0 P3 投委会排雷裁决书\n\n仅 Markdown 补充裁决书。\n",
        encoding="utf-8",
    )
    (d / "v420_top85_live_llm_retest.html").write_text(
        "<!doctype html><html><head><title>IQS v4.2.0 投委会85家实测报告</title></head><body>ok</body></html>",
        encoding="utf-8",
    )
    (d / "v420_top85_live_llm_retest.md").write_text(
        "# IQS v4.2.0 投委会85家实测报告\n\n配套摘要。\n",
        encoding="utf-8",
    )

    catalog = list_strategy_reports(reports)
    assert [item["slug"] for item in catalog["items"]] == [
        "v420_top85_live_llm_retest",
        "p3_veto_primary_adjudication",
    ]
    assert catalog["items"][0]["has_html"] is True
    assert catalog["items"][1]["has_html"] is False


def test_declarative_report_manifest_overrides_metadata_role_and_degrades_on_corrupt_json(
    tmp_path: Path,
) -> None:
    reports = tmp_path / "reports"
    d = reports / "2026-12-29_custom_pack"
    d.mkdir(parents=True)
    (d / "alpha_notes.html").write_text(
        "<!doctype html><html><head><title>Alpha Notes</title></head><body>notes</body></html>",
        encoding="utf-8",
    )
    (d / "zeta_main.html").write_text(
        "<!doctype html><html><head><title>Zeta Raw</title></head><body>main</body></html>",
        encoding="utf-8",
    )
    write_report_manifest(
        d,
        [
            {
                "slug": "zeta_main",
                "title": "显式清单主报告标题",
                "summary": "来自 report_manifest.json 的显式摘要。",
                "report_date": "2026-12-29",
                "iqs_version": "v4.2.0",
                "category": "ic_book",
                "role": "primary",
                "html_file": "zeta_main.html",
                "tags": ["显式标签"],
            },
            {
                "slug": "alpha_notes",
                "title": "附属说明",
                "report_date": "2026-12-29",
                "category": "ic_book",
                "role": "addendum",
                "html_file": "../escape.html",
            },
        ],
    )

    catalog = list_strategy_reports(reports)
    assert [item["slug"] for item in catalog["items"]] == ["zeta_main", "alpha_notes"]
    primary = catalog["items"][0]
    assert primary["title"] == "显式清单主报告标题"
    assert primary["summary"] == "来自 report_manifest.json 的显式摘要。"
    assert primary["tags"] == ["显式标签"]
    # Path-escaping html_file in manifest was ignored while local alpha_notes.html still works.
    assert catalog["items"][1]["has_html"] is True

    # Corrupt manifest degrades cleanly back to heuristic scan (R7).
    (d / "report_manifest.json").write_text("{corrupt json", encoding="utf-8")
    degraded = list_strategy_reports(reports)
    assert degraded["total"] == 2


def test_indexes_real_repo_reports_cleanly() -> None:
    real_reports = REPO_ROOT / "reports"
    if not real_reports.is_dir():
        pytest.skip("real reports directory not present")
    catalog = list_strategy_reports(real_reports)
    assert catalog["total"] >= 10
    assert all(item["has_html"] or item["has_markdown"] for item in catalog["items"])
    assert sum(1 for item in catalog["items"] if item["has_html"] and item["has_markdown"]) >= 10
    assert all(":" not in item["report_id"] and "\\" not in item["report_id"] for item in catalog["items"])
