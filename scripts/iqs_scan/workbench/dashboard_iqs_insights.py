"""Read-only background monitor, observation leaderboard, and company answer views.

Reads strictly from existing IQS/StockWiki/StockQA SQLite stores and JSONL receipts
in read-only URI mode (zero writes, zero LLM calls, zero secret or host-path leaks).
Observation-level averages are explicitly labeled as question-observation stats and
never impersonate owner-level formal company assessments.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import sqlite3
import threading
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from ..providers.model_config import load_zero_cost_models
from .dashboard_configuration import ProductError
from .iqs_queries import (
    read_leaderboard_observations_cached,
    read_observations_summary_and_latest_cached,
)

DEFAULT_TARGET_QUESTIONS = 36

__all__ = [
    "DIMENSION_LABELS",
    "LENS_ALERT_LABELS",
    "MOAT_ARCHETYPES",
    "SECTOR_LABELS",
    "read_background_monitor",
    "read_company_answers",
    "read_leaderboard",
    "warm_insights_caches",
]

SCORE_SEMANTICS_NOTE = (
    "质量分基于六维核心构念加权与置信度计算（不含杜邦/波特/原型诊断题，纯核心分另见 core_quality_score；"
    "核心否决题≤3分或排雷透镜确认高危封顶4.5，颠覆/高息冰块/左尾透镜硬门禁封顶5.0）；"
    "吸引力分结合估值/预期(60%)与成长/拐点(40%)；"
    "反转赔率分为周期底部与困境反转双轨尺（估值催化40%+出清拐点35%+寒冬存续25%，命中行业颠覆封顶3.5、治理/财务/偿债或摊薄否决封顶3.8、供给未出清/仍失血封顶4.8）；"
    "观测均分为全部已评分题目算术均值。均仅供横向初筛参考，不代表 owner 正式公司评估总分。"
)

MOAT_ARCHETYPES: tuple[dict[str, str], ...] = (
    {"archetype": "friendly_middleman", "question_id": "ARCH_01", "label": "友好中介"},
    {"archetype": "critical_component", "question_id": "ARCH_02", "label": "低占比关键部件"},
    {"archetype": "razor_blade", "question_id": "ARCH_03", "label": "高值耗材/售后"},
    {"archetype": "network_effects", "question_id": "ARCH_04", "label": "多边网络效应"},
    {"archetype": "scale_shared", "question_id": "ARCH_05", "label": "规模经济共享"},
    {"archetype": "toll_pricing", "question_id": "ARCH_06", "label": "稀缺特许/提价收费站"},
    {"archetype": "workflow_lockin", "question_id": "ARCH_07", "label": "深度工作流/标准锁定"},
)
_MOAT_ARCHETYPE_FILTER_VALUES = frozenset(
    {"any_verified", *(item["archetype"] for item in MOAT_ARCHETYPES)}
)
_ARCHETYPE_VERIFIED_MIN = 7.0
_ARCHETYPE_TRAP_MAX = 4.0

LENS_ALERT_LABELS: dict[str, tuple[str, str]] = {
    "accounting_redflags_deep": ("财务排雷", "red_flag"),
    "governance_redflags_deep": ("治理排雷", "red_flag"),
    "solvency_stress_deep": ("偿债排雷", "red_flag"),
    "semi_equip_mat_deep": ("半导体设备材料", "subtype"),
    "semi_foundry_osat_deep": ("晶圆代工封测", "subtype"),
    "pharma_biotech_deep": ("创新药管线", "subtype"),
    "healthcare_services_cxo_deep": ("医疗服务/CXO", "subtype"),
    "premium_baijiu_luxury_deep": ("高端酒/奢侈品", "subtype"),
    "exchange_data_infra_deep": ("交易所/数据设施", "subtype"),
    "global_expansion_deep": ("出海扩张", "alpha"),
    "shareholder_yield_asset_deep": ("隐蔽资产/股东回报", "alpha"),
    "middleman_deep": ("深挖·友好中介", "archetype"),
    "critical_part_deep": ("深挖·关键部件", "archetype"),
    "razor_blade_deep": ("深挖·高值耗材", "archetype"),
    "network_deep": ("深挖·网络效应", "archetype"),
    "scale_shared_deep": ("深挖·规模共享", "archetype"),
    "toll_pricing_deep": ("深挖·提价收费站", "archetype"),
    "workflow_lockin_deep": ("深挖·工作流锁定", "archetype"),
    "cycle_clearing_deep": ("周期出清/反颠覆", "reversal"),
    "turnaround_viability_deep": ("困境真伪/反颠覆", "reversal"),
    "aidd_discovery_platform_deep": ("AI制药干湿闭环", "subtype"),
    "aidd_enablers_manufacturing_deep": ("AIDD卖水人/咽喉", "subtype"),
    "ai_software_moat_deep": ("AI软件铁轨/去席位", "paradigm_disruption"),
    "ai_knowledge_intermediary_deep": ("AI知识服务/反去中介", "paradigm_disruption"),
    "ai_societal_deflation_deep": ("AI社会/就业与政策干预风险", "paradigm_disruption"),
    "ai_cyber_agentic_security_deep": ("网安/NHI智能体防御", "paradigm_disruption"),
    "ai_science_eda_simulation_deep": ("AI科学/EDA物理验证", "paradigm_disruption"),
    "ai_media_agentic_commerce_deep": ("生成式内容/智能体商业冲击", "paradigm_disruption"),
    "buy_side_inversion_catalyst_deep": ("买方逆向/催化剂量化", "alpha"),
    "chain_retail_fnb_deep": ("连锁零售/餐饮", "subtype"),
    "power_grid_ai_infra_deep": ("电力电网/AI基建", "subtype"),
    "specialty_materials_deep": ("特种配方材料", "subtype"),
    "bank_differentiation_deep": ("银行分化/零售财富", "subtype"),
}

# Built-in fallback scoring gates for v3.x historical observations whose module JSON
# predates v4.0.0 `metadata.scoring_gate`. Modules declaring `metadata.scoring_gate`
# override these dynamically without Python code changes.
_DEFAULT_LENS_SCORING_GATES: dict[str, dict[str, Any]] = {
    "accounting_redflags_deep": {
        "max_quality_cap": 4.5,
        "question_threshold": 3.0,
        "avg_threshold": 4.0,
        "reason_label": "财务排雷确认高危风险",
    },
    "governance_redflags_deep": {
        "max_quality_cap": 4.5,
        "question_threshold": 3.0,
        "avg_threshold": 4.0,
        "reason_label": "治理排雷确认掏空/控制权风险",
    },
    "solvency_stress_deep": {
        "max_quality_cap": 4.5,
        "question_threshold": 3.0,
        "avg_threshold": 4.0,
        "reason_label": "偿债排雷确认流动性危机",
    },
    "ai_software_moat_deep": {
        "max_quality_cap": 5.0,
        "gate_question_ids": ["AISOFT_01", "AISOFT_02", "AISOFT_01_V4", "AISOFT_02_V4"],
        "question_threshold": 3.0,
        "reason_label": "AI软件颠覆/去席位危机",
    },
    "ai_knowledge_intermediary_deep": {
        "max_quality_cap": 5.0,
        "gate_question_ids": ["AIKNOW_01", "AIKNOW_03", "AIKNOW_01_V4", "AIKNOW_03_V4"],
        "question_threshold": 3.0,
        "reason_label": "AI知识服务去中介化危机",
    },
    "aidd_discovery_platform_deep": {
        "max_quality_cap": 5.0,
        "gate_question_ids": ["AIDDDISC_01", "AIDDDISC_04", "AIDDDISC_01_V4", "AIDDDISC_04_V4"],
        "question_threshold": 3.0,
        "reason_label": "AI制药平台伪壁垒/低转化风险",
    },
    "aidd_enablers_manufacturing_deep": {
        "max_quality_cap": 5.0,
        "gate_question_ids": ["AIDDENAB_01", "AIDDENAB_04", "AIDDENAB_01_V4", "AIDDENAB_04_V4"],
        "question_threshold": 3.0,
        "reason_label": "AIDD卖水人路线可绕开风险",
    },
    "shareholder_yield_asset_deep": {
        "max_quality_cap": 5.0,
        "gate_question_ids": ["SHYIELD_04", "SHYIELD_05", "SHYIELD_04_V4", "SHYIELD_05_V4"],
        "question_threshold": 3.0,
        "reason_label": "高息冰块/派息不可持续风险",
    },
    "buy_side_inversion_catalyst_deep": {
        "max_quality_cap": 5.0,
        "gate_question_ids": ["BSIC_01", "BSIC_02", "BSIC_01_V4", "BSIC_02_V4"],
        "question_threshold": 3.0,
        "reason_label": "买方左尾重创/资本减值风险",
    },
    "ai_societal_deflation_deep": {
        "max_quality_cap": 5.0,
        "gate_question_ids": ["AISOC_01", "AISOC_02", "AISOC_03", "AISOC_04", "AISOC_05"],
        "question_threshold": 3.0,
        "reason_label": "AI社会通缩/政策限裁与就业结构崩塌风险",
    },
    "ai_cyber_agentic_security_deep": {
        "max_quality_cap": 5.0,
        "gate_question_ids": ["AICYB_01", "AICYB_03"],
        "question_threshold": 3.0,
        "reason_label": "传统人头席位安全或人工SOC外包遭AI与云平台挤压",
    },
    "ai_science_eda_simulation_deep": {
        "max_quality_cap": 5.0,
        "gate_question_ids": ["AISCI_01", "AISCI_02"],
        "question_threshold": 3.0,
        "reason_label": "缺乏物理验证咽喉或被AI绘图与工艺迁徙挤压利润池",
    },
    "ai_media_agentic_commerce_deep": {
        "max_quality_cap": 5.0,
        "gate_question_ids": ["AIMAC_01", "AIMAC_02"],
        "question_threshold": 3.0,
        "reason_label": "生成式内容供给爆炸或智能体商业去中介化风险",
    },
}
_REVERSAL_STATUS_FILTER_VALUES = frozenset({"any", "eligible", "premature", "blocked"})
_REVERSAL_TRIGGER_MODULES = frozenset({
    "cycle_clearing_deep",
    "turnaround_viability_deep",
    "cyclical",
    "turnaround",
    "declining",
    "recovery",
    "distressed",
})
_REVERSAL_DISRUPTION_CAP = 3.5
_REVERSAL_VETO_WIPEOUT_CAP = 3.8
_REVERSAL_PREMATURE_CAP = 4.8
_REVERSAL_GATE_THRESHOLD = 3.0
_REVERSAL_WEIGHTS: dict[str, float] = {
    "valuation": 40.0,
    "clearing": 35.0,
    "survivor": 25.0,
}
_REVERSAL_VALUATION_QIDS = frozenset({
    "EXP_01", "EXP_03", "EXP_04", "CYCLICAL_04", "DECLINING_04", "SHYIELD_01", "SHYIELD_02",
})
_REVERSAL_CLEARING_QIDS = frozenset({
    "CYCCLR_01", "CYCCLR_02", "CYCCLR_03",
    "TURNVIA_01", "TURNVIA_02", "TURNVIA_03",
    "CYCLICAL_01", "CYCLICAL_02", "CYCLICAL_03",
    "TURNAROUND_01", "TURNAROUND_02", "TURNAROUND_03", "TURNAROUND_04",
    "RECOVERY_01", "RECOVERY_02", "RECOVERY_03", "RECOVERY_04",
    "DECLINING_01", "DECLINING_02", "DECLINING_03",
    "EXP_02",
})
_REVERSAL_SURVIVOR_CONSTRUCTS = frozenset({
    "IQS_05", "IQS_12", "IQS_13", "IQS_14", "IQS_16", "IQS_18",
})
_LENS_ALERT_AVG_MAX = 4.5
_LENS_ALERT_MIN_MAX = 3.0
_LENS_SEVERE_AVG_MAX = 3.5
_LENS_SEVERE_MIN_MAX = 2.0

_QUALITY_WEIGHTS: dict[str, float] = {
    "business": 20.0,
    "moat": 20.0,
    "execution": 15.0,
    "financial": 20.0,
    "governance": 15.0,
    "resilience": 10.0,
}
_ATTRACTIVENESS_WEIGHTS: dict[str, float] = {
    "valuation": 60.0,
    "growth": 40.0,
}
_CONFIDENCE_WEIGHTS: dict[str, float] = {
    "high": 1.0,
    "medium": 0.85,
    "low": 0.5,
}
_CRITICAL_VETO_THRESHOLD = 3.0
_CRITICAL_VETO_CAP = 4.5
_CRITICAL_CONSTRUCT_LABELS: dict[str, str] = {
    "IQS_12": "会计可信度",
    "IQS_13": "治理/小股东保护",
    "IQS_16": "两年刚性兑付",
}

DIMENSION_LABELS: dict[str, str] = {
    "business": "商业模式",
    "moat": "护城河",
    "financial": "财务质量",
    "growth": "成长性",
    "governance": "公司治理",
    "resilience": "抗风险",
    "execution": "执行力",
    "valuation": "估值与回报",
}
_DIMENSION_ORDER: list[str] = list(DIMENSION_LABELS.keys())

SECTOR_LABELS: dict[str, str] = {
    "consumer": "消费品",
    "industrial": "工业制造",
    "aerospace_defense": "国防军工与航空航天",
    "materials": "化工与材料",
    "semiconductors": "半导体",
    "hardware": "科技硬件",
    "software": "软件与云",
    "energy_transition": "新能源与储能",
    "healthcare": "医药医疗",
    "medtech": "医疗器械",
    "internet": "互联网平台",
    "construction": "建筑与建材",
    "auto": "汽车及零部件",
    "leisure_media": "文旅与传媒",
    "professional_services": "专业服务",
    "capital_markets": "券商与资本市场",
    "utilities": "公用事业",
    "transport": "交通运输",
    "insurer": "保险",
    "property_developer": "房地产开发",
    "property_owner": "持有型物业/REIT",
    "retail": "零售",
    "resources": "资源与矿业",
    "agriculture": "农业与食品原料",
}

_NON_SECTOR_MODULE_IDS = frozenset({
    "operating",
    "mature",
    "scaling",
    "cyclical",
    "turnaround",
    "commercialization",
    "pre_revenue",
    "validation",
    "declining",
    "distressed",
    "dupont",
    "porter",
    "recovery",
    "common",
    "market_expectations",
    "moat_archetypes",
    "ai_societal_shock_radar",
    "ai_societal_deflation_deep",
    "ai_cyber_agentic_security_deep",
    "ai_science_eda_simulation_deep",
    "ai_media_agentic_commerce_deep",
    "middleman_deep",
    "critical_part_deep",
    "razor_blade_deep",
    "network_deep",
    "scale_shared_deep",
    "toll_pricing_deep",
    "workflow_lockin_deep",
    "accounting_redflags_deep",
    "governance_redflags_deep",
    "solvency_stress_deep",
    "global_expansion_deep",
    "shareholder_yield_asset_deep",
    "semi_equip_mat_deep",
    "semi_foundry_osat_deep",
    "pharma_biotech_deep",
    "healthcare_services_cxo_deep",
    "premium_baijiu_luxury_deep",
    "exchange_data_infra_deep",
    "cycle_clearing_deep",
    "turnaround_viability_deep",
    "aidd_discovery_platform_deep",
    "aidd_enablers_manufacturing_deep",
    "ai_software_moat_deep",
    "ai_knowledge_intermediary_deep",
    "buy_side_inversion_catalyst_deep",
    "chain_retail_fnb_deep",
    "power_grid_ai_infra_deep",
    "specialty_materials_deep",
    "bank_differentiation_deep",
})

_BUILTIN_NAME_ALIASES: dict[str, tuple[str, ...]] = {
    "microsoft corp": ("微软", "microsoft"),
    "tencent holdings limited": ("腾讯", "腾讯控股", "tencent"),
    "novo nordisk a s": ("诺和诺德", "novo nordisk"),
    "alphabet inc.": ("谷歌", "字母表", "google", "alphabet"),
    "snowflake inc.": ("雪花", "snowflake"),
    "tal education group": ("好未来", "学而思", "tal"),
    "阿里巴巴集团控股有限公司": ("阿里", "阿里巴巴", "alibaba", "baba"),
    "figma, inc.": ("figma",),
    "mongodb, inc.": ("mongodb", "mongo"),
}

_COMPLETED_STATUSES = frozenset({
    "scored",
    "answered",
    "insufficient_evidence",
    "not_applicable",
    "ambiguous",
})
_RESERVED_BUDGET_STATUSES = (
    "reserved",
    "in_flight",
    "uncertain",
    "outcome_uncertain",
    "response_unpriced",
    "failure_unpriced",
)
_HARD_FAILURE_STATUSES = frozenset({
    "failed",
    "prepare_failed",
    "prepare_blocked",
    "execution_failed",
    "blocked",
})
_DELIVERY_PENDING_STATUSES = frozenset({"delivery_pending"})
_SUCCESS_TICK_COMPANY_STATUSES = frozenset({"completed", "cached", "delivered"})

_ENTITY_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_MARKET_PRIORITY = {"CN": 0, "HK": 1, "US": 2}

_CATALOG_LOCK = threading.Lock()
_CATALOG_CACHE: dict[tuple[str, str | None], dict[str, Any]] = {}
_PROFILE_SPECS_LOCK = threading.Lock()
_PROFILE_SPECS_CACHE: dict[tuple[Any, ...], dict[str, dict[str, Any]]] = {}
_PROFILE_SPECS_WARMING: set[tuple[Any, ...]] = set()
_ALIASES_LOCK = threading.Lock()
_ALIASES_CACHE: dict[tuple[str, int, int], tuple[dict[str, set[str]], dict[str, set[str]]]] = {}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dimension_sort_key(dim: str) -> tuple[int, str]:
    try:
        return (_DIMENSION_ORDER.index(dim), dim)
    except ValueError:
        return (len(_DIMENSION_ORDER), dim)


def _dimension_label(dim: str) -> str:
    if dim in DIMENSION_LABELS:
        return DIMENSION_LABELS[dim]
    if dim == "facts":
        return "事实核查"
    if dim == "other":
        return "其他"
    return dim


def _open_readonly_sqlite(path: Path) -> sqlite3.Connection:
    resolved = path.resolve()
    conn = sqlite3.connect(f"file:{resolved.as_posix()}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def _resolve_scan_db_path(config: Mapping[str, Any]) -> Path | None:
    raw_ws = config.get("workspace_root")
    if isinstance(raw_ws, str) and raw_ws.strip():
        return Path(raw_ws.strip()) / "data" / "quick_scan" / "scan.sqlite"
    return None


def _read_json_file(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _read_runs_jsonl_once(state_root: Path) -> list[dict[str, Any]]:
    runs_path = state_root / "iqs-background-runs.jsonl"
    if not runs_path.is_file():
        return []
    try:
        lines = runs_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    records: list[dict[str, Any]] = []
    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            continue
        try:
            item = json.loads(stripped)
        except ValueError:
            continue
        if isinstance(item, dict):
            records.append(item)
    return records


def _load_zero_cost_models(
    iqs_root: Path,
    config: Mapping[str, Any],
) -> frozenset[tuple[str, str]]:
    """Return `(provider_lower, model_lower)` pairs configured at $0/token (subscription).

    Delegates to the single shared helper in ``iqs_scan.providers.model_config``.
    """
    return load_zero_cost_models(iqs_root, config)


def _extract_entity_sectors(
    config: Mapping[str, Any],
    *,
    extra_non_sector_ids: frozenset[str] | set[str] = frozenset(),
) -> dict[str, str]:
    """Extract canonical industry sector IDs from `config['prepare']['routing_profiles']`."""
    raw_prepare = config.get("prepare")
    prepare_section: Mapping[str, Any] = raw_prepare if isinstance(raw_prepare, Mapping) else {}
    raw_rp = prepare_section.get("routing_profiles")
    routing_profiles = raw_rp if isinstance(raw_rp, Mapping) else None
    if not routing_profiles:
        return {}
    non_sectors = _NON_SECTOR_MODULE_IDS | set(extra_non_sector_ids)
    sectors: dict[str, str] = {}
    for profile_id in sorted(routing_profiles):
        entry = routing_profiles[profile_id]
        if not isinstance(entry, Mapping):
            continue
        eid = entry.get("entity_id")
        if not isinstance(eid, str) or not eid.strip() or eid in sectors:
            continue
        facts = entry.get("verified_facts")
        if not isinstance(facts, list):
            continue
        preferred: str | None = None
        fallback_known: str | None = None
        fallback_other: str | None = None
        for fact in facts:
            if not isinstance(fact, Mapping):
                continue
            mid = fact.get("module_id")
            if not isinstance(mid, str):
                continue
            mid_clean = mid.strip()
            if not mid_clean or mid_clean in non_sectors:
                continue
            conf = fact.get("confidence")
            if mid_clean in SECTOR_LABELS:
                if conf in {"high", "medium"} and preferred is None:
                    preferred = mid_clean
                elif fallback_known is None:
                    fallback_known = mid_clean
            elif fallback_other is None:
                fallback_other = mid_clean
        chosen = preferred or fallback_known or fallback_other
        if chosen:
            sectors[eid] = chosen
    return sectors


def _extract_entity_profile_modules(config: Mapping[str, Any]) -> dict[str, set[str]]:
    """Extract routed module IDs (e.g. cyclical/turnaround/declining/distressed) per entity."""
    raw_prepare = config.get("prepare")
    prepare_section: Mapping[str, Any] = raw_prepare if isinstance(raw_prepare, Mapping) else {}
    raw_rp = prepare_section.get("routing_profiles")
    routing_profiles = raw_rp if isinstance(raw_rp, Mapping) else None
    if not routing_profiles:
        return {}
    by_entity: dict[str, set[str]] = {}
    for profile_id in sorted(routing_profiles):
        entry = routing_profiles[profile_id]
        if not isinstance(entry, Mapping):
            continue
        eid = entry.get("entity_id")
        if not isinstance(eid, str) or not eid.strip() or eid in by_entity:
            continue
        mods: set[str] = set()
        for fact in entry.get("verified_facts") or ():
            if not isinstance(fact, Mapping):
                continue
            mid = fact.get("module_id")
            if isinstance(mid, str) and mid.strip():
                mods.add(mid.strip())
        by_entity[eid] = mods
    return by_entity


def _load_stockwiki_company_aliases(
    config: Mapping[str, Any],
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Load optional CN/EN company aliases from `StockWiki/config/companies.yaml` safely."""
    raw_sw = config.get("stockwiki_root")
    if not isinstance(raw_sw, str) or not raw_sw.strip():
        return {}, {}
    yaml_path = Path(raw_sw.strip()) / "config" / "companies.yaml"
    try:
        resolved = yaml_path.resolve()
        st = os.stat(resolved)
    except OSError:
        return {}, {}
    cache_key = (str(resolved), st.st_mtime_ns, st.st_size)
    with _ALIASES_LOCK:
        cached = _ALIASES_CACHE.get(cache_key)
        if cached is not None:
            return cached

    by_name: dict[str, set[str]] = defaultdict(set)
    by_ticker: dict[str, set[str]] = defaultdict(set)
    try:
        import yaml  # type: ignore[import-untyped]

        loaded = yaml.safe_load(resolved.read_text(encoding="utf-8-sig"))
    except Exception:
        loaded = None

    companies = loaded.get("companies") if isinstance(loaded, Mapping) else None
    if isinstance(companies, list):
        for entry in companies:
            if not isinstance(entry, Mapping):
                continue
            name = str(entry.get("name") or "").strip()
            ticker_raw = str(entry.get("ticker") or "").strip()
            raw_aliases = entry.get("aliases")
            tokens: set[str] = set()
            if name:
                tokens.add(name)
            if ticker_raw:
                tokens.add(ticker_raw)
            if isinstance(raw_aliases, list):
                for a in raw_aliases:
                    if isinstance(a, str) and a.strip():
                        tokens.add(a.strip())
            if not tokens:
                continue
            if name:
                by_name[name.lower()].update(tokens)
            if ticker_raw:
                t_up = ticker_raw.upper()
                by_ticker[t_up].update(tokens)
                base, _, suffix = t_up.partition(".")
                if base:
                    by_ticker[base].update(tokens)
                    if suffix == "HK" and base.isdigit() and len(base) < 5:
                        by_ticker[base.zfill(5)].update(tokens)

    result = (dict(by_name), dict(by_ticker))
    with _ALIASES_LOCK:
        _ALIASES_CACHE[cache_key] = result
    return result


