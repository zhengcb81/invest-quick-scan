"""Thin draft scan: ask a question set for one company with web search.

Draft only: no owner admission, no receipts, no observation import. Every scored
answer must cite URLs that came back from the actual search call; otherwise the
answer is recorded as insufficient_evidence. Providers are tried in the order
declared in docs/implementation/thin-scan-providers.json (cost/quality ranking),
with no budget-approval gate.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from iqs_scan import REPO_ROOT
from iqs_scan.foundation.api import (  # noqa: E402
    DEFAULT_SETTINGS,
    operation_scope,
    record_operation_failure,
    run_cli_entrypoint,
)
from iqs_scan.providers import api as model_config  # noqa: E402
from iqs_scan.providers import api as provider_transport  # noqa: E402
from iqs_scan.questions import api as question_bank  # noqa: E402

from ..foundation.api import RuntimeArgumentParser

ROOT = REPO_ROOT
USD_MICROS = 1_000_000

# Per-source evidence budget handed to the model. Search summaries routinely run
# 1300-1500 characters and the decisive numbers usually sit past the first third;
# a 300-character window made every question look evidence-free. Bounded so one
# oversized page still cannot dominate the prompt.
SOURCE_SUMMARY_LIMIT = DEFAULT_SETTINGS.thin_scan_source_summary_limit
# Retrieval width. The search API ranks by relevance but leans recent, so asking
# for only 5 results yields almost exclusively the last few days: with an as_of of
# 2026-10-18 that meant every source was post-cutoff and had to be dropped. Asking
# for a wider pool and filtering afterwards surfaces older material that is still
# on-topic (count=20 returned 2025-12 and 2026-H1 pages where count=5 returned only
# the past week).
SEARCH_POOL_SIZE = DEFAULT_SETTINGS.thin_scan_search_pool_size
# Sources actually handed to the model after cutoff filtering.
SEARCH_SOURCES_USED = DEFAULT_SETTINGS.thin_scan_search_sources_used
# Total evidence budget across all sources in one prompt.
SOURCE_TOTAL_LIMIT = DEFAULT_SETTINGS.thin_scan_source_total_limit
# Completion budgets. Reasoning models spend tokens on hidden reasoning before
# emitting any content: deepseek-flash burned a full 2400-token budget on
# reasoning_content and returned empty content with finish_reason=length, which
# surfaced as model_not_json on every question. A 6000-token probe produced an
# answer once but not reliably, so the bank budget is set well above the observed
# reasoning length and the scan retries once with a larger budget if exhausted.
BANK_MAX_TOKENS = DEFAULT_SETTINGS.thin_scan_bank_max_tokens
FLAT_MAX_TOKENS = DEFAULT_SETTINGS.thin_scan_flat_max_tokens


def default_basic_questions(data_root: Path | None = None):
    """Read the policy-selected questions from the declared deployment root."""
    _, modules = question_bank.load_active_bank(root=data_root)
    return [{**question, "core": question.get("comparison_role") == "core"}
            for question in question_bank.basic_questions(modules)]


post_json = provider_transport.post_json


_OFFICIAL_HTTP_DOMAINS = frozenset({
    "cninfo.com.cn",
    "sse.com.cn",
    "szse.cn",
    "bse.cn",
    "csrc.gov.cn",
    "hkexnews.hk",
    "sec.gov",
    "neeq.com.cn",
    "chinabond.com.cn",
    "shclearing.com.cn",
    "gov.cn",
})

_TRACKING_QUERY_KEYS = frozenset({
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "utm_id",
    "spm",
    "from",
    "isappinstalled",
    "scene",
    "clicktime",
    "enterid",
    "fbclid",
    "gclid",
    "ref",
})


def _is_official_disclosure_host(hostname: str) -> bool:
    host = (hostname or "").strip().lower()
    return bool(host) and any(host == d or host.endswith("." + d) for d in _OFFICIAL_HTTP_DOMAINS)


def _is_allowed_search_url(url: object) -> bool:
    """Allow https:// URLs, http:// CN/official disclosure URLs, and verified cwp:// URIs."""
    if not isinstance(url, str) or not url.strip():
        return False
    if url.startswith("cwp://"):
        return not any(ch.isspace() for ch in url) and len(url) > 6
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    if parsed.scheme == "https" and parsed.hostname:
        return True
    if parsed.scheme == "http" and _is_official_disclosure_host(parsed.hostname or ""):
        return True
    return False


