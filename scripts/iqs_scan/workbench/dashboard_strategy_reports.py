"""Read-only, pathless indexer for persisted IQS strategy/IC HTML & Markdown reports.

Scans bounded subdirectories under ``<iqs_root>/reports`` with mtime+size caching
so newly published strategy reports appear automatically with zero hardcoded lists
and zero filesystem path leakage.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from .dashboard_configuration import ProductError

CATALOG_SCHEMA_VERSION = "iqs-strategy-reports-catalog/1"
DETAIL_SCHEMA_VERSION = "iqs-strategy-report-detail/1"
MANIFEST_SCHEMA_VERSION = "iqs-report-manifest/1"
MANIFEST_FILENAME = "report_manifest.json"
_ROLE_PRIORITY: dict[str, int] = {"primary": 0, "addendum": 1}

_MAX_SCAN_DEPTH = 8
_MAX_SCAN_FILES = 2_000
_MAX_HTML_BYTES = 32 * 1024 * 1024
_MAX_MARKDOWN_BYTES = 32 * 1024 * 1024
_REPORT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,191}$")
_DATE_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[_-]")
_HTML_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_VERSION_RE = re.compile(r"\bv(\d+\.\d+(?:\.\d+)?)\b", re.IGNORECASE)
_COMPACT_VERSION_RE = re.compile(r"\bv(\d)(\d{2})\b", re.IGNORECASE)
_WIN_PATH_RE = re.compile(r"(?<!\w)[A-Za-z]:[\\/][^\s,;\"'<>()\[\]{}]+")
_UNC_PATH_RE = re.compile(r"\\\\[^\s\\/]+[\\/][^\s\\/]+")
_FILE_URI_RE = re.compile(r"\bfile://[^\s,;\"'<>()\[\]{}]+", re.IGNORECASE)
_POSIX_ABS_RE = re.compile(
    r"(?<![\w.:/-])/(?:Users|home|tmp|var|opt|etc|mnt|private|root|srv|Volumes)/[^\s,;\"'<>()\[\]{}]+"
)

CATEGORY_LABELS: dict[str, str] = {
    "ic_book": "投委会组合决策书",
    "stress_test": "AI冲击与压力测试",
    "shareholder_yield": "高股东回报",
    "aidd": "全球 AIDD",
    "ai_software": "AI软件与知识服务",
    "reversal": "周期与困境反转",
    "universe_scan": "全池快筛总榜",
    "general": "专题研究报告",
}

_CATEGORY_PRIORITY: dict[str, int] = {
    "ic_book": 0,
    "stress_test": 1,
    "shareholder_yield": 2,
    "ai_software": 3,
    "aidd": 4,
    "reversal": 5,
    "universe_scan": 6,
    "general": 7,
}


@dataclass(frozen=True)
class _IndexedReport:
    report_id: str
    run_id: str
    slug: str
    title: str
    summary: str
    report_date: str
    iqs_version: str | None
    category: str
    category_label: str
    tags: tuple[str, ...]
    has_html: bool
    html_bytes: int | None
    has_markdown: bool
    markdown_bytes: int | None
    has_handoff: bool
    handoff_pending_count: int | None
    handoff_tracked_count: int | None
    updated_at: str
    content_sha256: str
    html_path: Path | None
    markdown_path: Path | None
    role: str = "primary"

    def to_public_summary(self) -> dict[str, Any]:
        return {
            "report_id": self.report_id,
            "run_id": self.run_id,
            "slug": self.slug,
            "title": self.title,
            "summary": self.summary,
            "report_date": self.report_date,
            "iqs_version": self.iqs_version,
            "category": self.category,
            "category_label": self.category_label,
            "tags": list(self.tags),
            "has_html": self.has_html,
            "html_bytes": self.html_bytes,
            "has_markdown": self.has_markdown,
            "markdown_bytes": self.markdown_bytes,
            "has_handoff": self.has_handoff,
            "handoff_pending_count": self.handoff_pending_count,
            "handoff_tracked_count": self.handoff_tracked_count,
            "updated_at": self.updated_at,
            "content_sha256": self.content_sha256,
            "owner": "invest-quick-scan",
        }


_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, tuple[tuple[tuple[str, int, int], ...], dict[str, _IndexedReport], str]] = {}


def _sanitize_text(text: str) -> str:
    cleaned = _FILE_URI_RE.sub("[redacted-path]", text)
    cleaned = _WIN_PATH_RE.sub("[redacted-path]", cleaned)
    cleaned = _UNC_PATH_RE.sub("[redacted-path]", cleaned)
    cleaned = _POSIX_ABS_RE.sub("[redacted-path]", cleaned)
    return cleaned


def _slug_token(raw: str) -> str:
    token = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("._-")
    return token[:90] or "report"


def _make_report_id(run_id: str, stem: str) -> str:
    raw = f"{_slug_token(run_id)}--{_slug_token(stem)}" if run_id and run_id != "." else _slug_token(stem)
    if len(raw) > 190:
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
        raw = f"{raw[:175]}-{digest}"
    return raw


def _extract_html_title(path: Path) -> str | None:
    try:
        with path.open("rb") as fh:
            head = fh.read(32_768).decode("utf-8", errors="replace")
    except OSError:
        return None
    match = _HTML_TITLE_RE.search(head)
    if not match:
        return None
    cleaned = html.unescape(re.sub(r"\s+", " ", match.group(1))).strip()
    return _sanitize_text(cleaned)[:200] if cleaned else None


def _extract_markdown_meta(path: Path) -> tuple[str | None, str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")[:12_000]
    except OSError:
        return None, ""
    title: str | None = None
    summary_parts: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            if summary_parts and len(" ".join(summary_parts)) >= 80:
                break
            continue
        if line.startswith("# ") and title is None:
            title = _sanitize_text(line[2:].strip())[:200]
            continue
        if line.startswith(("#", "|", "---", "```", "<!--")):
            if summary_parts:
                break
            continue
        plain = re.sub(r"[*_`>\[\]]+", "", line).strip()
        if plain:
            summary_parts.append(_sanitize_text(plain))
            if len(" ".join(summary_parts)) >= 220:
                break
    summary = " ".join(summary_parts)
    if len(summary) > 260:
        summary = summary[:259].rstrip() + "…"
    return title, summary


def _extract_version(*texts: str) -> str | None:
    combined = " ".join(t for t in texts if t)
    match = _VERSION_RE.search(combined)
    if match:
        ver = match.group(1)
        return f"v{ver}"
    compact = _COMPACT_VERSION_RE.search(combined)
    if compact:
        major, rest = compact.group(1), compact.group(2)
        if rest.startswith("0") or len(rest) == 2:
            return f"v{major}.{int(rest[0])}.{int(rest[1])}" if rest[0] != "1" else f"v{major}.{rest}.0"
    return None


def _classify_category(run_id: str, stem: str, title: str) -> str:
    hay = f"{run_id} {stem} {title}".lower()
    if any(k in hay for k in ("buy_side_inversion", "投委会", "决策书", "portfolios")):
        return "ic_book"
    if any(k in hay for k in ("stress_test", "ai_frontier", "社会通缩", "正负冲击", "压力测试", "scope_b")):
        return "stress_test"
    if any(k in hay for k in ("shareholder_yield", "股东回报", "高股息")):
        return "shareholder_yield"
    if any(k in hay for k in ("ai_software", "knowledge", "软件与知识")):
        return "ai_software"
    if "aidd" in hay:
        return "aidd"
    if any(k in hay for k in ("reversal", "反转")):
        return "reversal"
    if any(k in hay for k in ("full_universe", "four_index", "全七大池", "全池")):
        return "universe_scan"
    return "general"


def _extract_tags(title: str, summary: str, version: str | None, has_handoff: bool) -> tuple[str, ...]:
    tags: list[str] = []
    if version:
        tags.append(f"IQS {version}")
    combined = f"{title} {summary}"
    for m in re.finditer(r"(\d{1,3}(?:,\d{3})+|\d{2,4})\s*家", combined):
        token = f"{m.group(1)} 家"
        if token not in tags:
            tags.append(token)
        if len(tags) >= 3:
            break
    if "100 万" in combined or "100万" in combined or "¥100" in combined:
        tags.append("¥100万组合")
    if "五维" in combined or "卡脖子" in combined:
        tags.append("卡脖子硬门")
    if "反转" in combined or "飞刀" in combined:
        tags.append("双轨反转")
    if "双向" in combined or "5 类人群" in combined or "五类人群" in combined:
        tags.append("双向AI冲击")
    if has_handoff:
        tags.append("含StockWiki入库单")
    return tuple(tags[:6])


def _read_handoff_counts(run_dir: Path) -> tuple[bool, int | None, int | None]:
    handoffs = sorted(run_dir.glob("stockwiki_onboarding_handoff*.json"))
    if not handoffs:
        return False, None, None
    try:
        payload = json.loads(handoffs[-1].read_text(encoding="utf-8"))
        if isinstance(payload, Mapping):
            pending = payload.get("pending_onboarding_count")
            tracked = payload.get("already_tracked_count")
            return (
                True,
                int(pending) if isinstance(pending, int) else None,
                int(tracked) if isinstance(tracked, int) else None,
            )
    except (OSError, ValueError, TypeError):
        return True, None, None
    return True, None, None


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(256 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _scan_signature(reports_root: Path) -> tuple[tuple[str, int, int], ...]:
    if not reports_root.is_dir():
        return ()
    entries: list[tuple[str, int, int]] = []
    root_depth = len(reports_root.parts)
    seen = 0
    for dirpath, dirnames, filenames in os.walk(reports_root, followlinks=False):
        cur = Path(dirpath)
        depth = len(cur.parts) - root_depth
        if depth >= _MAX_SCAN_DEPTH:
            dirnames[:] = []
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d != "__pycache__")
        for fn in sorted(filenames):
            lower = fn.lower()
            if not (
                lower.endswith((".html", ".md"))
                or lower == MANIFEST_FILENAME
                or lower.startswith("stockwiki_onboarding_handoff")
            ):
                continue
            seen += 1
            if seen > _MAX_SCAN_FILES:
                break
            full = cur / fn
            try:
                st = full.stat()
            except OSError:
                continue
            rel = full.relative_to(reports_root).as_posix()
            entries.append((rel, int(st.st_mtime_ns), int(st.st_size)))
        if seen > _MAX_SCAN_FILES:
            break
    entries.sort()
    return tuple(entries)


def _load_run_manifest(run_dir: Path) -> dict[str, dict[str, Any]]:
    """Read optional declarative ``report_manifest.json`` safely inside ``run_dir``.

    Unknown/corrupt manifests degrade cleanly to heuristic discovery (R7), and
    any relative file reference escaping ``run_dir`` is ignored.
    """
    manifest_path = run_dir / MANIFEST_FILENAME
    if not manifest_path.is_file():
        return {}
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, Mapping) or payload.get("schema_version") != MANIFEST_SCHEMA_VERSION:
        return {}
    raw_reports = payload.get("reports")
    if not isinstance(raw_reports, list):
        return {}
    resolved_dir = run_dir.resolve()
    entries: dict[str, dict[str, Any]] = {}
    for item in raw_reports:
        if not isinstance(item, Mapping):
            continue
        slug = str(item.get("slug") or "").strip()
        if not slug or "/" in slug or "\\" in slug or ".." in slug:
            continue
        entry: dict[str, Any] = {}
        for key in ("title", "summary", "report_date", "iqs_version", "category", "role"):
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                entry[key] = _sanitize_text(val.strip())
        if isinstance(item.get("tags"), list):
            entry["tags"] = [_sanitize_text(str(t).strip()) for t in item["tags"] if isinstance(t, str) and t.strip()][:6]
        for file_key in ("html_file", "markdown_file"):
            rel_name = item.get(file_key)
            if isinstance(rel_name, str) and rel_name.strip() and ".." not in rel_name:
                candidate = (run_dir / rel_name.strip()).resolve()
                try:
                    candidate.relative_to(resolved_dir)
                except ValueError:
                    continue
                if candidate.is_file():
                    entry[file_key] = candidate
        entries[slug] = entry
    return entries


def write_report_manifest(run_dir: Path, reports: list[Mapping[str, Any]]) -> Path:
    """Write a canonical ``report_manifest.json`` for a strategy report run directory."""
    run_dir.mkdir(parents=True, exist_ok=True)
    target = run_dir / MANIFEST_FILENAME
    payload = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "reports": [dict(entry) for entry in reports],
    }
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def _build_index(reports_root: Path, signature: tuple[tuple[str, int, int], ...]) -> dict[str, _IndexedReport]:
    grouped: dict[tuple[str, str], dict[str, Path]] = {}
    manifest_by_run: dict[str, dict[str, dict[str, Any]]] = {}
    for rel, _mtime, _size in signature:
        lower = rel.lower()
        rel_path = Path(rel)
        run_id = rel_path.parts[0] if len(rel_path.parts) > 1 else "."
        if lower.endswith(f"/{MANIFEST_FILENAME}") or lower == MANIFEST_FILENAME:
            run_dir = reports_root / run_id if run_id != "." else reports_root
            manifest_by_run[run_id] = _load_run_manifest(run_dir)
            continue
        if not lower.endswith((".html", ".md")):
            continue
        p = reports_root / rel
        stem = rel_path.stem
        slot = grouped.setdefault((run_id, stem), {})
        if lower.endswith(".html"):
            slot["html"] = p
        elif lower.endswith(".md"):
            slot["md"] = p

    handoff_cache: dict[str, tuple[bool, int | None, int | None]] = {}
    records: dict[str, _IndexedReport] = {}

    for (run_id, stem), files in sorted(grouped.items()):
        declared = manifest_by_run.get(run_id, {}).get(stem, {})
        html_path = declared.get("html_file") or files.get("html")
        md_path = declared.get("markdown_file") or files.get("md")
        primary = html_path or md_path
        if primary is None:
            continue
        html_bytes = html_path.stat().st_size if html_path and html_path.is_file() else None
        md_bytes = md_path.stat().st_size if md_path and md_path.is_file() else None
        html_title = _extract_html_title(html_path) if html_path else None
        md_title, md_summary = _extract_markdown_meta(md_path) if md_path else (None, "")
        title = declared.get("title") or html_title or md_title or stem.replace("_", " ")
        summary = declared.get("summary") or md_summary or title

        date_match = _DATE_PREFIX_RE.match(run_id)
        latest_mtime = max(
            p.stat().st_mtime for p in (html_path, md_path) if p is not None and p.is_file()
        )
        updated_dt = datetime.fromtimestamp(latest_mtime, tz=timezone.utc)
        report_date = declared.get("report_date") or (
            date_match.group(1) if date_match else updated_dt.strftime("%Y-%m-%d")
        )
        updated_at = updated_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

        version = declared.get("iqs_version") or _extract_version(title, stem, run_id)
        declared_cat = declared.get("category")
        category = (
            declared_cat
            if isinstance(declared_cat, str) and declared_cat in CATEGORY_LABELS
            else _classify_category(run_id, stem, title)
        )
        category_label = CATEGORY_LABELS.get(category, CATEGORY_LABELS["general"])
        role = declared.get("role") if declared.get("role") in _ROLE_PRIORITY else (
            "primary" if html_path is not None else "addendum"
        )

        if run_id != "." and run_id not in handoff_cache:
            handoff_cache[run_id] = _read_handoff_counts(reports_root / run_id)
        has_handoff, pending_cnt, tracked_cnt = handoff_cache.get(run_id, (False, None, None))

        tags = (
            tuple(declared["tags"])
            if declared.get("tags")
            else _extract_tags(title, summary, version, has_handoff)
        )
        report_id = _make_report_id(run_id, stem)
        content_sha256 = _file_sha256(primary)

        records[report_id] = _IndexedReport(
            report_id=report_id,
            run_id=run_id,
            slug=stem,
            title=title,
            summary=summary,
            report_date=report_date,
            iqs_version=version,
            category=category,
            category_label=category_label,
            tags=tags,
            has_html=html_path is not None,
            html_bytes=html_bytes,
            has_markdown=md_path is not None,
            markdown_bytes=md_bytes,
            has_handoff=has_handoff,
            handoff_pending_count=pending_cnt,
            handoff_tracked_count=tracked_cnt,
            updated_at=updated_at,
            content_sha256=content_sha256,
            html_path=html_path,
            markdown_path=md_path,
            role=role,
        )
    return records


def _load_index(reports_root: Path) -> tuple[dict[str, _IndexedReport], str]:
    resolved = reports_root.resolve()
    key = str(resolved)
    sig = _scan_signature(resolved)
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached is not None and cached[0] == sig:
            return cached[1], cached[2]
    records = _build_index(resolved, sig)
    rev_hash = hashlib.sha256(
        json.dumps(sig, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    with _CACHE_LOCK:
        _CACHE[key] = (sig, records, rev_hash)
    return records, rev_hash


def _validate_report_id(report_id: str) -> str:
    if not isinstance(report_id, str) or not _REPORT_ID_RE.fullmatch(report_id) or ".." in report_id:
        raise ProductError("invalid_report_id", "策略报告标识格式无效。", 400)
    return report_id


def resolve_reports_root(ro_config: Mapping[str, Any], *, fallback_iqs_root: Path) -> Path:
    configured = ro_config.get("iqs_release_root") or ro_config.get("iqs_root")
    base = Path(str(configured)) if configured else fallback_iqs_root
    return base / "reports"


def list_strategy_reports(
    reports_root: Path,
    *,
    category: str | None = None,
    query: str | None = None,
    version: str | None = None,
) -> dict[str, Any]:
    records, revision = _load_index(reports_root)
    # Sort cleanly: report_date DESC, category priority ASC, declared role
    # (primary before addendum), HTML-backed reports ahead of MD-only, then id.
    ordered = sorted(
        records.values(),
        key=lambda r: (
            -int(r.report_date.replace("-", "") or "0"),
            _CATEGORY_PRIORITY.get(r.category, 99),
            _ROLE_PRIORITY.get(r.role, 1),
            0 if r.has_html else 1,
            r.report_id,
        ),
    )

    cat_counts: dict[str, int] = {}
    for rec in ordered:
        cat_counts[rec.category] = cat_counts.get(rec.category, 0) + 1
    categories = [
        {"id": cid, "label": CATEGORY_LABELS.get(cid, cid), "count": count}
        for cid, count in sorted(cat_counts.items(), key=lambda kv: _CATEGORY_PRIORITY.get(kv[0], 99))
    ]

    filtered = ordered
    if category and category.strip() and category.strip().lower() != "all":
        want_cat = category.strip().lower()
        filtered = [r for r in filtered if r.category == want_cat]
    if version and version.strip():
        want_ver = version.strip().lower()
        if not want_ver.startswith("v"):
            want_ver = "v" + want_ver
        filtered = [r for r in filtered if (r.iqs_version or "").lower() == want_ver]
    if query and query.strip():
        needle = query.strip().lower()
        filtered = [
            r
            for r in filtered
            if needle in r.title.lower()
            or needle in r.summary.lower()
            or needle in r.run_id.lower()
            or needle in r.category_label.lower()
            or any(needle in tag.lower() for tag in r.tags)
        ]

    return {
        "schema_version": CATALOG_SCHEMA_VERSION,
        "owner": "invest-quick-scan",
        "revision": revision,
        "total": len(filtered),
        "total_all": len(ordered),
        "categories": categories,
        "items": [r.to_public_summary() for r in filtered],
    }


def get_strategy_report(reports_root: Path, report_id: str) -> dict[str, Any]:
    safe_id = _validate_report_id(report_id)
    records, revision = _load_index(reports_root)
    rec = records.get(safe_id)
    if rec is None:
        raise ProductError("not_found", f"未找到策略报告：{safe_id}", 404)
    markdown_text: str | None = None
    markdown_truncated = False
    if rec.markdown_path is not None and rec.markdown_path.is_file():
        raw = rec.markdown_path.read_bytes()
        if len(raw) > _MAX_MARKDOWN_BYTES:
            raw = raw[:_MAX_MARKDOWN_BYTES]
            markdown_truncated = True
        markdown_text = _sanitize_text(raw.decode("utf-8", errors="replace"))
    return {
        "schema_version": DETAIL_SCHEMA_VERSION,
        "owner": "invest-quick-scan",
        "revision": revision,
        "report": rec.to_public_summary(),
        "markdown": markdown_text,
        "markdown_truncated": markdown_truncated,
    }


def read_strategy_report_html(reports_root: Path, report_id: str) -> tuple[bytes, str, str]:
    safe_id = _validate_report_id(report_id)
    records, _revision = _load_index(reports_root)
    rec = records.get(safe_id)
    if rec is None or rec.html_path is None or not rec.html_path.is_file():
        raise ProductError("not_found", f"未找到该策略报告的 HTML 原文：{safe_id}", 404)
    size = rec.html_path.stat().st_size
    if size > _MAX_HTML_BYTES:
        raise ProductError("output_limit", "策略报告 HTML 体积超出安全上限。", 413)
    raw = rec.html_path.read_bytes()
    return raw, rec.content_sha256, rec.html_path.name