def _load_question_meta(
    iqs_root: Path,
    config: Mapping[str, Any],
) -> dict[str, Any]:
    raw_prepare = config.get("prepare")
    prepare_section: Mapping[str, Any] = raw_prepare if isinstance(raw_prepare, Mapping) else {}
    raw_pkg = prepare_section.get("module_package_id")
    pkg_id = raw_pkg if isinstance(raw_pkg, str) else None
    cache_key = (str(iqs_root.resolve()), pkg_id)
    with _CATALOG_LOCK:
        cached = _CATALOG_CACHE.get(cache_key)
        if cached is not None:
            return cached

    questions: dict[str, dict[str, Any]] = {}
    basic_order: dict[str, int] = {}
    fact_order: dict[str, int] = {}
    basic_target_count = DEFAULT_TARGET_QUESTIONS

    try:
        from .worker_catalog import load_active_question_bank_catalog

        catalog = load_active_question_bank_catalog(iqs_root, module_package_id=pkg_id)
    except Exception:
        catalog = None

    if isinstance(catalog, Mapping):
        basic_ids = list(catalog.get("basic_question_ids") or ())
        if basic_ids:
            basic_target_count = len(basic_ids)
        for idx, qid in enumerate(basic_ids):
            basic_order[qid] = idx
        general_facts = list(catalog.get("general_fact_ids") or ())
        for idx, fid in enumerate(general_facts):
            fact_order[fid] = idx

        modules = catalog.get("modules") or {}
        if isinstance(modules, Mapping):
            for mod_id, mod in modules.items():
                if not isinstance(mod, Mapping):
                    continue
                mod_name = str(mod.get("name") or mod_id)
                mod_meta_raw = mod.get("metadata")
                mod_metadata = dict(mod_meta_raw) if isinstance(mod_meta_raw, Mapping) else {}
                for q in mod.get("questions") or ():
                    if not isinstance(q, Mapping):
                        continue
                    qid = q.get("id")
                    if not isinstance(qid, str) or not qid:
                        continue
                    stage = "basic" if qid in basic_order else "specialized"
                    dim = str(q.get("dimension") or "").strip() or "other"
                    questions[qid] = {
                        "question_id": qid,
                        "question_text": str(q.get("question") or qid),
                        "module_id": str(mod_id),
                        "module_kind": str(mod.get("kind") or ""),
                        "module_name": mod_name,
                        "module_metadata": mod_metadata,
                        "dimension": dim,
                        "dimension_label": _dimension_label(dim),
                        "stage": stage,
                        "scope": str(q.get("scope") or "entity"),
                        "comparison_role": str(q.get("comparison_role") or "context"),
                        "aggregation": str(q.get("aggregation") or "scored"),
                        "critical": bool(q.get("critical", False)),
                        "construct_id": q.get("construct_id"),
                        "replaces": list(q.get("replaces") or ()),
                        "supersedes": q.get("supersedes"),
                        "order": basic_order.get(qid, 10_000),
                    }

        fact_bank = catalog.get("fact_bank") or {}
        if isinstance(fact_bank, Mapping):
            raw_facts = fact_bank.get("facts") or fact_bank.get("questions") or []
            if isinstance(raw_facts, list):
                for idx, fact in enumerate(raw_facts):
                    if not isinstance(fact, Mapping):
                        continue
                    fid = fact.get("id") or fact.get("fact_id")
                    if not isinstance(fid, str) or not fid:
                        continue
                    questions[fid] = {
                        "question_id": fid,
                        "question_text": str(fact.get("question") or fact.get("title") or fid),
                        "module_id": str(fact.get("module_id") or "facts"),
                        "module_name": "事实库",
                        "dimension": "facts",
                        "dimension_label": "事实核查",
                        "stage": "facts",
                        "scope": str(fact.get("scope") or "entity"),
                        "order": 20_000 + fact_order.get(fid, idx),
                    }

    non_sector_ids: set[str] = set()
    if isinstance(catalog, Mapping):
        for mid, mod in (catalog.get("modules") or {}).items():
            if isinstance(mod, Mapping) and str(mod.get("kind") or "") != "industries":
                non_sector_ids.add(str(mid))

    result = {
        "catalog": catalog,
        "questions": questions,
        "basic_ids": set(basic_order),
        "basic_order": basic_order,
        "basic_target_count": basic_target_count,
        "non_sector_ids": frozenset(non_sector_ids),
    }
    with _CATALOG_LOCK:
        _CATALOG_CACHE[cache_key] = result
    return result