def _canonicalize_url(url: str, *, keep_fragment: bool = False) -> str:
    """Canonicalize URL for citation matching (strips UTM/tracking params & normalizes official http/https)."""
    if not isinstance(url, str):
        return ""
    stripped = url.strip()
    if stripped.startswith("cwp://"):
        return stripped
    try:
        parsed = urlsplit(stripped)
    except ValueError:
        return stripped
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if scheme == "http" and _is_official_disclosure_host(host):
        scheme = "https"
    netloc = host
    if parsed.port and not ((scheme == "https" and parsed.port == 443) or (scheme == "http" and parsed.port == 80)):
        netloc = f"{host}:{parsed.port}"
    path = parsed.path.rstrip("/") or "/"
    filtered_q = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k.strip().lower() not in _TRACKING_QUERY_KEYS
    ]
    filtered_q.sort()
    query = urlencode(filtered_q, doseq=True)
    fragment = parsed.fragment if keep_fragment else ""
    return urlunsplit((scheme, netloc, path, query, fragment))


def search_with_status(provider: dict, query: str, count: int) -> tuple[list[dict], str | None]:
    """Search once and distinguish an empty result from a failed call.

    Returns (results, error). error is None only when the provider answered and
    genuinely had nothing. Missing credentials, non-200 responses and malformed
    payloads are reported instead of being flattened into an empty list, so a
    credential outage cannot masquerade as "no usable sources".
    """
    key = os.environ.get(provider["key_env"], "")
    if not key:
        return [], "search_missing_credentials:" + provider["key_env"]
    status, payload = post_json(
        provider["endpoint"],
        key,
        {"query": query, "count": count, "need_content": False},
        DEFAULT_SETTINGS.thin_scan_search_timeout_seconds,
    )
    if status == 0:
        marker = (payload or {}).get("error") if isinstance(payload, dict) else None
        return [], "search_timeout" if marker == "timeout" else "search_transport_error"
    if status != 200:
        return [], f"search_http_{status}"
    if not isinstance(payload, dict):
        return [], "search_bad_payload"
    results = payload.get("results")
    if not isinstance(results, list):
        return [], "search_bad_payload"
    out = []
    for item in results:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        if not _is_allowed_search_url(url):
            continue
        out.append({
            "url": url,
            "title": item.get("title") or "",
            "summary": item.get("summary") or item.get("snippet") or "",
            "date": item.get("date") or "",
            "site": item.get("site_name") or "",
        })
    return out, None


def _record_search_outcome(record: dict, results: list[dict], error: str | None) -> None:
    """Account for one search attempt on the question record."""
    record["searches"] = record.get("searches", 0) + 1
    if error:
        record.setdefault("problems", []).append(error)


def _parse_source_date(value):
    """Parse a source timestamp into an aware UTC datetime, or None.

    Search results arrive as ISO 8601 with offsets (2026-10-17T16:00:00+00:00) or
    as bare dates. Bare dates are treated as midnight UTC; anything unparseable
    returns None so the caller can keep the source rather than silently dropping
    it for lack of a date.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        for pattern in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S"):
            try:
                parsed = datetime.strptime(text, pattern)
                break
            except ValueError:
                continue
        else:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _cutoff_end(as_of: str):
    """End of the cutoff day, as an aware UTC instant.

    as_of is a date (2026-10-18). The cutoff covers that whole day in UTC, so a
    source stamped 2026-10-17T16:00:00+00:00 (which is 2026-10-18 in Asia/Shanghai)
    is kept rather than dropped by a naive string comparison.
    """
    try:
        day = date.fromisoformat(str(as_of)[:10])
    except ValueError:
        return None
    return datetime.combine(day, time.max, tzinfo=timezone.utc)


def filter_sources_by_cutoff(sources: list[dict], as_of: str) -> tuple[list[dict], list[dict]]:
    """Split sources into (kept, dropped_after_cutoff) for an information cutoff.

    The search API exposes no date parameter, so the cutoff is enforced here.
    Sources without a parseable date are kept and marked date_unknown: a missing
    date is not evidence of being late.
    """
    cutoff = _cutoff_end(as_of)
    if cutoff is None:
        return list(sources), []
    kept, dropped = [], []
    for source in sources:
        stamp = _parse_source_date(source.get("date"))
        if stamp is None:
            source = dict(source, date_unknown=True)
            kept.append(source)
        elif stamp <= cutoff:
            kept.append(source)
        else:
            dropped.append(source)
    return kept, dropped


def cutoff_problem(dropped: list[dict]) -> str | None:
    """Machine-readable note for the question's problems list."""
    if not dropped:
        return None
    return f"dropped_after_cutoff:{len(dropped)}"


def search(provider: dict, query: str, count: int) -> list[dict]:
    """Backwards-compatible list-shaped entrypoint."""
    return search_with_status(provider, query, count)[0]


def _evidence_block(sources: list[dict]) -> str:
    """Render sources within a bounded budget, keeping as many as fit.

    Each source gets up to SOURCE_SUMMARY_LIMIT characters of summary; the whole
    block stops growing at SOURCE_TOTAL_LIMIT so a batch of long pages cannot
    crowd out the question or exceed the model's context.
    """
    lines: list[str] = []
    used = 0
    for index, source in enumerate(sources, start=1):
        summary = source["summary"][:SOURCE_SUMMARY_LIMIT]
        block = (f"[{index}] {source['title']}\nURL: {source['url']}\n"
                 f"日期: {source['date']}\n摘要: {summary}")
        if lines and used + len(block) > SOURCE_TOTAL_LIMIT:
            break
        lines.append(block)
        used += len(block)
    return "\n\n".join(lines)


def build_prompt(question: dict, company: str, sources: list[dict], as_of: str, bank_mode: bool):
    source_text = _evidence_block(sources) or "（本次没有检索到可用来源）"
    if bank_mode and question.get("prompt"):
        base = question["prompt"]
        expected = question.get("prompt_sha256")
        actual = hashlib.sha256(base.encode("utf-8")).hexdigest()
        if expected and actual != expected:
            raise ValueError("manifest prompt hash mismatch for " + str(question.get("id")))
        prompt = (base + "\n\n本次真实检索结果（只可引用这些 URL）：\n" + source_text
                  + "\n\n只输出上述外层 JSON，description 内的 evidence 只填上面出现过的 URL。")
        return prompt, "manifest_full", True
    qtext = question.get("question") or ""
    extra = ""
    if question.get("evidence"):
        extra += "证据关注：" + "；".join(str(x) for x in question["evidence"]) + "\n"
    if question.get("anchors"):
        extra += "评分锚点：" + "；".join(f"{k}={v}" for k, v in question["anchors"].items()) + "\n"
    prompt = (
        "你是严谨的公司研究员。只根据下面给出的检索结果回答，不要使用记忆补充事实。\n"
        "如果证据不足，必须返回 insufficient_evidence，不要猜分数。\n\n"
        f"公司：{company}\n问题：{qtext}\n{extra}信息截止：{as_of}\n\n"
        f"检索结果：\n{source_text}\n\n"
        "只输出一个 JSON 对象，不要 markdown，不要解释。格式：\n"
        '{"status":"scored" 或 "insufficient_evidence" 或 "not_applicable","score":1-10 的整数或 null,'
        '"summary":"不超过120字的结论","evidence":["只填上面出现过的 URL"]}\n'
        "规则：status=scored 时 score 必须是 1-10 的整数且 evidence 至少 1 条；"
        "status=insufficient_evidence 时 score 为 null。"
        "仅当有来源证明问题的经济口径不适用（如金融公司的普通企业周转率）时，"
        "可返回not_applicable，score为null，summary说明原因且evidence至少1条；缺数据仍为insufficient_evidence。"
    )
    return prompt, "brief", False