def _read_entity_directory(
    scan_db: Path | None,
    *,
    universe_id: str | None = None,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Read entity names, primary listings, source aliases, and active universe member IDs read-only."""
    entities: dict[str, dict[str, Any]] = {}
    universe_member_ids: list[str] = []
    if scan_db is None or not scan_db.is_file():
        return entities, universe_member_ids

    try:
        conn = _open_readonly_sqlite(scan_db)
    except sqlite3.Error:
        return entities, universe_member_ids

    with contextlib.closing(conn):
        try:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "quick_scan_entity" in tables:
                for row in conn.execute(
                    "SELECT entity_id, canonical_name, incorporation_country, identity_state "
                    "FROM quick_scan_entity"
                ).fetchall():
                    eid = row["entity_id"]
                    entities[eid] = {
                        "entity_id": eid,
                        "canonical_name": row["canonical_name"] or eid,
                        "incorporation_country": row["incorporation_country"],
                        "identity_state": row["identity_state"],
                        "ticker": None,
                        "market": None,
                        "exchange": None,
                        "security_id": None,
                        "listings": [],
                        "source_aliases": [],
                    }

            if "quick_scan_security" in tables:
                sec_rows = conn.execute(
                    "SELECT security_id, entity_id, market, exchange, ticker, currency, listing_status "
                    "FROM quick_scan_security"
                ).fetchall()
                grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
                for row in sec_rows:
                    grouped[row["entity_id"]].append(dict(row))
                for eid, rows in grouped.items():
                    rows.sort(
                        key=lambda r: (
                            0 if r.get("listing_status") == "active" else 1,
                            _MARKET_PRIORITY.get(str(r.get("market") or "").upper(), 9),
                            str(r.get("ticker") or ""),
                        )
                    )
                    primary = rows[0]
                    target = entities.setdefault(
                        eid,
                        {
                            "entity_id": eid,
                            "canonical_name": eid,
                            "incorporation_country": None,
                            "identity_state": None,
                            "ticker": None,
                            "market": None,
                            "exchange": None,
                            "security_id": None,
                            "listings": [],
                            "source_aliases": [],
                        },
                    )
                    target["ticker"] = primary.get("ticker")
                    target["market"] = primary.get("market")
                    target["exchange"] = primary.get("exchange")
                    target["security_id"] = primary.get("security_id")
                    target["listings"] = [
                        {
                            "security_id": r.get("security_id"),
                            "ticker": r.get("ticker"),
                            "market": r.get("market"),
                            "exchange": r.get("exchange"),
                            "currency": r.get("currency"),
                            "listing_status": r.get("listing_status"),
                        }
                        for r in rows
                    ]

            if "quick_scan_source_binding" in tables:
                bind_rows = conn.execute(
                    "SELECT DISTINCT entity_id, source_canonical_name, ticker "
                    "FROM quick_scan_source_binding"
                ).fetchall()
                alias_sets: dict[str, set[str]] = defaultdict(set)
                for row in bind_rows:
                    eid = row["entity_id"]
                    if not isinstance(eid, str) or eid not in entities:
                        continue
                    scn = row["source_canonical_name"]
                    if isinstance(scn, str) and scn.strip():
                        alias_sets[eid].add(scn.strip())
                    btick = row["ticker"]
                    if isinstance(btick, str) and btick.strip():
                        alias_sets[eid].add(btick.strip())
                for eid, aliases in alias_sets.items():
                    entities[eid]["source_aliases"] = sorted(aliases)

            if universe_id and "quick_scan_member" in tables:
                mem_rows = conn.execute(
                    "SELECT entity_id FROM quick_scan_member "
                    "WHERE universe_id = ? AND membership_status = 'active' "
                    "ORDER BY priority ASC, entity_id ASC",
                    (universe_id,),
                ).fetchall()
                universe_member_ids = [row["entity_id"] for row in mem_rows]
        except sqlite3.Error:
            return entities, universe_member_ids

    return entities, universe_member_ids


def _read_today_model_calls(
    work_db: Path | None,
    *,
    now_epoch: float | None = None,
    zero_cost_models: frozenset[tuple[str, str]] = frozenset(),
) -> tuple[list[dict[str, Any]], int, int, int]:
    """Aggregate today's UTC LLM & search calls from work.sqlite strictly read-only.

    Returns `(models_list, total_settled_micros, total_reserved_payg_micros, total_in_flight)`.
    Both `models_list` and `total_settled_micros` use the EXACT SAME UTC day filter
    (`COALESCE(send_intent_at, created_at) >= utc_midnight`) and strictly settled
    `actual_cost_micros`, guaranteeing `today_spent_usd == sum(m['spent_usd'])` and
    preventing $0-subscription `$0.05` reservation spikes/backward drops.
    """
    if work_db is None or not work_db.is_file():
        return [], 0, 0, 0
    now_dt = (
        datetime.fromtimestamp(float(now_epoch), tz=timezone.utc)
        if now_epoch is not None
        else datetime.now(timezone.utc)
    )
    today_start = now_dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    try:
        conn = _open_readonly_sqlite(work_db)
    except sqlite3.Error:
        return [], 0, 0, 0

    rows: list[sqlite3.Row] = []
    with contextlib.closing(conn):
        try:
            has_table = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='quick_scan_budget_attempt'"
            ).fetchone()
            if has_table is None:
                return [], 0, 0, 0
            cols = {
                row[1]
                for row in conn.execute("PRAGMA table_info(quick_scan_budget_attempt)").fetchall()
            }
            if not {"route_id", "provider", "model_requested"} <= cols:
                return [], 0, 0, 0
            has_currency = "currency" in cols
            has_in_flight = "in_flight" in cols
            has_http = "http_status_code" in cols
            has_completed = "completed_at" in cols
            has_reserved = "reserved_cost_micros" in cols
            res_placeholders = ",".join("?" for _ in _RESERVED_BUDGET_STATUSES)

            in_flight_expr = (
                "CASE WHEN status = 'in_flight' OR in_flight = 1 THEN 1 ELSE 0 END"
                if has_in_flight
                else "CASE WHEN status = 'in_flight' THEN 1 ELSE 0 END"
            )
            succeeded_expr = (
                "CASE WHEN status = 'settled' AND http_status_code = 200 THEN 1 ELSE 0 END"
                if has_http
                else "CASE WHEN status = 'settled' THEN 1 ELSE 0 END"
            )
            rate_limited_expr = (
                "CASE WHEN http_status_code = 429 THEN 1 ELSE 0 END"
                if has_http
                else "0"
            )
            other_failed_expr = (
                "CASE WHEN status = 'settled' AND (http_status_code IS NULL OR http_status_code NOT IN (200, 429)) "
                "THEN 1 ELSE 0 END"
                if has_http
                else "0"
            )
            reserved_expr = (
                f"CASE WHEN status IN ({res_placeholders}) THEN COALESCE(reserved_cost_micros, 0) ELSE 0 END"
                if has_reserved
                else "0"
            )
            avg_dur_expr = (
                "CASE WHEN status = 'settled' AND http_status_code = 200 "
                "AND completed_at IS NOT NULL AND send_intent_at IS NOT NULL "
                "AND completed_at >= send_intent_at "
                "THEN completed_at - send_intent_at END"
                if (has_completed and has_http)
                else "NULL"
            )

            sql = f"""
            SELECT
                route_id,
                provider,
                model_requested,
                SUM({succeeded_expr}) AS succeeded,
                SUM({rate_limited_expr}) AS rate_limited,
                SUM({in_flight_expr}) AS in_flight,
                SUM({other_failed_expr}) AS other_failed,
                COUNT(*) AS total_attempts,
                SUM(CASE WHEN status = 'settled' THEN COALESCE(actual_cost_micros, 0) ELSE 0 END) AS spent_micros,
                SUM({reserved_expr}) AS reserved_micros,
                AVG({avg_dur_expr}) AS avg_duration_seconds,
                MAX(COALESCE(send_intent_at, created_at)) AS last_called_epoch
            FROM quick_scan_budget_attempt
            WHERE COALESCE(send_intent_at, created_at) >= ?
            """
            params: list[Any] = []
            if has_reserved:
                params.extend(_RESERVED_BUDGET_STATUSES)
            params.append(today_start)
            if has_currency:
                sql += " AND currency = ?"
                params.append("USD")
            sql += """
            GROUP BY route_id, provider, model_requested
            ORDER BY total_attempts DESC, route_id ASC
            """
            rows = conn.execute(sql, params).fetchall()
        except sqlite3.Error:
            return [], 0, 0, 0

    result: list[dict[str, Any]] = []
    total_settled_micros = 0
    total_reserved_payg_micros = 0
    total_in_flight = 0
    for row in rows:
        last_epoch = row["last_called_epoch"]
        last_iso = (
            datetime.fromtimestamp(float(last_epoch), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            if isinstance(last_epoch, (int, float))
            else None
        )
        avg_dur = row["avg_duration_seconds"]
        prov = str(row["provider"] or "")
        mod = str(row["model_requested"] or "")
        spent_micros = max(0, int(row["spent_micros"] or 0))
        reserved_micros = max(0, int(row["reserved_micros"] or 0))
        in_flight_cnt = max(0, int(row["in_flight"] or 0))

        total_settled_micros += spent_micros
        total_in_flight += in_flight_cnt
        if (prov.lower(), mod.lower()) not in zero_cost_models:
            total_reserved_payg_micros += reserved_micros

        result.append({
            "route_id": str(row["route_id"] or ""),
            "provider": prov,
            "model": mod,
            "succeeded": int(row["succeeded"] or 0),
            "rate_limited": int(row["rate_limited"] or 0),
            "in_flight": in_flight_cnt,
            "other_failed": int(row["other_failed"] or 0),
            "total_attempts": int(row["total_attempts"] or 0),
            "spent_usd": round(spent_micros / 1_000_000, 6),
            "avg_duration_seconds": round(float(avg_dur), 1) if isinstance(avg_dur, (int, float)) else None,
            "last_called_at": last_iso,
        })
    return result, total_settled_micros, total_reserved_payg_micros, total_in_flight


def _normalize_tick_display_status(
    raw_status: Any,
    companies: Sequence[Mapping[str, Any]],
) -> Any:
    if raw_status != "completed" or not companies:
        return raw_status
    succeeded = sum(
        1 for c in companies if str(c.get("status") or "") in _SUCCESS_TICK_COMPANY_STATUSES
    )
    failed = sum(
        1 for c in companies if str(c.get("status") or "") in _HARD_FAILURE_STATUSES
    )
    delivery_pending = sum(
        1 for c in companies if str(c.get("status") or "") in _DELIVERY_PENDING_STATUSES
    )
    timed_out = sum(
        1 for c in companies if str(c.get("status") or "") == "timed_out"
    )
    if succeeded == 0 and (failed + timed_out) > 0:
        return "failed"
    if delivery_pending > 0 or (succeeded > 0 and (failed + timed_out) > 0):
        return "partial"
    return raw_status


def _read_recent_ticks(
    state_root: Path,
    entities: Mapping[str, Mapping[str, Any]],
    *,
    limit: int = 15,
    runs_records: Sequence[Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    records = list(runs_records) if runs_records is not None else _read_runs_jsonl_once(state_root)
    if not records:
        return []

    ticks: list[dict[str, Any]] = []
    for item in reversed(records[-max(1, limit) :]):
        if not isinstance(item, Mapping):
            continue
        companies_clean: list[dict[str, Any]] = []
        for comp in item.get("companies") or ():
            if not isinstance(comp, Mapping):
                continue
            eid = str(comp.get("entity_id") or "")
            ent = entities.get(eid) or {}
            companies_clean.append({
                "entity_id": eid,
                "canonical_name": ent.get("canonical_name") or eid,
                "ticker": ent.get("ticker"),
                "stage": comp.get("stage"),
                "status": comp.get("status"),
                "delivered": bool(comp.get("delivered")),
                "elapsed_seconds": comp.get("elapsed_seconds"),
                "error_code": comp.get("error_code"),
                "finished_at": comp.get("finished_at"),
            })
        display_status = _normalize_tick_display_status(item.get("status"), companies_clean)
        ticks.append({
            "tick_id": item.get("tick_id"),
            "started_at": item.get("started_at"),
            "finished_at": item.get("finished_at"),
            "status": display_status,
            "display_status": display_status,
            "stop_reason": item.get("stop_reason"),
            "active_stage": item.get("active_stage"),
            "scanned_complete": item.get("scanned_complete"),
            "incomplete_count": item.get("incomplete_count"),
            "unscanned_count": item.get("unscanned_count"),
            "today_spent_usd": item.get("today_spent_usd"),
            "today_reserved_usd": item.get("today_reserved_usd"),
            "daily_cap_usd": item.get("daily_cap_usd"),
            "companies": companies_clean,
        })
    return ticks


def _read_observation_totals(obs_db: Path | None) -> tuple[int, int, int, str | None]:
    """Return `(observed_companies, total_observations, unique_observations, latest_observed_at)`."""
    try:
        _, totals = read_observations_summary_and_latest_cached(obs_db)
        return totals
    except sqlite3.Error:
        return 0, 0, 0, None


def _active_task_rank(task: Mapping[str, Any]) -> tuple[int, int]:
    lstate = str(task.get("launcher_state") or "")
    pstate = str(task.get("process_state") or "")
    l_rank = 0 if lstate == "running" else (1 if lstate != "draining" else 2)
    p_rank = 0 if pstate == "running" else 1
    return (l_rank, p_rank)


def _read_active_runs_fast(
    state_root: Path,
    entities: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Read actively running local run-*.json records deduplicated by entity_id (preferring running over draining)."""
    if not state_root.is_dir():
        return []
    candidates_with_mtime: list[tuple[float, Path]] = []
    for path in state_root.glob("run-*.json"):
        try:
            candidates_with_mtime.append((path.stat().st_mtime, path))
        except OSError:
            continue
    candidates_with_mtime.sort(key=lambda pair: pair[0], reverse=True)

    by_entity: dict[str, dict[str, Any]] = {}
    for _, path in candidates_with_mtime[:30]:
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict):
            continue
        pstate = rec.get("process_state")
        if pstate not in {"running", "starting"}:
            continue
        # Verify PID is actually alive if recorded so stale/crashed records don't linger
        pid = rec.get("pid")
        if isinstance(pid, int) and pid > 0 and os.name == "nt":
            try:
                import ctypes
                windll = getattr(ctypes, "windll", None)
                if windll is not None:
                    handle = windll.kernel32.OpenProcess(0x1000, False, pid)
                    if not handle:
                        continue
                    exit_code = ctypes.c_ulong()
                    windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
                    windll.kernel32.CloseHandle(handle)
                    if exit_code.value != 259:  # STILL_ACTIVE == 259
                        continue
            except Exception:
                pass
        eid = str(rec.get("entity_id") or "")
        ent = entities.get(eid) or {}
        entry = {
            "run_id": rec.get("run_id"),
            "bundle_id": rec.get("bundle_id"),
            "entity_id": eid,
            "canonical_name": ent.get("canonical_name") or eid,
            "ticker": ent.get("ticker"),
            "market": ent.get("market"),
            "process_state": pstate,
            "launcher_state": rec.get("launcher_state"),
        }
        dedup_key = eid if eid else str(rec.get("run_id") or path.stem)
        existing = by_entity.get(dedup_key)
        if existing is None or _active_task_rank(entry) < _active_task_rank(existing):
            by_entity[dedup_key] = entry
    return list(by_entity.values())