def normalize_bank_answer(raw: dict) -> dict:
    # A transport or budget error must survive normalization, otherwise the retry
    # logic in main() cannot see it: a truncated answer would be flattened into a
    # plain insufficient_evidence result and never retried with a bigger budget.
    if isinstance(raw, dict) and raw.get("error"):
        return raw
    inner = raw
    description = raw.get("description")
    if isinstance(description, str):
        try:
            parsed = json.loads(description)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            inner = parsed
    evidence = inner.get("evidence")
    urls = []
    for entry in evidence or []:
        if isinstance(entry, dict) and isinstance(entry.get("url"), str):
            urls.append(entry["url"])
        elif isinstance(entry, str):
            urls.append(entry)
    status = inner.get("status") or ("scored" if isinstance(inner.get("score"), int) else "insufficient_evidence")
    score = inner.get("score") if status == "scored" else None
    return {
        "status": status,
        "score": score,
        "summary": inner.get("rationale") or raw.get("summary") or "",
        "evidence": urls,
        "counterevidence": inner.get("counterevidence"),
    }


def ask_model(provider: dict, prompt: str, max_tokens: int = 1200) -> dict:
    """Compatibility entry point; orchestration and experiments use the API."""
    return model_config.ask_model(provider, prompt, max_tokens, transport=post_json)


def clean_answer(raw: dict, sources: list[dict]) -> tuple[dict, list[str]]:
    problems = []
    allowed = {s["url"]: s for s in sources}
    allowed_canon_frag: dict[str, dict] = {}
    allowed_canon_base: dict[str, dict] = {}
    for s in sources:
        cf = _canonicalize_url(s["url"], keep_fragment=True)
        cb = _canonicalize_url(s["url"], keep_fragment=False)
        allowed_canon_frag.setdefault(cf, s)
        allowed_canon_base.setdefault(cb, s)

    def _match_source(url: str) -> dict | None:
        if url in allowed:
            return allowed[url]
        cf = _canonicalize_url(url, keep_fragment=True)
        if cf in allowed_canon_frag:
            return allowed_canon_frag[cf]
        cb = _canonicalize_url(url, keep_fragment=False)
        if cb in allowed_canon_base:
            return allowed_canon_base[cb]
        return None

    status = raw.get("status")
    score = raw.get("score")
    summary = raw.get("summary") if isinstance(raw.get("summary"), str) else ""
    evidence_urls = [u for u in (raw.get("evidence") or []) if isinstance(u, str)]
    matched_sources: list[dict] = []
    seen_urls: set[str] = set()
    unknown: list[str] = []
    for u in evidence_urls:
        hit = _match_source(u)
        if hit is None:
            unknown.append(u)
            continue
        if hit["url"] not in seen_urls:
            seen_urls.add(hit["url"])
            matched_sources.append(hit)
    if unknown:
        problems.append("dropped_unknown_urls:" + ",".join(unknown[:3]))
    if status == "scored":
        if type(score) is not int or not 1 <= score <= 10:
            status, score, problems = "insufficient_evidence", None, problems + ["score_invalid"]
        elif not matched_sources:
            status, score = "insufficient_evidence", None
            problems.append("no_evidence_urls")
    elif status == "not_applicable":
        if not matched_sources or not summary:
            status = "insufficient_evidence"
            problems.append("not_applicable_without_basis")
    elif status != "insufficient_evidence":
        status, score = "insufficient_evidence", None
        problems.append("status_invalid")
    if status != "scored":
        score = None
        if not summary:
            summary = "本次检索未提供可核验的结构性证据。"
    evidence = [{"url": s["url"], "title": s["title"], "date": s["date"]} for s in matched_sources]
    return {"status": status, "score": score, "summary": str(summary)[:300], "evidence": evidence}, problems


def render(company: str, answers: list[dict], meta: dict, out: Path) -> None:
    rows = []
    for a in answers:
        ev = "<br>".join(f'<a href="{html.escape(e["url"])}">{html.escape(e["title"] or e["url"])}</a>' for e in a["evidence"])
        rows.append(
            "<tr><td>{}<br><span class='q'>{}</span></td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                html.escape(a["question_id"]), html.escape(a["question"]),
                html.escape({"scored": "已评分", "not_applicable": "不适用"}.get(a["status"], "证据不足")),
                html.escape(str(a["score"])) if a["score"] is not None else "-",
                html.escape(a["summary"]), ev or "-",
            )
        )
    identity = meta.get("bank")
    summary = meta.get("summary") or {}
    question_count = len(answers)
    if identity:
        bank_line = ("题库：" + str(identity.get("package_id"))[:20] + "… · "
                     + str(len(identity.get("modules") or [])) + " 模块 · "
                     + str(summary.get("core_scored")) + "/" + str(summary.get("core_total")) + " 核心题有分 · "
                     + str(summary.get("context_scored")) + "/" + str(summary.get("context_total")) + " 扩展题有分"
                     + " · 均值为草稿口径（非正式聚合）")
    else:
        bank_line = f"题库：未绑定（仅 {question_count} 题通用清单，结果不可版本化重放）"
    page = """<!doctype html><html lang="zh"><meta charset="utf-8">
<title>__COMPANY__ 薄草稿</title>
<style>body{font:14px/1.6 system-ui,"Microsoft YaHei";max-width:1100px;margin:32px auto;padding:0 16px;color:#1f2328}
table{width:100%;border-collapse:collapse}th,td{border-bottom:1px solid #e5e7eb;padding:8px;text-align:left;vertical-align:top}
.q{color:#6b7280;font-size:12px}.warn{background:#fffbeb;border:1px solid #fde68a;padding:10px 12px;border-radius:8px}</style>
<h1>__COMPANY__ · __COUNT__ 题薄草稿</h1>
<p class="warn"><b>草稿，非正式入账</b>：没有 owner 凭证、没有预算预留、没有观察入库。分数只用于先看方向，不能当正式结论或投资建议。</p>
<p>生成 __WHEN__ · 搜索 __SEARCHES__ 次 · 模型调用 __CALLS__ 次 · 搜索成本约 $__COST__</p>
<p>__BANK_LINE__</p>
<table><tr><th>问题</th><th>状态</th><th>分</th><th>结论</th><th>来源</th></tr>__ROWS__</table>
</body></html>"""
    page = (page.replace("__COMPANY__", html.escape(company))
                .replace("__COUNT__", str(question_count))
                .replace("__WHEN__", html.escape(meta["when"]))
                .replace("__SEARCHES__", str(meta["searches"]))
                .replace("__CALLS__", str(meta["calls"]))
                .replace("__COST__", f"{meta['cost_micros']/USD_MICROS:.4f}")
                .replace("__BANK_LINE__", html.escape(bank_line))
                .replace("__ROWS__", "".join(rows)))
    out.write_text(page, encoding="utf-8")