def _profile_specs_cache_key(
    iqs_root: Path,
    pkg_id: str | None,
    routing_profiles: Mapping[str, Any],
    config_path: Path | None = None,
) -> tuple[Any, ...]:
    cfg_stat: tuple[str, int, int] | None = None
    if config_path is not None:
        try:
            resolved_cfg = config_path.resolve()
            st = os.stat(resolved_cfg)
            cfg_stat = (str(resolved_cfg), st.st_mtime_ns, st.st_size)
        except OSError:
            cfg_stat = None
    try:
        raw_profiles = json.dumps(
            routing_profiles,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        profiles_digest = hashlib.sha256(raw_profiles).hexdigest()[:16]
    except (TypeError, ValueError):
        profiles_digest = f"len:{len(routing_profiles)}"
    return (str(iqs_root.resolve()), pkg_id, cfg_stat, profiles_digest)


def _get_or_warm_profile_specs(
    iqs_root: Path,
    config: Mapping[str, Any],
    question_catalog: Mapping[str, Any] | None,
    universe_members: list[str],
    *,
    blocking: bool = False,
    config_path: Path | None = None,
) -> dict[str, dict[str, Any]] | None:
    """Return cached routing-profile specs immediately; warm once in background (or inline when `blocking=True`)."""
    if not isinstance(question_catalog, Mapping):
        return None
    raw_prepare = config.get("prepare")
    prepare_section: Mapping[str, Any] = raw_prepare if isinstance(raw_prepare, Mapping) else {}
    raw_rp = prepare_section.get("routing_profiles")
    routing_profiles = raw_rp if isinstance(raw_rp, Mapping) else None
    if not routing_profiles:
        return {}
    raw_pkg = prepare_section.get("module_package_id")
    pkg_id = raw_pkg if isinstance(raw_pkg, str) else None
    cache_key = _profile_specs_cache_key(iqs_root, pkg_id, routing_profiles, config_path=config_path)
    root_pkg_prefix = (cache_key[0], cache_key[1])
    with _PROFILE_SPECS_LOCK:
        cached = _PROFILE_SPECS_CACHE.get(cache_key)
        if cached is not None:
            return cached
        if cache_key in _PROFILE_SPECS_WARMING:
            return None
        _PROFILE_SPECS_WARMING.add(cache_key)

    members_snapshot = list(universe_members)
    profiles_snapshot = dict(routing_profiles)

    def _warm() -> dict[str, dict[str, Any]] | None:
        try:
            from .worker_catalog import (
                _index_entity_routing_profiles,
                _resolve_entity_profile_spec,
            )

            profile_index = _index_entity_routing_profiles(profiles_snapshot)
            specs: dict[str, dict[str, Any]] = {}
            for eid in members_snapshot:
                pair = profile_index.get(eid)
                if pair is None:
                    continue
                spec = _resolve_entity_profile_spec(eid, pair[0], pair[1], question_catalog)
                if spec is not None:
                    specs[eid] = spec
            with _PROFILE_SPECS_LOCK:
                stale_keys = [
                    existing
                    for existing in _PROFILE_SPECS_CACHE
                    if existing[:2] == root_pkg_prefix and existing != cache_key
                ]
                for stale in stale_keys:
                    _PROFILE_SPECS_CACHE.pop(stale, None)
                _PROFILE_SPECS_CACHE[cache_key] = specs
            return specs
        except Exception:
            return None
        finally:
            with _PROFILE_SPECS_LOCK:
                _PROFILE_SPECS_WARMING.discard(cache_key)

    if blocking:
        return _warm()
    threading.Thread(target=_warm, daemon=True, name="iqs-profile-specs-warm").start()
    return None


def warm_insights_caches(
    iqs_root: Path,
    config: Mapping[str, Any],
    *,
    config_path: Path | None = None,
) -> None:
    """Pre-warm question bank metadata, routing-profile specs, and aliases in a background thread."""
    try:
        qmeta = _load_question_meta(iqs_root, config)
        scan_db = _resolve_scan_db_path(config)
        universe_id = str(config.get("universe_id") or "default")
        _, universe_members = _read_entity_directory(scan_db, universe_id=universe_id)
        _get_or_warm_profile_specs(
            iqs_root,
            config,
            qmeta.get("catalog"),
            universe_members,
            blocking=True,
            config_path=config_path,
        )
        _load_stockwiki_company_aliases(config)
        _load_zero_cost_models(iqs_root, config)
    except Exception:
        pass


def _compute_stage_summaries_fast(
    *,
    universe_members: list[str],
    observations_by_entity: Mapping[str, Mapping[str, Any]] | None,
    question_catalog: Mapping[str, Any] | None,
    profile_specs: Mapping[str, Mapping[str, Any]] | None,
    cooled_by_stage: Mapping[str, set[str]],
    cached_by_stage: Mapping[str, set[str]],
    ttl_hours: int,
    observed_dt: datetime,
) -> dict[str, Any]:
    """Compute basic/specialized/facts stage progress in milliseconds without re-compiling routing."""
    from datetime import timedelta

    from .worker_catalog import (
        _evaluate_question_freshness,
        expand_specialized_spec_with_triggered_lenses,
    )

    cutoff_utc = observed_dt - timedelta(hours=ttl_hours)
    sorted_eids = sorted(set(universe_members))
    obs_map = observations_by_entity or {}
    basic_qids: list[str] = list((question_catalog or {}).get("basic_question_ids") or ())
    basic_hashes: Mapping[str, tuple[str, str]] = (question_catalog or {}).get("basic_hashes") or {}
    has_fact_bank = bool((question_catalog or {}).get("has_fact_bank"))
    general_fact_ids: list[str] = list((question_catalog or {}).get("general_fact_ids") or ())
    general_fact_hashes: Mapping[str, tuple[str, str]] = (question_catalog or {}).get("general_fact_hashes") or {}

    def _summarize(stage_name: str) -> dict[str, int]:
        cooled = cooled_by_stage.get(stage_name) or set()
        cached = cached_by_stage.get(stage_name) or set()
        applicable = 0
        complete = 0
        unscanned = 0
        incomplete = 0
        stale = 0
        cooled_pending = 0
        eligible = 0

        for eid in sorted_eids:
            entity_obs = obs_map.get(eid)
            if stage_name == "basic":
                qids, hashes = basic_qids, basic_hashes
            elif stage_name == "specialized":
                if profile_specs is None:
                    # Warming: report total universe as pending until specs finish
                    applicable += 1
                    unscanned += 1
                    eligible += 1
                    continue
                spec = profile_specs.get(eid)
                if not spec or not spec.get("specialized_question_ids"):
                    continue
                qids, hashes, _ = expand_specialized_spec_with_triggered_lenses(
                    spec, entity_obs, question_catalog
                )
            else:  # facts
                if not has_fact_bank:
                    continue
                spec = (profile_specs or {}).get(eid)
                if spec and spec.get("fact_ids"):
                    qids = list(spec["fact_ids"])
                    hashes = spec.get("fact_hashes") or {}
                else:
                    qids, hashes = general_fact_ids, general_fact_hashes

            if not qids:
                continue
            applicable += 1
            ev = _evaluate_question_freshness(
                qids, entity_obs, expected_hashes=hashes, cutoff_utc=cutoff_utc
            )
            bucket = ev["bucket"]
            if bucket == "complete":
                complete += 1
                continue
            if bucket == "unscanned":
                unscanned += 1
            elif bucket == "incomplete":
                incomplete += 1
            else:
                stale += 1
            if eid in cooled:
                cooled_pending += 1
            elif eid not in cached:
                eligible += 1

        return {
            "applicable_entities": applicable,
            "complete_count": complete,
            "unscanned_count": unscanned,
            "incomplete_count": incomplete,
            "stale_or_upgraded_count": stale,
            "cooled_down_count": cooled_pending,
            "eligible_count": eligible,
        }

    stages = {name: _summarize(name) for name in ("basic", "specialized", "facts")}
    active_stage = "complete"
    for candidate in ("basic", "specialized", "facts"):
        if stages[candidate]["eligible_count"] > 0:
            active_stage = candidate
            break
    primary = stages[active_stage] if active_stage in stages else stages["basic"]
    return {
        "active_stage": active_stage,
        "requested_stage": "auto",
        "ttl_hours": ttl_hours,
        "universe_total": len(sorted_eids),
        "scanned_complete": primary["complete_count"],
        "incomplete_count": primary["incomplete_count"],
        "unscanned_count": primary["unscanned_count"],
        "stale_or_upgraded_count": primary["stale_or_upgraded_count"],
        "cooled_down_count": primary["cooled_down_count"],
        "stages": stages,
    }


def read_background_monitor(
    config_path: Path,
    config: Mapping[str, Any],
    *,
    iqs_root: Path,
    daily_usd_cap: float = 2.00,
) -> dict[str, Any]:
    """Return enriched, pathless, secret-free background progress monitor payload (sub-second, zero subprocesses)."""
    from .worker_catalog import (
        STAGE_ORDER,
        cooled_down_entities,
        read_owner_refresh_ttl_hours,
        recently_cached_entities,
        resolve_observations_db_path,
        resolve_work_db_path,
    )

    observed_dt = datetime.now(timezone.utc)
    universe_id = str(config.get("universe_id") or "default")
    scan_db = _resolve_scan_db_path(config)
    obs_db = resolve_observations_db_path(config)
    work_db = resolve_work_db_path(config)
    state_root = Path(config["state_root"])

    entities, universe_members = _read_entity_directory(scan_db, universe_id=universe_id)
    qmeta = _load_question_meta(iqs_root, config)
    question_catalog = qmeta.get("catalog")
    active_release_id = (
        question_catalog.get("module_release_id")
        if isinstance(question_catalog, Mapping)
        else None
    )
    eff_ttl_hours = read_owner_refresh_ttl_hours(config)
    try:
        (
            observations_by_entity,
            (
                observed_companies,
                total_observations,
                unique_observations,
                latest_observed_at,
            ),
        ) = read_observations_summary_and_latest_cached(obs_db)
    except sqlite3.Error:
        observations_by_entity = {}
        observed_companies, total_observations, unique_observations, latest_observed_at = (
            0,
            0,
            0,
            None,
        )

    # Read status JSON & runs JSONL ONCE per request.
    status_doc = _read_json_file(state_root / "iqs-background-status.json")
    runs_records = _read_runs_jsonl_once(state_root)
    tick_history = [*runs_records, status_doc] if status_doc is not None else runs_records

    eff_cooldown_days = 3
    if isinstance(status_doc, Mapping):
        raw_cd = status_doc.get("cooldown_days")
        if isinstance(raw_cd, int) and not isinstance(raw_cd, bool) and raw_cd >= 0:
            eff_cooldown_days = raw_cd
        elif status_doc.get("cooled_down_count") == 0:
            eff_cooldown_days = 0

    cooled_by_stage = {
        st: cooled_down_entities(
            state_root,
            now_utc=observed_dt,
            cooldown_days=eff_cooldown_days,
            stage=st,
            tick_history=tick_history,
        )
        for st in STAGE_ORDER
    }
    cached_by_stage = {
        st: recently_cached_entities(
            state_root,
            now_utc=observed_dt,
            cooldown_days=eff_cooldown_days,
            stage=st,
            active_release_id=active_release_id,
            tick_history=tick_history,
        )
        for st in STAGE_ORDER
    }
    profile_specs = _get_or_warm_profile_specs(
        iqs_root,
        config,
        question_catalog,
        universe_members,
        config_path=config_path,
    )
    selection = _compute_stage_summaries_fast(
        universe_members=universe_members,
        observations_by_entity=observations_by_entity,
        question_catalog=question_catalog,
        profile_specs=profile_specs,
        cooled_by_stage=cooled_by_stage,
        cached_by_stage=cached_by_stage,
        ttl_hours=eff_ttl_hours,
        observed_dt=observed_dt,
    )

    zero_cost_models = _load_zero_cost_models(iqs_root, config)
    (
        today_model_calls,
        settled_micros,
        reserved_payg_micros,
        today_in_flight_count,
    ) = _read_today_model_calls(
        work_db,
        now_epoch=observed_dt.timestamp(),
        zero_cost_models=zero_cost_models,
    )
    recent_ticks = _read_recent_ticks(state_root, entities, limit=15, runs_records=runs_records)
    active_tasks_enriched = _read_active_runs_fast(state_root, entities)

    return {
        "schema_version": "iqs-background-monitor/1",
        "observed_at": observed_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "universe_id": universe_id,
        "active_stage": selection.get("active_stage"),
        "requested_stage": selection.get("requested_stage"),
        "ttl_hours": selection.get("ttl_hours"),
        "cooldown_days": eff_cooldown_days,
        "universe_total": int(selection.get("universe_total") or 0),
        "scanned_complete": int(selection.get("scanned_complete") or 0),
        "incomplete_count": int(selection.get("incomplete_count") or 0),
        "unscanned_count": int(selection.get("unscanned_count") or 0),
        "stale_or_upgraded_count": int(selection.get("stale_or_upgraded_count") or 0),
        "cooled_down_count": int(selection.get("cooled_down_count") or 0),
        "observed_companies_count": observed_companies,
        "total_observations_count": total_observations,
        "unique_observations_count": unique_observations,
        "latest_observed_at": latest_observed_at,
        "stages": selection.get("stages") or {},
        "today_spent_usd": round(settled_micros / 1_000_000, 6),
        "today_reserved_usd": round(reserved_payg_micros / 1_000_000, 6),
        "today_in_flight_count": int(today_in_flight_count),
        "daily_cap_usd": float(daily_usd_cap),
        "active_tasks": active_tasks_enriched,
        "today_model_calls": today_model_calls,
        "recent_ticks": recent_ticks,
    }


def _safe_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return num


def _parse_answer_payload(payload_json: str | None) -> dict[str, Any]:
    if not payload_json:
        return {}
    try:
        parsed = json.loads(payload_json)
    except ValueError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    answer = parsed.get("answer")
    return answer if isinstance(answer, dict) else {}


def _normalize_metrics(raw_metrics: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_metrics, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw_metrics:
        if not isinstance(item, Mapping):
            continue
        mid = str(item.get("metric_id") or "").strip()
        raw_val = item.get("value")
        norm_val: Any = None
        if isinstance(raw_val, bool):
            norm_val = None
        elif isinstance(raw_val, int):
            norm_val = raw_val
        elif isinstance(raw_val, float):
            norm_val = raw_val if math.isfinite(raw_val) else None
        elif isinstance(raw_val, str):
            norm_val = raw_val.strip() or None
        if not mid and norm_val is None:
            continue
        raw_unit = item.get("unit")
        norm_unit = raw_unit.strip() if isinstance(raw_unit, str) and raw_unit.strip() else None
        out.append({
            "metric_id": mid,
            "value": norm_val,
            "unit": norm_unit,
            "unit_detail": str(item.get("unit_detail") or item.get("unit") or "").strip() or None,
            "currency": str(item.get("currency") or "").strip() or None,
            "period_start": str(item.get("period_start") or "").strip() or None,
            "period_end": str(item.get("period_end") or "").strip() or None,
            "basis": str(item.get("basis") or "").strip() or None,
            "definition": str(item.get("definition") or "").strip() or None,
        })
    return out


def _collect_search_aliases(
    ent: Mapping[str, Any],
    *,
    sector: str | None,
    sector_label: str | None,
    sw_by_name: Mapping[str, set[str]],
    sw_by_ticker: Mapping[str, set[str]],
) -> list[str]:
    parts: list[str] = []
    eid = str(ent.get("entity_id") or "")
    cname = str(ent.get("canonical_name") or "")
    ticker = str(ent.get("ticker") or "")
    exchange = str(ent.get("exchange") or "")
    for item in (eid, cname, ticker, exchange, sector, sector_label):
        if item:
            parts.append(str(item))
    for listing in ent.get("listings") or ():
        if not isinstance(listing, Mapping):
            continue
        lt = listing.get("ticker")
        le = listing.get("exchange")
        if isinstance(lt, str) and lt:
            parts.append(lt)
            lt_up = lt.upper()
            parts.extend(sw_by_ticker.get(lt_up, ()))
            parts.extend(sw_by_ticker.get(lt_up.partition(".")[0], ()))
        if isinstance(le, str) and le:
            parts.append(le)
    for src_alias in ent.get("source_aliases") or ():
        if isinstance(src_alias, str) and src_alias:
            parts.append(src_alias)
    cname_lower = cname.strip().lower()
    if cname_lower:
        parts.extend(_BUILTIN_NAME_ALIASES.get(cname_lower, ()))
        parts.extend(sw_by_name.get(cname_lower, ()))
    if ticker:
        t_up = ticker.strip().upper()
        parts.extend(sw_by_ticker.get(t_up, ()))
        parts.extend(sw_by_ticker.get(t_up.partition(".")[0], ()))
    return parts


def _confidence_weight(confidence: Any) -> float:
    if isinstance(confidence, str):
        return _CONFIDENCE_WEIGHTS.get(confidence.strip().lower(), 1.0)
    return 1.0


def _weighted_average(pairs: Sequence[tuple[float, float]]) -> float | None:
    total_w = sum(w for _, w in pairs if w > 0)
    if total_w <= 0:
        return None
    return sum(v * w for v, w in pairs if w > 0) / total_w


def _compute_dual_leaderboard_scores(
    obs_map: Mapping[str, Mapping[str, Any]],
    question_info: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Compute core quality_score (with veto cap), attractiveness_score, and trend counts."""
    # Deduplicate core constructs so a type replacement (e.g. BANK_01 -> IQS_16)
    # supersedes the base common question rather than double-counting.
    active_core: dict[str, tuple[str, Mapping[str, Any], Mapping[str, Any], bool]] = {}
    exp_valuation_pairs: list[tuple[float, float]] = []
    exp_growth_pairs: list[tuple[float, float]] = []
    improving_count = 0
    deteriorating_count = 0

    for qid, rec in obs_map.items():
        meta = question_info.get(qid)
        if not meta:
            continue
        is_diagnostic = (
            meta.get("aggregation") == "diagnostic"
            or meta.get("comparison_role") == "diagnostic"
            or meta.get("stage") == "facts"
        )
        if is_diagnostic:
            continue

        trend = rec.get("trend")
        if trend == "improving":
            improving_count += 1
        elif trend == "deteriorating":
            deteriorating_count += 1

        sc = rec.get("reported_score")
        if sc is None:
            continue

        role = meta.get("comparison_role")
        construct_id = meta.get("construct_id")
        is_replacement = bool(meta.get("replaces"))
        if role == "core" and isinstance(construct_id, str) and construct_id:
            prev = active_core.get(construct_id)
            if prev is None or (is_replacement and not prev[3]):
                active_core[construct_id] = (qid, rec, meta, is_replacement)
        elif meta.get("module_id") == "market_expectations":
            w = _confidence_weight(rec.get("confidence"))
            if meta.get("dimension") == "growth":
                exp_growth_pairs.append((sc, w))
            else:
                exp_valuation_pairs.append((sc, w))

    quality_by_dim: dict[str, list[tuple[float, float]]] = defaultdict(list)
    valuation_pairs: list[tuple[float, float]] = list(exp_valuation_pairs)
    growth_pairs: list[tuple[float, float]] = list(exp_growth_pairs)
    veto_flags: list[dict[str, Any]] = []

    for construct_id, (qid, rec, meta, _is_rep) in active_core.items():
        sc = rec["reported_score"]
        w = _confidence_weight(rec.get("confidence"))
        dim = str(meta.get("dimension") or "")
        if dim in _QUALITY_WEIGHTS:
            quality_by_dim[dim].append((sc, w))
        elif dim == "valuation":
            valuation_pairs.append((sc, w))
        elif dim == "growth":
            growth_pairs.append((sc, w))
        if meta.get("critical") and sc <= _CRITICAL_VETO_THRESHOLD:
            veto_flags.append({
                "question_id": qid,
                "construct_id": construct_id,
                "label": _CRITICAL_CONSTRUCT_LABELS.get(construct_id, str(meta.get("dimension_label") or qid)),
                "score": round(sc, 2),
            })

    veto_flags.sort(key=lambda item: (item["score"], item["question_id"]))

    quality_dim_pairs: list[tuple[float, float]] = []
    for dim, pairs in quality_by_dim.items():
        dim_avg = _weighted_average(pairs)
        if dim_avg is not None:
            quality_dim_pairs.append((dim_avg, _QUALITY_WEIGHTS[dim]))
    quality_raw = _weighted_average(quality_dim_pairs)
    quality_uncapped = round(quality_raw, 2) if quality_raw is not None else None
    core_quality_score = quality_uncapped
    veto_capped = bool(veto_flags) and quality_uncapped is not None and quality_uncapped > _CRITICAL_VETO_CAP
    if quality_uncapped is None:
        quality_after_core: float | None = None
    elif veto_flags:
        quality_after_core = round(min(quality_uncapped, _CRITICAL_VETO_CAP), 2)
    else:
        quality_after_core = quality_uncapped

    # Evaluate dynamic lens scoring gates (v4.0 SSOT metadata.scoring_gate + v3.x fallbacks).
    # Keeps pure `core_quality_score` untouched while preventing red-flag / paradigm-disruption /
    # ice-cube yield traps from ranking atop `quality_score`.
    lens_scored: dict[str, list[tuple[str, str | None, float]]] = defaultdict(list)
    lens_gate_cfg: dict[str, Mapping[str, Any]] = {}
    lens_labels_seen: dict[str, str] = {}
    for qid, rec in obs_map.items():
        if rec.get("answer_status") != "scored":
            continue
        sc = rec.get("reported_score")
        if sc is None:
            continue
        meta = question_info.get(qid)
        if not meta:
            continue
        mod_id = str(meta.get("module_id") or "")
        if not mod_id:
            continue
        mod_meta = meta.get("module_metadata")
        gate_raw = mod_meta.get("scoring_gate") if isinstance(mod_meta, Mapping) else None
        gate_spec: Mapping[str, Any] | None = (
            gate_raw
            if isinstance(gate_raw, Mapping)
            else _DEFAULT_LENS_SCORING_GATES.get(mod_id)
        )
        if gate_spec is None:
            continue
        lens_scored[mod_id].append((qid, meta.get("supersedes"), float(sc)))
        if mod_id not in lens_gate_cfg:
            lens_gate_cfg[mod_id] = gate_spec
            meta_lbl = mod_meta.get("alert_label") if isinstance(mod_meta, Mapping) else None
            fallback_lbl = LENS_ALERT_LABELS.get(mod_id, (str(meta.get("module_name") or mod_id), "subtype"))[0]
            lens_labels_seen[mod_id] = str(meta_lbl) if isinstance(meta_lbl, str) and meta_lbl else fallback_lbl

    lens_veto_flags: list[dict[str, Any]] = []
    for mod_id, scored_items in lens_scored.items():
        gate_spec = lens_gate_cfg[mod_id]
        raw_cap = gate_spec.get("max_quality_cap")
        if not isinstance(raw_cap, (int, float)) or isinstance(raw_cap, bool):
            continue
        cap_val = round(float(raw_cap), 2)
        q_thresh = float(gate_spec.get("question_threshold", 3.0))
        avg_thresh_raw = gate_spec.get("avg_threshold")
        avg_thresh = (
            float(avg_thresh_raw)
            if isinstance(avg_thresh_raw, (int, float)) and not isinstance(avg_thresh_raw, bool)
            else None
        )
        raw_gate_qids = gate_spec.get("gate_question_ids")
        gate_qids = (
            {str(x) for x in raw_gate_qids if isinstance(x, str) and x}
            if isinstance(raw_gate_qids, Sequence) and not isinstance(raw_gate_qids, str)
            else set()
        )
        reason_lbl = str(
            gate_spec.get("reason")
            or gate_spec.get("reason_label")
            or lens_labels_seen.get(mod_id, mod_id)
        )

        if gate_qids:
            matching = [
                (qid, sc)
                for qid, sup, sc in scored_items
                if (qid in gate_qids or (isinstance(sup, str) and sup in gate_qids)) and sc <= q_thresh
            ]
            if matching:
                matching.sort(key=lambda pair: (pair[1], pair[0]))
                worst_qid, worst_sc = matching[0]
                lens_veto_flags.append({
                    "module_id": mod_id,
                    "question_id": worst_qid,
                    "label": reason_lbl,
                    "cap": cap_val,
                    "score": round(worst_sc, 2),
                })
        else:
            vals = [sc for _, _, sc in scored_items]
            avg_sc = sum(vals) / len(vals)
            worst_qid, _, worst_sc = min(scored_items, key=lambda item: (item[2], item[0]))
            if worst_sc <= q_thresh or (avg_thresh is not None and avg_sc <= avg_thresh):
                lens_veto_flags.append({
                    "module_id": mod_id,
                    "question_id": worst_qid,
                    "label": reason_lbl,
                    "cap": cap_val,
                    "score": round(worst_sc if worst_sc <= q_thresh else avg_sc, 2),
                })

    lens_veto_flags.sort(key=lambda item: (item["cap"], item["score"], item["module_id"]))
    lens_cap_val = min((item["cap"] for item in lens_veto_flags), default=None)
    lens_veto_capped = (
        lens_cap_val is not None
        and quality_uncapped is not None
        and quality_uncapped > lens_cap_val
    )
    if quality_after_core is None:
        quality_score = None
    elif lens_cap_val is not None:
        quality_score = round(min(quality_after_core, lens_cap_val), 2)
    else:
        quality_score = quality_after_core

    attract_parts: list[tuple[float, float]] = []
    val_avg = _weighted_average(valuation_pairs)
    if val_avg is not None:
        attract_parts.append((val_avg, _ATTRACTIVENESS_WEIGHTS["valuation"]))
    growth_avg = _weighted_average(growth_pairs)
    if growth_avg is not None:
        attract_parts.append((growth_avg, _ATTRACTIVENESS_WEIGHTS["growth"]))
    attract_raw = _weighted_average(attract_parts)
    attractiveness_score = round(attract_raw, 2) if attract_raw is not None else None

    return {
        "quality_score": quality_score,
        "core_quality_score": core_quality_score,
        "quality_score_uncapped": quality_uncapped,
        "attractiveness_score": attractiveness_score,
        "veto_flags": veto_flags,
        "veto_capped": veto_capped,
        "lens_veto_flags": lens_veto_flags,
        "lens_veto_capped": lens_veto_capped,
        "improving_count": improving_count,
        "deteriorating_count": deteriorating_count,
    }


def _compute_reversal_track(
    obs_map: Mapping[str, Mapping[str, Any]],
    question_info: Mapping[str, Mapping[str, Any]],
    dual: Mapping[str, Any],
    *,
    profile_modules: set[str] | frozenset[str] | None = None,
) -> dict[str, Any]:
    """Compute high-odds cyclical-bottom / turnaround reversal score with 3 anti-falling-knife gates.

    Gates:
      1. structural_disruption (cap 3.5, status=blocked): CYCCLR_01/TURNVIA_01/RECOVERY_01/IQS_18 <= 3.0
      2. equity_wipeout_or_veto (cap 3.8, status=blocked): core veto_flags OR TURNVIA_03/RECOVERY_04/DISTRESSED_02 <= 3.0
      3. chronic_trough_or_bleeding (cap 4.8, status=premature): CYCCLR_02/CYCCLR_03/TURNVIA_02/EXP_02/TURNAROUND_01/RECOVERY_03 <= 3.0
    """
    active_core: dict[str, tuple[str, float, float, bool]] = {}
    scored_by_qid: dict[str, tuple[float, float]] = {}
    has_reversal_obs = False

    for qid, rec in obs_map.items():
        if rec.get("answer_status") != "scored":
            continue
        sc = rec.get("reported_score")
        if sc is None:
            continue
        meta = question_info.get(qid)
        if not meta or meta.get("stage") == "facts":
            continue
        w = _confidence_weight(rec.get("confidence"))
        sc_f = float(sc)
        scored_by_qid[qid] = (sc_f, w)
        sup_qid = meta.get("supersedes")
        if isinstance(sup_qid, str) and sup_qid and sup_qid not in scored_by_qid:
            scored_by_qid[sup_qid] = (sc_f, w)
        if str(meta.get("module_id") or "") in _REVERSAL_TRIGGER_MODULES:
            has_reversal_obs = True
        construct_id = meta.get("construct_id")
        if meta.get("comparison_role") == "core" and isinstance(construct_id, str) and construct_id:
            is_rep = bool(meta.get("replaces"))
            prev = active_core.get(construct_id)
            if prev is None or (is_rep and not prev[3]):
                active_core[construct_id] = (qid, sc_f, w, is_rep)

    if not scored_by_qid:
        return {
            "reversal_score": None,
            "reversal_score_uncapped": None,
            "reversal_status": "not_applicable",
            "reversal_flags": [],
        }

    iqs_22_entry = active_core.get("IQS_22")
    has_deep_value = iqs_22_entry is not None and iqs_22_entry[1] >= 7.0
    has_profile_trigger = bool(
        profile_modules and (set(profile_modules) & _REVERSAL_TRIGGER_MODULES)
    )
    if not (has_reversal_obs or has_profile_trigger or has_deep_value):
        return {
            "reversal_score": None,
            "reversal_score_uncapped": None,
            "reversal_status": "not_applicable",
            "reversal_flags": [],
        }

    # Evaluate the 3 anti-falling-knife gates
    flags: list[dict[str, Any]] = []
    has_disruption = False
    has_wipeout = False
    has_premature = False

    def _add_flag(code: str, label: str, qid: str, score_val: float) -> None:
        flags.append({
            "code": code,
            "label": label,
            "question_id": qid,
            "score": round(score_val, 2),
        })

    # Gate 1: Structural Disruption / Melting Ice Cube (Kodak/Nokia)
    # Hard trigger at <= 3.0, plus corroborated LLM-compression trigger (2+ disruption signals <= 4.0).
    disruption_soft_hits: list[tuple[str, str, float]] = []
    for qid in ("CYCCLR_01", "TURNVIA_01", "RECOVERY_01"):
        if qid in scored_by_qid:
            val = scored_by_qid[qid][0]
            if val <= _REVERSAL_GATE_THRESHOLD:
                has_disruption = True
                _add_flag("structural_disruption", "行业颠覆/需求永久萎缩", qid, val)
            elif val <= 4.0:
                disruption_soft_hits.append((qid, "行业颠覆风险(压缩警戒)", val))
    iqs_18 = active_core.get("IQS_18")
    if iqs_18 is not None:
        if iqs_18[1] <= _REVERSAL_GATE_THRESHOLD:
            has_disruption = True
            _add_flag("structural_disruption", "颠覆防御失守", iqs_18[0], iqs_18[1])
        elif iqs_18[1] <= 4.0:
            disruption_soft_hits.append((iqs_18[0], "颠覆防御偏弱(压缩警戒)", iqs_18[1]))
    if not has_disruption and len(disruption_soft_hits) >= 2:
        has_disruption = True
        for qid, lbl, val in disruption_soft_hits:
            _add_flag("structural_disruption", lbl, qid, val)

    # Gate 2: Core Veto (Accounting/Governance/Solvency) OR Minority Equity Wipeout
    for vf in dual.get("veto_flags") or ():
        has_wipeout = True
        _add_flag(
            "equity_wipeout_or_veto",
            f"核心否决·{vf.get('label', vf.get('question_id'))}",
            str(vf.get("question_id") or ""),
            float(vf.get("score") or 0.0),
        )
    for qid, lbl in (
        ("TURNVIA_03", "重整/摊薄危及老股东"),
        ("RECOVERY_04", "恢复成果难留普通股"),
        ("DISTRESSED_02", "普通股剩余价值告急"),
    ):
        if qid in scored_by_qid and scored_by_qid[qid][0] <= _REVERSAL_GATE_THRESHOLD:
            has_wipeout = True
            _add_flag("equity_wipeout_or_veto", lbl, qid, scored_by_qid[qid][0])

    # Gate 3: Chronic L-shaped Zombie Trough / Unstopped Bleeding
    # Hard trigger at <= 3.0, plus lens-average <= 4.5 safeguard for LLM 5-7 score compression.
    for qid, lbl in (
        ("CYCCLR_02", "供给未出清/僵尸磨底"),
        ("CYCCLR_03", "成本靠后难熬寒冬"),
        ("TURNVIA_02", "尚未止血/缺硬拐点"),
        ("TURNAROUND_01", "修复仅口号无改善"),
        ("RECOVERY_03", "缺乏可验证恢复里程碑"),
        ("EXP_02", "近期领先指标仍在恶化"),
    ):
        if qid in scored_by_qid and scored_by_qid[qid][0] <= _REVERSAL_GATE_THRESHOLD:
            has_premature = True
            _add_flag("chronic_trough_or_bleeding", lbl, qid, scored_by_qid[qid][0])
    for lens_mod, lens_qids, lbl in (
        ("cycle_clearing_deep", ("CYCCLR_01", "CYCCLR_02", "CYCCLR_03"), "周期出清透镜均分偏低"),
        ("turnaround_viability_deep", ("TURNVIA_01", "TURNVIA_02", "TURNVIA_03"), "困境反转透镜均分偏低"),
    ):
        l_vals = [scored_by_qid[q][0] for q in lens_qids if q in scored_by_qid]
        if l_vals:
            l_avg = sum(l_vals) / len(l_vals)
            if l_avg <= _LENS_ALERT_AVG_MAX and not has_premature:
                has_premature = True
                _add_flag("chronic_trough_or_bleeding", lbl, lens_mod, l_avg)

    severity_rank = {
        "structural_disruption": 0,
        "equity_wipeout_or_veto": 1,
        "chronic_trough_or_bleeding": 2,
    }
    flags.sort(key=lambda f: (severity_rank.get(f["code"], 9), f["score"], f["question_id"]))

    # Pillar 1: Asymmetric Valuation & Catalysts (40%)
    val_pairs: list[tuple[float, float]] = []
    for cid in ("IQS_22", "IQS_23", "IQS_24"):
        if cid in active_core:
            val_pairs.append((active_core[cid][1], active_core[cid][2]))
    for qid in _REVERSAL_VALUATION_QIDS:
        if qid in scored_by_qid:
            val_pairs.append(scored_by_qid[qid])

    # Pillar 2: Supply Clearing / Turnaround Inflection / Disruption-Immunity (35%)
    clearing_pairs: list[tuple[float, float]] = []
    has_dedicated_clearing = False
    for qid in _REVERSAL_CLEARING_QIDS:
        if qid in scored_by_qid:
            clearing_pairs.append(scored_by_qid[qid])
            if qid != "EXP_02":
                has_dedicated_clearing = True
    if not has_dedicated_clearing:
        # v3.6 fallback: lean on disruption defense & capital discipline alongside EXP_02
        for cid in ("IQS_18", "IQS_14"):
            if cid in active_core:
                clearing_pairs.append((active_core[cid][1], active_core[cid][2]))

    # Pillar 3: Extended-Winter Survivor Floor (25%, excludes trough ROE/margin penalty)
    survivor_pairs: list[tuple[float, float]] = []
    for cid in _REVERSAL_SURVIVOR_CONSTRUCTS:
        if cid in active_core:
            survivor_pairs.append((active_core[cid][1], active_core[cid][2]))

    pillar_parts: list[tuple[float, float]] = []
    val_avg = _weighted_average(val_pairs)
    if val_avg is not None:
        pillar_parts.append((val_avg, _REVERSAL_WEIGHTS["valuation"]))
    clearing_avg = _weighted_average(clearing_pairs)
    if clearing_avg is not None:
        pillar_parts.append((clearing_avg, _REVERSAL_WEIGHTS["clearing"]))
    survivor_avg = _weighted_average(survivor_pairs)
    if survivor_avg is not None:
        pillar_parts.append((survivor_avg, _REVERSAL_WEIGHTS["survivor"]))

    raw_rev = _weighted_average(pillar_parts)
    if raw_rev is None:
        return {
            "reversal_score": None,
            "reversal_score_uncapped": None,
            "reversal_status": "not_applicable",
            "reversal_flags": flags,
        }

    uncapped = round(raw_rev, 2)
    if has_disruption:
        final_score = round(min(uncapped, _REVERSAL_DISRUPTION_CAP), 2)
        status_val = "blocked"
    elif has_wipeout:
        final_score = round(min(uncapped, _REVERSAL_VETO_WIPEOUT_CAP), 2)
        status_val = "blocked"
    elif has_premature:
        final_score = round(min(uncapped, _REVERSAL_PREMATURE_CAP), 2)
        status_val = "premature"
    else:
        final_score = uncapped
        status_val = "eligible"

    return {
        "reversal_score": final_score,
        "reversal_score_uncapped": uncapped,
        "reversal_status": status_val,
        "reversal_flags": flags,
    }


def _extract_moat_archetypes(
    obs_map: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Extract scored moat-archetype observations (skipping not_applicable/unscored)."""
    found: list[dict[str, Any]] = []
    for spec in MOAT_ARCHETYPES:
        rec = obs_map.get(spec["question_id"])
        if not rec or rec.get("answer_status") != "scored":
            continue
        sc = rec.get("reported_score")
        if sc is None:
            continue
        score_val = round(float(sc), 2)
        if score_val >= _ARCHETYPE_VERIFIED_MIN:
            tier = "verified"
        elif score_val <= _ARCHETYPE_TRAP_MAX:
            tier = "trap"
        else:
            tier = "partial"
        found.append({
            "archetype": spec["archetype"],
            "question_id": spec["question_id"],
            "label": spec["label"],
            "score": score_val,
            "tier": tier,
        })
    found.sort(key=lambda item: (-item["score"], item["question_id"]))
    return found


def _extract_lens_alerts(
    obs_map: Mapping[str, Mapping[str, Any]],
    question_info: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Surface low-scoring triggered lenses (red-flag/subtype/alpha/archetype/reversal)."""
    grouped: dict[str, list[float]] = defaultdict(list)
    fallback_names: dict[str, str] = {}
    meta_label_overrides: dict[str, tuple[str, str]] = {}
    for qid, rec in obs_map.items():
        if rec.get("answer_status") != "scored":
            continue
        sc = rec.get("reported_score")
        if sc is None:
            continue
        meta = question_info.get(qid)
        if not meta:
            continue
        mod_id = str(meta.get("module_id") or "")
        if not mod_id:
            continue
        if mod_id not in LENS_ALERT_LABELS and meta.get("module_kind") != "lenses":
            continue
        grouped[mod_id].append(float(sc))
        if mod_id not in fallback_names:
            fallback_names[mod_id] = str(meta.get("module_name") or mod_id)
        if mod_id not in meta_label_overrides:
            mod_meta = meta.get("module_metadata")
            if isinstance(mod_meta, Mapping):
                a_lbl = mod_meta.get("alert_label")
                a_cat = mod_meta.get("alert_category")
                if isinstance(a_lbl, str) and a_lbl.strip():
                    meta_label_overrides[mod_id] = (
                        a_lbl.strip(),
                        str(a_cat).strip() if isinstance(a_cat, str) and a_cat.strip() else "subtype",
                    )

    alerts: list[dict[str, Any]] = []
    for mod_id, vals in grouped.items():
        avg_sc = round(sum(vals) / len(vals), 2)
        min_sc = round(min(vals), 2)
        if avg_sc > _LENS_ALERT_AVG_MAX and min_sc > _LENS_ALERT_MIN_MAX:
            continue
        label, category = meta_label_overrides.get(
            mod_id,
            LENS_ALERT_LABELS.get(mod_id, (fallback_names.get(mod_id, mod_id), "subtype")),
        )
        is_severe = (
            avg_sc <= _LENS_SEVERE_AVG_MAX
            or min_sc <= _LENS_SEVERE_MIN_MAX
            or (category in {"red_flag", "reversal", "paradigm_disruption"} and avg_sc <= _LENS_ALERT_AVG_MAX)
        )
        alerts.append({
            "module_id": mod_id,
            "label": label,
            "category": category,
            "severity": "severe" if is_severe else "warning",
            "avg_score": avg_sc,
            "min_score": min_sc,
            "scored_count": len(vals),
        })
    alerts.sort(
        key=lambda item: (
            0 if item["severity"] == "severe" else 1,
            item["avg_score"],
            item["module_id"],
        )
    )
    return alerts


def read_leaderboard(
    config: Mapping[str, Any],
    *,
    iqs_root: Path,
    universe_id: str | None = None,
    query: str = "",
    market: str = "",
    sector: str = "",
    status: str = "all",
    min_avg_score: float | None = None,
    min_quality_score: float | None = None,
    min_attractiveness_score: float | None = None,
    min_reversal_score: float | None = None,
    reversal_status: str = "",
    exclude_vetoed: bool = False,
    exclude_lens_alerts: bool = False,
    moat_archetype: str = "",
    min_archetype_score: float | None = None,
    min_scored: int | None = None,
    dimension: str = "",
    min_dimension_score: float | None = None,
    question_id: str = "",
    min_question_score: float | None = None,
    sort_by: str = "avg_score",
    sort_dir: str = "desc",
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """Build cross-company observation ranking and filter view strictly read-only."""
    if status not in {"all", "has_answers", "complete", "incomplete", "unscanned"}:
        raise ProductError("invalid_query", "status 筛选条件无效。")
    arch_filter = moat_archetype.strip().lower()
    if arch_filter and arch_filter not in _MOAT_ARCHETYPE_FILTER_VALUES:
        raise ProductError("invalid_query", "moat_archetype 筛选条件无效。")
    rev_status_filter = reversal_status.strip().lower()
    if rev_status_filter and rev_status_filter not in _REVERSAL_STATUS_FILTER_VALUES:
        raise ProductError("invalid_query", "reversal_status 筛选条件无效。")
    if min_reversal_score is not None and (
        isinstance(min_reversal_score, bool)
        or not math.isfinite(min_reversal_score)
        or not 0.0 <= min_reversal_score <= 10.0
    ):
        raise ProductError("invalid_query", "min_reversal_score 筛选条件无效。")
    if min_archetype_score is not None and (
        isinstance(min_archetype_score, bool)
        or not math.isfinite(min_archetype_score)
        or not 0.0 <= min_archetype_score <= 10.0
    ):
        raise ProductError("invalid_query", "min_archetype_score 筛选条件无效。")
    if sort_by not in {
        "avg_score",
        "quality_score",
        "attractiveness_score",
        "reversal_score",
        "answered_count",
        "latest_observed_at",
        "question_score",
        "dimension_score",
        "name",
        "ticker",
    }:
        raise ProductError("invalid_query", "sort_by 排序字段无效。")
    if sort_dir not in {"asc", "desc"}:
        raise ProductError("invalid_query", "sort_dir 排序方向无效。")
    if not 1 <= limit <= 500 or offset < 0:
        raise ProductError("invalid_query", "分页范围无效。")
    if min_scored is not None and (isinstance(min_scored, bool) or min_scored < 0):
        raise ProductError("invalid_query", "min_scored 筛选条件无效。")

    from .worker_catalog import resolve_observations_db_path

    eff_universe_id = universe_id or str(config.get("universe_id") or "default")
    scan_db = _resolve_scan_db_path(config)
    obs_db = resolve_observations_db_path(config)
    qmeta = _load_question_meta(iqs_root, config)
    question_info: dict[str, dict[str, Any]] = qmeta["questions"]
    basic_ids: set[str] = qmeta["basic_ids"]
    basic_target: int = qmeta["basic_target_count"]

    entities, universe_members = _read_entity_directory(scan_db, universe_id=eff_universe_id)
    sectors_by_entity = _extract_entity_sectors(
        config, extra_non_sector_ids=qmeta.get("non_sector_ids") or frozenset()
    )
    profile_modules_by_entity = _extract_entity_profile_modules(config)
    sw_by_name, sw_by_ticker = _load_stockwiki_company_aliases(config)

    selected_qid = question_id.strip()

    # Read latest completed observation per (entity_id, question_id) via SQL ROW_NUMBER() + cache.
    # Omit payload_json completely when question_id is not specified to avoid multi-MB I/O.
    latest_by_entity, question_company_counts = read_leaderboard_observations_cached(
        obs_db,
        selected_qid=selected_qid,
    )

    if universe_members:
        member_order = list(universe_members)
        member_set = set(member_order)
        target_eids = member_order
    else:
        target_eids = sorted(set(entities) | set(latest_by_entity))
        member_set = set(target_eids)

    markets_seen: set[str] = set()
    sector_counts: dict[str, int] = defaultdict(int)
    dimensions_seen: set[str] = set()
    archetype_verified_counts: dict[str, int] = defaultdict(int)
    archetype_scored_counts: dict[str, int] = defaultdict(int)
    companies_with_answers = 0
    rows_built: list[dict[str, Any]] = []

    q_lower = query.strip().lower()
    market_filter = market.strip().upper()
    sector_filter = sector.strip().lower()
    selected_dim = dimension.strip().lower()

    for eid in target_eids:
        ent = entities.get(eid) or {
            "entity_id": eid,
            "canonical_name": eid,
            "ticker": None,
            "market": None,
            "exchange": None,
            "security_id": None,
            "listings": [],
            "source_aliases": [],
        }
        ent_market = str(ent.get("market") or "").upper() or None
        if ent_market:
            markets_seen.add(ent_market)

        ent_sector = sectors_by_entity.get(eid)
        ent_sector_label = SECTOR_LABELS.get(ent_sector, ent_sector) if ent_sector else None
        if ent_sector:
            sector_counts[ent_sector] += 1

        obs_map = latest_by_entity.get(eid) or {}
        answered_count = len(obs_map)
        if answered_count > 0:
            companies_with_answers += 1

        basic_answered = (
            sum(1 for qid in obs_map if qid in basic_ids)
            if basic_ids
            else min(answered_count, basic_target)
        )
        if basic_target > 0 and basic_answered >= basic_target:
            comp_status = "complete"
        elif answered_count > 0:
            comp_status = "incomplete"
        else:
            comp_status = "unscanned"

        scores: list[float] = []
        dim_buckets: dict[str, list[float]] = defaultdict(list)
        models_seen: set[str] = set()
        latest_ts: str | None = None
        insufficient_evidence_count = 0

        for qid, rec in obs_map.items():
            ts = rec.get("observed_at")
            if isinstance(ts, str) and (latest_ts is None or ts > latest_ts):
                latest_ts = ts
            model_name = rec.get("model_resolved")
            if isinstance(model_name, str) and model_name:
                models_seen.add(model_name)
            if rec.get("answer_status") == "insufficient_evidence":
                insufficient_evidence_count += 1
            sc = rec.get("reported_score")
            if sc is not None:
                scores.append(sc)
                meta = question_info.get(qid)
                dim_key = meta["dimension"] if meta else "other"
                dim_buckets[dim_key].append(sc)
                dimensions_seen.add(dim_key)

        avg_score = round(sum(scores) / len(scores), 2) if scores else None
        min_score = round(min(scores), 2) if scores else None
        max_score = round(max(scores), 2) if scores else None
        high_score_count = sum(1 for s in scores if s >= 7.0)
        low_score_count = sum(1 for s in scores if s <= 4.0)
        dimension_scores = {
            dim_key: round(sum(vals) / len(vals), 2)
            for dim_key, vals in sorted(dim_buckets.items(), key=lambda kv: _dimension_sort_key(kv[0]))
            if vals
        }
        dual = _compute_dual_leaderboard_scores(obs_map, question_info)
        reversal = _compute_reversal_track(
            obs_map,
            question_info,
            dual,
            profile_modules=profile_modules_by_entity.get(eid),
        )
        comp_archetypes = _extract_moat_archetypes(obs_map)
        comp_lens_alerts = _extract_lens_alerts(obs_map, question_info)
        for tag in comp_archetypes:
            archetype_scored_counts[tag["archetype"]] += 1
            if tag["tier"] == "verified":
                archetype_verified_counts[tag["archetype"]] += 1

        selected_q_obj: dict[str, Any] | None = None
        if selected_qid and selected_qid in obs_map:
            rec = obs_map[selected_qid]
            ans = _parse_answer_payload(rec.get("payload_json"))
            summary_raw = str(ans.get("summary") or "").strip()
            meta = question_info.get(selected_qid) or {}
            selected_q_obj = {
                "question_id": selected_qid,
                "question_text": meta.get("question_text") or selected_qid,
                "reported_score": rec.get("reported_score"),
                "answer_status": rec.get("answer_status"),
                "confidence": ans.get("confidence"),
                "summary_excerpt": (summary_raw[:180] + "…") if len(summary_raw) > 180 else summary_raw,
                "model_resolved": rec.get("model_resolved"),
                "observed_at": rec.get("observed_at"),
            }

        # Apply filters
        if market_filter and (ent_market or "") != market_filter:
            continue
        if sector_filter and (ent_sector or "").lower() != sector_filter:
            continue
        if status == "has_answers" and answered_count == 0:
            continue
        if status in {"complete", "incomplete", "unscanned"} and comp_status != status:
            continue
        if q_lower:
            search_tokens = _collect_search_aliases(
                ent,
                sector=ent_sector,
                sector_label=ent_sector_label,
                sw_by_name=sw_by_name,
                sw_by_ticker=sw_by_ticker,
            )
            haystack = " ".join(tok.lower() for tok in search_tokens)
            if q_lower not in haystack:
                continue
        if min_avg_score is not None:
            if avg_score is None or avg_score < min_avg_score:
                continue
        if min_quality_score is not None:
            if dual["quality_score"] is None or dual["quality_score"] < min_quality_score:
                continue
        if min_attractiveness_score is not None:
            if dual["attractiveness_score"] is None or dual["attractiveness_score"] < min_attractiveness_score:
                continue
        if min_reversal_score is not None:
            if reversal["reversal_score"] is None or reversal["reversal_score"] < min_reversal_score:
                continue
        if rev_status_filter:
            r_st = reversal["reversal_status"]
            if rev_status_filter == "any":
                if r_st == "not_applicable":
                    continue
            elif r_st != rev_status_filter:
                continue
        if exclude_vetoed and (dual["veto_flags"] or dual["lens_veto_flags"]):
            continue
        if exclude_lens_alerts and comp_lens_alerts:
            continue
        if arch_filter:
            threshold = (
                min_archetype_score
                if min_archetype_score is not None
                else _ARCHETYPE_VERIFIED_MIN
            )
            if arch_filter == "any_verified":
                if not any(tag["score"] >= threshold for tag in comp_archetypes):
                    continue
            else:
                matched_tag = next(
                    (tag for tag in comp_archetypes if tag["archetype"] == arch_filter),
                    None,
                )
                if matched_tag is None or matched_tag["score"] < threshold:
                    continue
        if min_scored is not None and len(scores) < min_scored:
            continue
        if selected_dim and min_dimension_score is not None:
            dim_val = dimension_scores.get(selected_dim)
            if dim_val is None or dim_val < min_dimension_score:
                continue
        if selected_qid:
            if selected_q_obj is None:
                continue
            if min_question_score is not None:
                q_val = selected_q_obj.get("reported_score")
                if q_val is None or q_val < min_question_score:
                    continue

        rows_built.append({
            "entity_id": eid,
            "canonical_name": ent.get("canonical_name") or eid,
            "ticker": ent.get("ticker"),
            "market": ent_market,
            "exchange": ent.get("exchange"),
            "security_id": ent.get("security_id"),
            "sector": ent_sector,
            "sector_label": ent_sector_label,
            "answered_count": answered_count,
            "basic_answered_count": basic_answered,
            "basic_target_count": basic_target,
            "scored_count": len(scores),
            "insufficient_evidence_count": insufficient_evidence_count,
            "completion_status": comp_status,
            "avg_reported_score": avg_score,
            "quality_score": dual["quality_score"],
            "core_quality_score": dual["core_quality_score"],
            "quality_score_uncapped": dual["quality_score_uncapped"],
            "attractiveness_score": dual["attractiveness_score"],
            "reversal_score": reversal["reversal_score"],
            "reversal_score_uncapped": reversal["reversal_score_uncapped"],
            "reversal_status": reversal["reversal_status"],
            "reversal_flags": reversal["reversal_flags"],
            "veto_flags": dual["veto_flags"],
            "veto_capped": dual["veto_capped"],
            "lens_veto_flags": dual["lens_veto_flags"],
            "lens_veto_capped": dual["lens_veto_capped"],
            "improving_count": dual["improving_count"],
            "deteriorating_count": dual["deteriorating_count"],
            "moat_archetypes": comp_archetypes,
            "lens_alerts": comp_lens_alerts,
            "min_reported_score": min_score,
            "max_reported_score": max_score,
            "high_score_count": high_score_count,
            "low_score_count": low_score_count,
            "latest_observed_at": latest_ts,
            "models_used": sorted(models_seen),
            "dimension_scores": dimension_scores,
            "selected_question": selected_q_obj,
        })

    reverse = sort_dir == "desc"

    def _sort_value(item: Mapping[str, Any]) -> Any:
        if sort_by == "avg_score":
            return item["avg_reported_score"]
        if sort_by == "quality_score":
            return item["quality_score"]
        if sort_by == "attractiveness_score":
            return item["attractiveness_score"]
        if sort_by == "reversal_score":
            return item["reversal_score"]
        if sort_by == "answered_count":
            return item["answered_count"]
        if sort_by == "latest_observed_at":
            return item["latest_observed_at"]
        if sort_by == "question_score":
            sq = item.get("selected_question")
            return sq.get("reported_score") if isinstance(sq, Mapping) else None
        if sort_by == "dimension_score":
            return item["dimension_scores"].get(selected_dim) if selected_dim else None
        if sort_by == "ticker":
            return (item.get("ticker") or "").upper() or None
        return item.get("canonical_name") or item["entity_id"]

    present = [row for row in rows_built if _sort_value(row) is not None]
    missing = [row for row in rows_built if _sort_value(row) is None]
    present.sort(key=lambda r: (_sort_value(r), r["answered_count"], r["canonical_name"]), reverse=reverse)
    missing.sort(key=lambda r: (-r["answered_count"], r["canonical_name"]))
    ordered = present + missing

    total_matched = len(ordered)
    page_items = ordered[offset : offset + limit]

    # Build available question list (questions with at least 1 answer in target set, or basic bank)
    answered_in_universe: dict[str, int] = {}
    for qid, eids in question_company_counts.items():
        cnt = len(eids & member_set) if member_set else len(eids)
        if cnt > 0:
            answered_in_universe[qid] = cnt

    q_candidates = set(answered_in_universe) | set(basic_ids)
    available_questions: list[dict[str, Any]] = []
    for qid in q_candidates:
        meta = question_info.get(qid) or {
            "question_id": qid,
            "question_text": qid,
            "module_id": "unknown",
            "module_name": "其他",
            "dimension": "other",
            "dimension_label": "其他",
            "stage": "basic" if qid in basic_ids else "specialized",
            "order": 99_999,
        }
        available_questions.append({
            "question_id": qid,
            "question_text": meta["question_text"],
            "module_id": meta["module_id"],
            "module_name": meta["module_name"],
            "dimension": meta["dimension"],
            "dimension_label": meta["dimension_label"],
            "stage": meta["stage"],
            "answered_companies_count": answered_in_universe.get(qid, 0),
            "_order": meta.get("order", 99_999),
        })
    available_questions.sort(key=lambda q: (q["_order"], q["question_id"]))
    for q in available_questions:
        q.pop("_order", None)

    available_dimensions = [
        {"dimension": dim, "label": _dimension_label(dim)}
        for dim in sorted(dimensions_seen or set(DIMENSION_LABELS), key=_dimension_sort_key)
    ]
    available_sectors = [
        {"sector": sec, "label": SECTOR_LABELS.get(sec, sec), "count": count}
        for sec, count in sorted(sector_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    available_moat_archetypes = [
        {
            "archetype": spec["archetype"],
            "question_id": spec["question_id"],
            "label": spec["label"],
            "verified_count": archetype_verified_counts.get(spec["archetype"], 0),
            "scored_count": archetype_scored_counts.get(spec["archetype"], 0),
        }
        for spec in MOAT_ARCHETYPES
    ]

    return {
        "schema_version": "iqs-leaderboard/1",
        "universe_id": eff_universe_id,
        "observed_at": _utc_now_iso(),
        "score_semantics_note": SCORE_SEMANTICS_NOTE,
        "total_universe": len(target_eids),
        "companies_with_answers": companies_with_answers,
        "total_matched": total_matched,
        "limit": limit,
        "offset": offset,
        "available_markets": sorted(markets_seen, key=lambda m: (_MARKET_PRIORITY.get(m, 9), m)),
        "available_sectors": available_sectors,
        "available_moat_archetypes": available_moat_archetypes,
        "available_dimensions": available_dimensions,
        "available_questions": available_questions,
        "items": page_items,
    }


def read_company_answers(
    config: Mapping[str, Any],
    entity_id: str,
    *,
    iqs_root: Path,
    include_history: bool = False,
) -> dict[str, Any]:
    """Return enriched, question-level completed answers for one company strictly read-only."""
    if not isinstance(entity_id, str) or not _ENTITY_ID_RE.fullmatch(entity_id):
        raise ProductError("invalid_entity_id", "公司标识无效。")

    from .worker_catalog import resolve_observations_db_path

    scan_db = _resolve_scan_db_path(config)
    obs_db = resolve_observations_db_path(config)
    qmeta = _load_question_meta(iqs_root, config)
    question_info: dict[str, dict[str, Any]] = qmeta["questions"]
    basic_ids: set[str] = qmeta["basic_ids"]
    basic_order: dict[str, int] = qmeta.get("basic_order") or {}
    basic_target: int = qmeta["basic_target_count"]

    entities, _ = _read_entity_directory(scan_db)
    sectors_by_entity = _extract_entity_sectors(
        config, extra_non_sector_ids=qmeta.get("non_sector_ids") or frozenset()
    )
    profile_modules_by_entity = _extract_entity_profile_modules(config)

    raw_rows: list[sqlite3.Row] = []
    if obs_db is not None and obs_db.is_file():
        try:
            conn = _open_readonly_sqlite(obs_db)
        except sqlite3.Error:
            conn = None
        if conn is not None:
            with contextlib.closing(conn):
                try:
                    has_table = conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='quick_scan_observation'"
                    ).fetchone()
                    if has_table is not None:
                        raw_rows = conn.execute(
                            """
                            SELECT observation_id, entity_id, security_id, question_id, scope,
                                   observed_at, information_cutoff, provider, model_resolved,
                                   answer_status, reported_score, qualification_status,
                                   publication_status, import_sequence, payload_json
                            FROM quick_scan_observation
                            WHERE entity_id = ?
                            ORDER BY observed_at ASC, import_sequence ASC
                            """,
                            (entity_id,),
                        ).fetchall()
                except sqlite3.Error:
                    raw_rows = []

    if entity_id not in entities and not raw_rows:
        raise ProductError("not_found", f"Entity {entity_id} not found", 404)

    ent = entities.get(entity_id) or {
        "entity_id": entity_id,
        "canonical_name": entity_id,
        "ticker": None,
        "market": None,
        "exchange": None,
        "security_id": None,
    }
    ent_sector = sectors_by_entity.get(entity_id)
    ent_sector_label = SECTOR_LABELS.get(ent_sector, ent_sector) if ent_sector else None

    formatted: list[dict[str, Any]] = []
    latest_by_qid: dict[str, dict[str, Any]] = {}

    for row in raw_rows:
        qid = str(row["question_id"] or "")
        meta = question_info.get(qid) or {}
        ans = _parse_answer_payload(row["payload_json"])
        raw_cov = ans.get("coverage")
        coverage: Mapping[str, Any] = raw_cov if isinstance(raw_cov, Mapping) else {}
        evidence_clean: list[dict[str, Any]] = []
        for ev in ans.get("evidence") or ():
            if not isinstance(ev, Mapping):
                continue
            url = ev.get("url")
            safe_url = (
                url
                if isinstance(url, str) and (url.startswith("https://") or url.startswith("http://"))
                else None
            )
            evidence_clean.append({
                "id": str(ev.get("id") or ""),
                "title": str(ev.get("title") or ""),
                "url": safe_url,
                "published_at": str(ev.get("published_at") or "") or None,
                "claim": str(ev.get("claim") or ""),
            })
        missing_fields = [str(x) for x in (ans.get("missing_fields") or ()) if isinstance(x, str) and x.strip()]
        watch_triggers = [str(x) for x in (ans.get("watch_triggers") or ()) if isinstance(x, str) and x.strip()]
        metrics_clean = _normalize_metrics(ans.get("metrics"))
        dim = str(meta.get("dimension") or "other")
        raw_as_of = ans.get("information_as_of")
        info_as_of = str(raw_as_of).strip() if isinstance(raw_as_of, str) and raw_as_of.strip() else None
        raw_cutoff = row["information_cutoff"]
        info_cutoff = str(raw_cutoff).strip() if isinstance(raw_cutoff, str) and raw_cutoff.strip() else None

        entry = {
            "observation_id": row["observation_id"],
            "question_id": qid,
            "question_text": meta.get("question_text") or qid,
            "module_id": meta.get("module_id") or "other",
            "module_name": meta.get("module_name") or "其他",
            "dimension": dim,
            "dimension_label": _dimension_label(dim),
            "stage": meta.get("stage") or ("basic" if qid in basic_ids else "specialized"),
            "scope": row["scope"] or meta.get("scope") or "entity",
            "answer_status": row["answer_status"],
            "reported_score": _safe_float(row["reported_score"]),
            "confidence": ans.get("confidence"),
            "trend": ans.get("trend"),
            "basis": ans.get("basis"),
            "information_as_of": info_as_of,
            "information_cutoff": info_cutoff,
            "period_start": ans.get("period_start"),
            "period_end": ans.get("period_end"),
            "summary": str(ans.get("summary") or "").strip(),
            "counterevidence": str(ans.get("counterevidence") or "").strip() or None,
            "coverage_status": coverage.get("status"),
            "coverage_reason": coverage.get("reason"),
            "metrics": metrics_clean,
            "evidence": evidence_clean,
            "missing_fields": missing_fields,
            "watch_triggers": watch_triggers,
            "provider": row["provider"],
            "model_resolved": row["model_resolved"],
            "observed_at": row["observed_at"],
            "publication_status": row["publication_status"],
            "_order": meta.get("order", 99_999),
        }
        formatted.append(entry)
        latest_by_qid[qid] = entry

    selected = formatted if include_history else list(latest_by_qid.values())
    selected.sort(key=lambda item: (item["_order"], item["question_id"], item.get("observed_at") or ""))
    for item in selected:
        item.pop("_order", None)

    latest_values = list(latest_by_qid.values())
    scores = [item["reported_score"] for item in latest_values if item["reported_score"] is not None]
    dim_buckets: dict[str, list[float]] = defaultdict(list)
    dim_answered: dict[str, int] = defaultdict(int)
    dim_insufficient: dict[str, int] = defaultdict(int)
    models_seen: set[str] = set()
    latest_ts: str | None = None
    insufficient_evidence_count = 0

    for item in latest_values:
        dim_key = item["dimension"]
        dim_answered[dim_key] += 1
        if item.get("answer_status") == "insufficient_evidence":
            insufficient_evidence_count += 1
            dim_insufficient[dim_key] += 1
        if item["reported_score"] is not None:
            dim_buckets[dim_key].append(item["reported_score"])
        if isinstance(item.get("model_resolved"), str) and item["model_resolved"]:
            models_seen.add(item["model_resolved"])
        ts = item.get("observed_at")
        if isinstance(ts, str) and (latest_ts is None or ts > latest_ts):
            latest_ts = ts

    dimension_scores = {
        dim_key: round(sum(vals) / len(vals), 2)
        for dim_key, vals in sorted(dim_buckets.items(), key=lambda kv: _dimension_sort_key(kv[0]))
        if vals
    }
    dual = _compute_dual_leaderboard_scores(latest_by_qid, question_info)
    reversal = _compute_reversal_track(
        latest_by_qid,
        question_info,
        dual,
        profile_modules=profile_modules_by_entity.get(entity_id),
    )
    comp_archetypes = _extract_moat_archetypes(latest_by_qid)
    comp_lens_alerts = _extract_lens_alerts(latest_by_qid, question_info)
    dimension_summary = [
        {
            "dimension": dim_key,
            "label": _dimension_label(dim_key),
            "avg_score": round(sum(dim_buckets[dim_key]) / len(dim_buckets[dim_key]), 2)
            if dim_buckets.get(dim_key)
            else None,
            "answered_count": dim_answered[dim_key],
            "scored_count": len(dim_buckets.get(dim_key, ())),
            "insufficient_count": dim_insufficient[dim_key],
        }
        for dim_key in sorted(dim_answered.keys(), key=_dimension_sort_key)
    ]

    missing_basic_qids = sorted(
        (qid for qid in basic_ids if qid not in latest_by_qid),
        key=lambda qid: (basic_order.get(qid, 99_999), qid),
    )
    missing_basic_questions: list[dict[str, Any]] = []
    for qid in missing_basic_qids:
        meta = question_info.get(qid) or {}
        dim = str(meta.get("dimension") or "other")
        missing_basic_questions.append({
            "question_id": qid,
            "question_text": meta.get("question_text") or qid,
            "module_id": meta.get("module_id") or "common",
            "module_name": meta.get("module_name") or "通用基础",
            "dimension": dim,
            "dimension_label": _dimension_label(dim),
        })

    return {
        "schema_version": "iqs-company-answers/1",
        "observed_at": _utc_now_iso(),
        "score_semantics_note": SCORE_SEMANTICS_NOTE,
        "entity_id": entity_id,
        "canonical_name": ent.get("canonical_name") or entity_id,
        "ticker": ent.get("ticker"),
        "market": ent.get("market"),
        "exchange": ent.get("exchange"),
        "sector": ent_sector,
        "sector_label": ent_sector_label,
        "answered_count": len(latest_values),
        "basic_answered_count": (
            sum(1 for qid in latest_by_qid if qid in basic_ids)
            if basic_ids
            else min(len(latest_values), basic_target)
        ),
        "basic_target_count": basic_target,
        "scored_count": len(scores),
        "insufficient_evidence_count": insufficient_evidence_count,
        "avg_reported_score": round(sum(scores) / len(scores), 2) if scores else None,
        "quality_score": dual["quality_score"],
        "core_quality_score": dual["core_quality_score"],
        "quality_score_uncapped": dual["quality_score_uncapped"],
        "attractiveness_score": dual["attractiveness_score"],
        "reversal_score": reversal["reversal_score"],
        "reversal_score_uncapped": reversal["reversal_score_uncapped"],
        "reversal_status": reversal["reversal_status"],
        "reversal_flags": reversal["reversal_flags"],
        "veto_flags": dual["veto_flags"],
        "veto_capped": dual["veto_capped"],
        "lens_veto_flags": dual["lens_veto_flags"],
        "lens_veto_capped": dual["lens_veto_capped"],
        "improving_count": dual["improving_count"],
        "deteriorating_count": dual["deteriorating_count"],
        "moat_archetypes": comp_archetypes,
        "lens_alerts": comp_lens_alerts,
        "dimension_scores": dimension_scores,
        "dimension_summary": dimension_summary,
        "missing_basic_questions": missing_basic_questions,
        "models_used": sorted(models_seen),
        "latest_observed_at": latest_ts,
        "total_observations": len(raw_rows),
        "answers": selected,
    }