@operation_scope()
def main(argv=None, *, default_data_root: Path | None = ROOT) -> int:
    parser = RuntimeArgumentParser(description=__doc__)
    parser.add_argument("--company", required=True)
    parser.add_argument("--data-root", type=Path, default=default_data_root,
                        help="Configured IQS question bank and provider directory.")
    parser.add_argument("--model-config", type=Path, help="Explicit model and search route configuration.")
    parser.add_argument("--questions", type=Path,
                        help="显式兼容清单；不传则动态读取通用核心+杜邦+五力基础必做题")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-searches-per-question", type=int, default=1)
    parser.add_argument("--limit", type=int, default=None,
                        help="最多扫描多少题；默认取清单全部题目（不写死题数）")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--as-of")
    parser.add_argument("--bank-manifest", type=Path,
                        help="composed manifest.json from scripts/question_sets.py compose")
    args = parser.parse_args(argv)
    today_utc = datetime.now(timezone.utc).date().isoformat()
    bank = None
    if args.bank_manifest:
        bank = question_bank.load_bank_manifest(args.bank_manifest)
        questions = bank["questions"]
        as_of = args.as_of or bank["identity"].get("as_of") or today_utc
    else:
        if args.questions is None:
            if args.data_root is None:
                parser.error("provide --data-root, --questions, or --bank-manifest for the draft questions")
            questions = default_basic_questions(args.data_root)
        else:
            catalog = json.loads(args.questions.read_text(encoding="utf-8-sig"))
            questions = catalog["questions"]
            for q in questions:
                q["core"] = q.get("comparison_role", "core") == "core"
        as_of = args.as_of or today_utc
    if args.limit is not None:
        questions = questions[: args.limit]
    routing = None
    if not args.dry_run:
        config = args.model_config
        if config is None:
            if args.data_root is None:
                parser.error("provide --model-config or --data-root for live draft routes")
            config = args.data_root / "config/models.json"
        try:
            routing = model_config.draft_routes(config)
        except (OSError, ValueError, KeyError, TypeError) as error:
            record_operation_failure(error, "draft.provider_config", code="draft_provider_config_unavailable")
            parser.exit(2, "Cannot read the configured draft provider routes.\n")
    args.out.mkdir(parents=True, exist_ok=True)
    spent = 0
    searches = calls = 0
    answers = []
    log = []
    for q in questions:
        record = {"question_id": q["id"], "question": q["question"], "status": "insufficient_evidence",
                  "score": None, "summary": "", "evidence": [], "searches": 0, "problems": [],
                  "module_id": q.get("module_id"), "construct_id": q.get("construct_id"),
                  "core": bool(q.get("core", True)),
                  "comparison_role": q.get("comparison_role"),
                  "aggregation": q.get("aggregation"),
                  "prompt_sha256": q.get("prompt_sha256"),
                  "semantic_sha256": q.get("semantic_sha256"),
                  "definition_sha256": q.get("definition_sha256")}
        sources = []
        if routing is None:
            record["summary"] = "dry-run：未调用搜索或模型。"
        else:
            search_provider, models = routing
            for attempt in range(max(1, args.max_searches_per_question)):
                # Bias the query toward the cutoff year instead of a hardcoded
                # "2025 2026": a scan with as_of=2026-10-18 should not invite
                # 2027 material, and the year hint is the only date lever the
                # search API exposes.
                cutoff_year = str(as_of)[:4] if str(as_of)[:4].isdigit() else ""
                year_hint = (cutoff_year + " " + str(int(cutoff_year) - 1)) if cutoff_year else ""
                query = (args.company + " " + q["question"] + (" " + year_hint if year_hint else ""))[:220]
                with provider_transport.provider_question_scope(q["id"]):
                    found, search_error = search_with_status(search_provider, query, SEARCH_POOL_SIZE)
                _record_search_outcome(record, found, search_error)
                searches += 1
                spent += int(search_provider.get("cost_micros", 0))
                if found:
                    sources.extend(found)
                    break
            seen: set[str] = set()
            deduped_sources = []
            for s in sources:
                if s["url"] not in seen:
                    seen.add(s["url"])
                    deduped_sources.append(s)
            sources = deduped_sources
            # The search API has no date parameter, so drop anything published after
            # the information cutoff before it can reach the prompt. Otherwise the
            # model sees only late material, refuses to cite it, and the question is
            # recorded as evidence-free when the real problem is the retrieval window.
            sources, late_sources = filter_sources_by_cutoff(sources, as_of)
            cutoff_note = cutoff_problem(late_sources)
            if cutoff_note:
                record["problems"].append(cutoff_note)
            # Keep the best-ranked survivors, but no more than the model should see.
            sources = sources[:SEARCH_SOURCES_USED]
            if not sources:
                if any(str(problem).startswith("search_") for problem in record["problems"]):
                    record["summary"] = "检索调用失败（见 problems），未进入模型；不伪造结论。"
                elif cutoff_note:
                    record["summary"] = (
                        f"检索到 {len(late_sources)} 条来源，但全部晚于截止日 {as_of}，"
                        "按红线不予引用，标为证据不足。")
                else:
                    record["summary"] = "检索无可用来源，标为证据不足。"
            else:
                prompt, prompt_mode, prompt_verified = build_prompt(
                    q, args.company, sources, as_of, bank is not None)
                record["prompt_mode"] = prompt_mode
                record["prompt_verified"] = prompt_verified
                record["dispatch_prompt_sha256"] = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
                raw = None
                budget = BANK_MAX_TOKENS if bank else FLAT_MAX_TOKENS
                for provider in models:
                    for attempt in range(2):
                        with provider_transport.provider_question_scope(q["id"]):
                            candidate = ask_model(provider, prompt, budget)
                        if bank is not None:
                            candidate = normalize_bank_answer(candidate)
                        candidate_error = candidate.get("error")
                        # Retry once on a malformed answer, and once with a larger
                        # budget when reasoning consumed the whole allowance.
                        if attempt == 0 and candidate_error == "model_not_json":
                            continue
                        if attempt == 0 and candidate_error == "model_truncated_no_content":
                            budget = int(budget * 2)
                            continue
                        raw = candidate
                        break
                    if raw is not None and "error" not in raw:
                        break
                if raw is None or "error" in raw:
                    record["problems"].append((raw or {}).get("error", "model_failed"))
                    record["summary"] = "模型调用失败，保留证据不足。"
                else:
                    calls += 1
                    record["model"] = provider.get("model")
                    record["provider_id"] = provider.get("id")
                    cleaned, problems = clean_answer(raw, sources)
                    record.update(cleaned)
                    record["problems"].extend(problems)
                    record["usage"] = raw.get("_usage")
                    if not record["summary"]:
                        record["summary"] = "（模型未给出结论）"
        answers.append(record)
        log.append({"question_id": q["id"], "searches": record["searches"], "status": record["status"],
                    "problems": record["problems"]})
    summary = question_bank.summarize_bank(answers)
    identity = bank["identity"] if bank else None
    meta = {"when": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "searches": searches, "calls": calls, "cost_micros": spent,
            "bank": identity, "summary": summary}
    (args.out / "answers.json").write_text(json.dumps(
        {"company": args.company, "draft": True, "verified": False, "as_of": as_of,
         "importable": bank is not None,
         "provenance": "versioned_bank" if bank is not None else "unversioned_flat_list",
         "bank": identity, "summary": summary, "meta": meta, "answers": answers},
        ensure_ascii=False, indent=2), encoding="utf-8")
    (args.out / "run-log.json").write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
    render(args.company, answers, meta, args.out / "index.html")
    scored = sum(1 for a in answers if a["status"] == "scored")
    print(json.dumps({"company": args.company, "questions": len(answers), "scored": scored,
                      "core": summary, "bank": None if identity is None else identity["package_id"],
                      "searches": searches, "calls": calls,
                      "search_cost_usd": round(spent / USD_MICROS, 4), "out": str(args.out)}, ensure_ascii=False))
    return 0


def installed_main(argv=None) -> int:
    """The installed entry uses selected data and config rather than a checkout."""
    return run_cli_entrypoint(lambda: main(argv, default_data_root=None), stage="iqs.thin_scan")
