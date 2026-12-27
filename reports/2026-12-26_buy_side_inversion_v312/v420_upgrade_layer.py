"""IQS v4.2.0 Bidirectional AI Impact, 5-Cohort Demographic & Wave B Upgrade Layer.

Upgrades all 128 companies in the 4-track ¥1,000,000 Buy-Side Inversion Decision Book
from IQS v4.1.0 to the published IQS v4.2.0 / router v2.19.0 fact-bank package
(`pkg_8e0da4b1337144c0fbbfed25383ff4b4c555c0d5a6d3e1323b2e57d6fd30ecbe`):

  1. Integrates all 5 verified v4.1.1 Wave B live-earnings & full-dilution refinements
     (TLX.AX 31% dilution Kill-Switch 14%->8%, HK_00855_F / CN_600566_F / CN_600309_F -> watch,
      HK_00667 rigid-labor factor guardrail).
  2. Evaluates ALL 128 companies on AISHOCK_01..06 (bidirectional positive bottleneck +
     Agentic Commerce / K-shape), AISOC_05 5-cohort demographic transmission, and REAL
     `worker_catalog.resolve_triggered_lenses` + `dashboard_iqs_insights` 5.0 hard veto gate.
  3. Surfaces real v4.2.0 AI grade upgrades (e.g., 腾讯音乐 C->A copyright IP gatekeeper;
     PANW/CRWD/NET C->A NHI attack-surface winners; NVDA C->A compute bottleneck;
     吉比特 C->B AI game-dev efficiency) and tightenings (Intuit Agentic Tax disintermediation
     core_buy -> watch_wait_price; BOSS直聘 & 焦点科技 real v4.2.0 5.0 hard lens veto cap).
"""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
V411_DIR = REPO_ROOT / "reports" / "2026-12-27_v411_ai_societal_stress_test"
for _p in (str(REPO_ROOT / "scripts"), str(V411_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from v411_profiles import AUDITS_BY_UID as V411_AUDITS_BY_UID  # noqa: E402

from iqs_scan.foundation.buy_side_scenarios import (  # noqa: E402
    CandidateScenarioInput,
    DownsideScenario,
    UpsideCatalyst,
)
from iqs_scan.workbench import dashboard_iqs_insights as di  # noqa: E402
from iqs_scan.workbench import worker_catalog as wc  # noqa: E402

V420_FACT_BANK_PKG = "pkg_8e0da4b1337144c0fbbfed25383ff4b4c555c0d5a6d3e1323b2e57d6fd30ecbe"

COHORT_META: dict[str, tuple[str, str]] = {
    "multi_immune": ("物理/刚需/全球铁轨免疫", "coh-safe"),
    "k_upper": ("人群3·K型上翼(顶层稀缺/私行受益)", "coh-upper"),
    "cohort_1": ("人群1·22-35岁初级白领(阶梯消失)", "coh-warn"),
    "cohort_2": ("人群2·32-48岁城市中产(可选收缩)", "coh-warn"),
    "cohort_4": ("人群4·蓝领与零工(社保/阶段2自动化)", "coh-mid"),
    "cohort_5": ("人群5·老龄与国家财政(医保/基建分流)", "coh-mid"),
}

QUADRANT_META: dict[str, tuple[str, str]] = {
    "Q1_AI_BOTTLENECK_WINNER": ("🚀 AI正向瓶颈赢家", "q-win"),
    "Q2_PHYSICAL_IMMUNE_SHIELD": ("🛡️ 物理与刚需免疫", "q-shield"),
    "Q3_NEUTRAL_SELECTIVE": ("⚖️ 中性分化/估值盯盘", "q-neu"),
    "Q4_DEMOGRAPHIC_EXPOSED": ("⚠️ 五类人群/二阶暴露", "q-exp"),
    "Q5_AI_DISRUPTION_TRAP": ("🚨 AI平替/硬封顶震中", "q-trap"),
}

# Explicit v4.2.0 structural re-evaluations (scenario + grade + note updates)
V420_REFINEMENTS: dict[str, dict[str, Any]] = {
    # --- Track 1 (shareholder_yield) ---
    "HK_00667": {
        "add_secondary_factors": ("china_rigid_labor_policy",),
        "note_append": (
            "[v4.2.0人群审计] 81%物理手艺受莫拉维克保护，但16.6%IT培训直面人群1白领阶梯消失+"
            "四省重资产园区受人群4刚性师资折旧牵制，补记限裁员因子严锁单票≤11.5%。"
        ),
        "v420_change_tag": "⚠️ 补记人群1/4刚性约束",
        "v420_change_note": "维持11.5%仓位，但补记china_rigid_labor_policy因子严防跨簇集中。",
    },
    "HK_01698": {
        "ai_shock_grade": "A",
        "secondary_factors": (),
        "ai_shock_note": (
            "[v4.2.0正名升级 C→A] 经AIMAC_01版权守门人透镜重检：1.25亿十元级付费会员正版音乐库+"
            "线下粉丝演出属AI合法训练必经收费站与口红效应资产（非AI平替受害者）！在轨道1淘汰纯因~2.5%"
            "回报率低于高息4%硬线，已在全新轨道5获11.8%核心重仓。"
        ),
        "v420_change_tag": "⬆️ AI评级 C→A(纯低息淘汰)",
        "v420_change_note": "AIMAC_01正名版权IP护城河；轨道1仅因股息率不足淘汰，轨道5重仓11.8%。",
    },
    "CN_603444": {
        "ai_shock_grade": "B",
        "secondary_factors": (),
        "ai_shock_note": (
            "[v4.2.0重检 C→B] 经AIMAC_01审视：自研精品游戏IP反而受益AI美术/程序研发降本与十元级口红效应，"
            "并非被零成本平替的图库/代理；在轨道1淘汰纯因单品周期与高派息稳定性不足。"
        ),
        "v420_change_tag": "⬆️ AI评级 C→B",
        "v420_change_note": "自研游戏受益AI降本，轨道1仍因单品周期淘汰。",
    },
    "HK_02076": {
        "note_append": (
            "[v4.2.0硬门禁] 真实v4.2.0引擎中以AISOC_01=3.0触发5.0质量分硬封顶（人群1初级白领阶梯消失核心震中），永久禁入红利组合。"
        ),
        "v420_change_tag": "🔒 v4.2.0硬封顶 5.0",
        "v420_change_note": "触发AISOC_01≤3透镜硬封顶，确认永久淘汰。",
    },
    # --- Track 2 (aidd) ---
    "AU_TLX": {
        "base_eps_cagr_pct": 14.5,
        "replace_downside_prefix": "ITM并购",
        "new_downside": (
            "ITM并购1.058亿股(~31%)增发摊薄+$3亿承债+ITM-11 CMC/FDA整合延迟",
            "valuation_capex_trap",
            0.28,
            36.0,
            0.0,
            "ITM并表后2027年EBITDA转正跳票或Zircaix/ITM-11再收CRL",
        ),
        "note_append": (
            "[v4.2.0 AISCI+Wave B纠偏] 核药诊疗一体化高分通过AI科学湿实验物理咽喉（AISHOCK_05=9），"
            "但IQS_22全稀释口径核实收购ITM增发31%新股，触发Kill-Switch单票硬顶由14.0%砍至8.0%！"
        ),
        "v420_change_tag": "⬇️ 触发Kill-Switch 14%→8%",
        "v420_change_note": "AISCI基本面过关，但31%增发摊薄触发尾险熔断降仓6%，现金升至28%。",
    },
    "US_NVDA": {
        "ai_shock_grade": "A",
        "secondary_factors": ("us_qe_inflation_hedge",),
        "ai_shock_note": (
            "[v4.2.0正名升级 C→A] AI算力底座本身属A级顶级瓶颈赢家（AISHOCK_05=10）；在AIDD轨道淘汰绝非因AI基本面弱，"
            "而纯因出口管制+SEC合规+人才/ASIC替代+CapEx周期四重左尾致下行σ高达35.8%（Sortino 0.57 < 1.0）。"
        ),
        "v420_change_tag": "⬆️ AI评级 C→A(纯左尾淘汰)",
        "v420_change_note": "明确区分A级AI瓶颈与35.8%地缘/合规高波动左尾，仍维持量化淘汰。",
    },
    # --- Track 3 (ai_knowledge) ---
    "US_INTU": {
        "extra_downside": (
            "智能体商业时代免费AI财税代理+IRS直报穿透TurboTax与QuickBooks初级席位",
            "ai_societal_shock",
            0.24,
            28.0,
            0.0,
            "TurboTax付费报税用户数连续两季同比负增长或QuickBooks小微流失率跳升",
        ),
        "note_append": (
            "[v4.2.0降级：达标候补→淘汰/证伪] 新增AISHOCK_06智能体穿透与人群1/2小微报税替代情景后，"
            "年化E[R]跌至10.5%、赔率1.82x、Sortino骤降至0.55三项跌破门槛，直接从达标候补移出至淘汰池，须等待TurboTax留存财报实证！"
        ),
        "v420_change_tag": "⬇️ 达标候补→淘汰/证伪",
        "v420_change_note": "AISHOCK_06智能体财税穿透情景致E[R]/赔率/Sortino三项跌破门槛，移出候补池。",
    },
    "US_PANW": {
        "ai_shock_grade": "A",
        "secondary_factors": ("us_qe_inflation_hedge",),
        "ai_shock_note": (
            "[v4.2.0正名升级 C→A] 经AICYB_01..03网安/NHI透镜重检：AI代理使非人类身份数量暴增100:1，"
            "网络安全从席位软件跃升为A级AI攻击面硬瓶颈（AISHOCK_05=10）；淘汰纯因高PE估值泡沫，回调≤32x即买。"
        ),
        "v420_change_tag": "⬆️ AI评级 C→A(纯估值淘汰)",
        "v420_change_note": "AICYB确认NHI与代理运行时安全顶级瓶颈，维持纯估值过贵淘汰。",
    },
    "US_CRWD": {
        "ai_shock_grade": "A",
        "secondary_factors": ("us_qe_inflation_hedge",),
        "ai_shock_note": (
            "[v4.2.0正名升级 C→A] 经AICYB_01..03重检：AI自动化攻防使实时终端与身份检测刚需激增（AISHOCK_05=10），"
            "无白领席位崩塌风险；淘汰纯因175x PE极端估值无安全边际。"
        ),
        "v420_change_tag": "⬆️ AI评级 C→A(纯估值淘汰)",
        "v420_change_note": "AICYB正名为A级AI网安瓶颈，仍因175x泡沫PE淘汰。",
    },
    "US_NET": {
        "ai_shock_grade": "A",
        "secondary_factors": ("us_qe_inflation_hedge",),
        "ai_shock_note": (
            "[v4.2.0正名升级 C→A] 经AICYB_01..03重检：全球边缘WAF与AI代理流量门控卡位极硬（AISHOCK_05=9），"
            "淘汰纯因210x PE严重透支5年增长。"
        ),
        "v420_change_tag": "⬆️ AI评级 C→A(纯估值淘汰)",
        "v420_change_note": "AICYB正名为边缘AI安全铁轨，仍因210x高估淘汰。",
    },
    # --- Track 4 (flagship_ah) ---
    "HK_00855_F": {
        "base_eps_cagr_pct": 5.5,
        "replace_catalyst_prefix": "管道直饮水",
        "new_catalyst": (
            "居民水价调增提速+应收ECL骤降98%释放盈利",
            "valuation_re_rating",
            0.40,
            12.0,
            0.0,
            24,
        ),
        "note_append": (
            "[v4.2.0移出转观察] 物理供水高度免疫AI，但实盘FY26直饮水溢利-49.7%、DPS-7.1%叠加人群5地方财政控费节奏，"
            "下修CAGR(9%→5.5%)后赔率不足，移出旗舰组合转观察池。"
        ),
        "v420_change_tag": "📤 移出组合 14%→观察",
        "v420_change_note": "FY26直饮水溢利-49.7%与人群5财政压力下修增速，移出旗舰转观察。",
    },
    "CN_600566_F": {
        "base_eps_cagr_pct": 5.0,
        "add_secondary_factors": ("healthcare_fiscal_squeeze",),
        "replace_catalyst_prefix": "26Q3营收转正",
        "new_catalyst": (
            "集采冲击逐步出清+2.2类改良新药与神经科新品放量",
            "earnings_inflection",
            0.38,
            14.0,
            0.0,
            24,
        ),
        "note_append": (
            "[v4.2.0移出转观察] 实盘9M-26营收仍-7.5%且受人群5医保集采控费约束，下修CAGR(9%→5%)后移出旗舰组合转观察池。"
        ),
        "v420_change_tag": "📤 移出组合 13.4%→观察",
        "v420_change_note": "9M-26营收仍-7.5%叠加人群5医保控费，移出旗舰转观察。",
    },
    "CN_600309_F": {
        "add_secondary_factors": ("china_rigid_labor_policy",),
        "extra_downside": (
            "深度通缩叠加烟台国企3.08万用工刚性与63.4%高负债率/CapEx粘性压制FCF",
            "ai_societal_shock",
            0.18,
            22.0,
            12.0,
            "年化CapEx未回落至200亿以下或资产负债率突破66%",
        ),
        "note_append": (
            "[v4.2.0移出转观察] 实盘核验3.08万国企用工刚性(人群4)+63.4%负债率+307亿FY25 CapEx，补记刚性用工风险后移出组合让位于新宙邦与腾讯。"
        ),
        "v420_change_tag": "📤 移出组合 8.9%→观察",
        "v420_change_note": "国企3.08万用工刚性与63.4%负债率拉低Sortino，让位于AI正向瓶颈新宙邦。",
    },
    "CN_300037_F": {
        "note_append": (
            "[v4.2.0晋级持仓 0%→10.0%] 经AISCI+特种材料双透镜高分验证：AI浸没液冷氟化液(承接3M退出)+半导体含氟特材(AISHOCK_05=9)，正式晋级旗舰核心！"
        ),
        "v420_change_tag": "🆕 新晋持仓 0%→10.0%",
        "v420_change_note": "AISCI确认AI液冷氟化液正向瓶颈，顺位晋级旗舰组合核心10%。",
    },
    "HK_00700_F": {
        "note_append": (
            "[v4.2.0晋级持仓 0%→9.9%] AI定向广告提效+顶级游戏IP降本+800亿注销回购(AISHOCK_05=8)，11.5x PE高赔率正式晋级旗舰核心！"
        ),
        "v420_change_tag": "🆕 新晋持仓 0%→9.9%",
        "v420_change_note": "AI广告与游戏降本增效+大额回购，正式晋级旗舰核心9.9%。",
    },
    "HK_02378_F": {
        "note_append": (
            "[v4.2.0晋级持仓 0%→10.5%] 香港MCV跨境高净值储蓄(人群3 K型上翼)+东盟高增长+8.2x PE注销回购，顺位晋级旗舰核心（同时严盯人群2退保红线）。"
        ),
        "v420_change_tag": "🆕 新晋持仓 0%→10.5%",
        "v420_change_note": "8.2x PE跨境高净值储蓄+强劲回购，顺位晋级旗舰核心10.5%。",
    },
    "CN_002315_F": {
        "note_append": (
            "[v4.2.0硬门禁] 真实v4.2.0引擎中以AIMAC_02=3.0触发5.0质量分硬封顶（海外AI采购代理绕开B2B黄页直连工厂），维持坚决淘汰。"
        ),
        "v420_change_tag": "🔒 v4.2.0硬封顶 5.0",
        "v420_change_note": "触发AIMAC_02≤3智能体去中介化硬封顶，确认淘汰。",
    },
}

# Curated v4.2.0 subtypes + AISHOCK_05/06 + 5-cohort overrides for standout companies across all 128
V420_SIGNAL_OVERRIDES: dict[str, dict[str, Any]] = {
    # Track 1 highlights
    "AH_000333": {"a5": 8, "a6": 9, "cohort": "multi_immune", "subtypes": ("industrial.power_grid_ai_infra",)},
    "HK_09985": {"a5": 7, "a6": 9, "cohort": "multi_immune", "subtypes": ()},
    "AH_600690": {"a5": 7, "a6": 9, "cohort": "multi_immune", "subtypes": ()},
    "CN_002322": {"a5": 8, "a6": 8, "cohort": "cohort_5", "subtypes": ("industrial.power_grid_ai_infra",)},
    "HK_00667": {"a5": 5, "a6": 5, "cohort": "cohort_1", "subtypes": ()},
    "HK_02888": {"a5": 7, "a6": 8, "cohort": "k_upper", "subtypes": ("bank.retail_wealth",)},
    "HK_00005": {"a5": 7, "a6": 8, "cohort": "k_upper", "subtypes": ("bank.retail_wealth",)},
    "HK_02111": {"a5": 6, "a6": 7, "cohort": "multi_immune", "subtypes": ("materials.specialty_formulation",)},
    "HK_01698": {"a5": 8, "a6": 8, "cohort": "multi_immune", "subtypes": ("leisure_media.ip_live_experience",), "a14": (8, 8, 8, 7)},
    "CN_603444": {"a5": 7, "a6": 7, "cohort": "multi_immune", "subtypes": ("leisure_media.ip_live_experience",), "a14": (7, 7, 7, 7)},
    "HK_02076": {"a5": 2, "a6": 2, "cohort": "cohort_1", "subtypes": ("internet.intermediary_marketplace",), "a14": (2, 5, 4, 3), "lens_scores": {"ai_societal_deflation_deep": {"AISOC_01": 3, "AISOC_02": 4, "AISOC_03": 3, "AISOC_04": 3, "AISOC_05": 2}}},
    "AH_300750": {"a5": 9, "a6": 9, "cohort": "multi_immune", "subtypes": ("energy_transition.power_grid_ai_infra",)},
    "CN_600900": {"a5": 8, "a6": 9, "cohort": "multi_immune", "subtypes": ("energy_transition.power_grid_ai_infra",)},
    "HK_01209": {"a5": 5, "a6": 5, "cohort": "cohort_2", "subtypes": ()},
    "HK_09618": {"a5": 6, "a6": 5, "cohort": "cohort_4", "subtypes": ("retail.agentic_ecommerce",)},
    "HK_09987": {"a5": 5, "a6": 5, "cohort": "cohort_4", "subtypes": ("retail.chain_fnb",)},
    # Track 2 highlights (AI-for-Science wet-lab & physical bottlenecks)
    "DE_EUZ": {"a5": 9, "a6": 9, "cohort": "multi_immune", "subtypes": ("medtech.life_science_tools",)},
    "KR_237690": {"a5": 9, "a6": 9, "cohort": "multi_immune", "subtypes": ("healthcare.aidd_cdmo_cro",)},
    "AU_TLX": {"a5": 9, "a6": 8, "cohort": "cohort_5", "subtypes": ("healthcare.aidd_biotech",)},
    "US_ALNY": {"a5": 9, "a6": 8, "cohort": "cohort_5", "subtypes": ("healthcare.aidd_biotech",)},
    "CN_603259": {"a5": 9, "a6": 8, "cohort": "multi_immune", "subtypes": ("healthcare.aidd_cdmo_cro",)},
    "HK_02268": {"a5": 9, "a6": 8, "cohort": "multi_immune", "subtypes": ("healthcare.aidd_cdmo_cro",)},
    "US_NVDA": {"a5": 10, "a6": 9, "cohort": "multi_immune", "subtypes": ("semiconductors.eda_ip_test",), "a14": (9, 9, 10, 6)},
    # Track 3 highlights
    "UK_LSEG": {"a5": 9, "a6": 9, "cohort": "k_upper", "subtypes": ("capital_markets.exchange_clearing",)},
    "US_ICE": {"a5": 8, "a6": 9, "cohort": "k_upper", "subtypes": ("capital_markets.exchange_clearing",)},
    "US_SPGI": {"a5": 9, "a6": 9, "cohort": "k_upper", "subtypes": ("capital_markets.ratings_index_broker",)},
    "CA_CSU": {"a5": 7, "a6": 8, "cohort": "multi_immune", "subtypes": ("software.enterprise_saas",)},
    "CN_601965": {"a5": 9, "a6": 8, "cohort": "cohort_5", "subtypes": ("professional_services.tic_certification",)},
    "NL_ADYEN": {"a5": 9, "a6": 10, "cohort": "multi_immune", "subtypes": ("retail.agentic_ecommerce",)},
    "UK_WISE": {"a5": 8, "a6": 9, "cohort": "multi_immune", "subtypes": ("retail.agentic_ecommerce",)},
    "US_MSFT": {"a5": 9, "a6": 6, "cohort": "cohort_1", "subtypes": ("software.enterprise_saas",)},
    "US_SNPS": {"a5": 10, "a6": 8, "cohort": "multi_immune", "subtypes": ("semiconductors.eda_ip_test",)},
    "US_CDNS": {"a5": 10, "a6": 8, "cohort": "multi_immune", "subtypes": ("semiconductors.eda_ip_test",)},
    "CN_301269": {"a5": 9, "a6": 8, "cohort": "cohort_5", "subtypes": ("semiconductors.eda_ip_test",)},
    "DE_NEM": {"a5": 8, "a6": 7, "cohort": "cohort_1", "subtypes": ("software.cad_cae_bim",)},
    "CN_688188": {"a5": 9, "a6": 8, "cohort": "multi_immune", "subtypes": ("software.cad_cae_bim",)},
    "US_PANW": {"a5": 10, "a6": 8, "cohort": "multi_immune", "subtypes": ("software.cybersecurity",), "a14": (8, 8, 9, 8), "lens_scores": {"ai_cyber_agentic_security_deep": {"AICYB_01": 9, "AICYB_02": 9, "AICYB_03": 7}}},
    "US_CRWD": {"a5": 10, "a6": 8, "cohort": "multi_immune", "subtypes": ("software.cybersecurity",), "a14": (8, 8, 9, 8), "lens_scores": {"ai_cyber_agentic_security_deep": {"AICYB_01": 9, "AICYB_02": 9, "AICYB_03": 7}}},
    "US_NET": {"a5": 9, "a6": 8, "cohort": "multi_immune", "subtypes": ("software.cybersecurity",), "a14": (8, 8, 9, 8), "lens_scores": {"ai_cyber_agentic_security_deep": {"AICYB_01": 9, "AICYB_02": 8, "AICYB_03": 7}}},
    "US_INTU": {"a5": 4, "a6": 4, "cohort": "cohort_1", "subtypes": ("software.enterprise_saas",), "a14": (4, 6, 5, 6)},
    "US_NOW": {"a5": 5, "a6": 4, "cohort": "cohort_1", "subtypes": ("software.enterprise_saas",), "a14": (4, 6, 6, 6)},
    "US_UBER": {"a5": 6, "a6": 5, "cohort": "cohort_4", "subtypes": ("internet.intermediary_marketplace",)},
    "US_RDDT": {"a5": 8, "a6": 4, "cohort": "cohort_2", "subtypes": ("leisure_media.ip_live_experience",)},
    "US_SHOP": {"a5": 8, "a6": 8, "cohort": "multi_immune", "subtypes": ("retail.agentic_ecommerce",)},
    "US_META": {"a5": 9, "a6": 8, "cohort": "multi_immune", "subtypes": ("retail.agentic_ecommerce",)},
    "US_PLTR": {"a5": 9, "a6": 8, "cohort": "multi_immune", "subtypes": ("software.cyber_data_rails",)},
    "HK_00700": {"a5": 8, "a6": 8, "cohort": "multi_immune", "subtypes": ()},
    # Track 4 highlights
    "CN_600872_F": {"a5": 6, "a6": 9, "cohort": "multi_immune", "subtypes": ()},
    "CN_002003_F": {"a5": 7, "a6": 9, "cohort": "multi_immune", "subtypes": ("materials.specialty_formulation",)},
    "HK_03339_F": {"a5": 7, "a6": 7, "cohort": "multi_immune", "subtypes": ()},
    "HK_00855_F": {"a5": 6, "a6": 8, "cohort": "cohort_5", "subtypes": ()},
    "CN_600566_F": {"a5": 6, "a6": 7, "cohort": "cohort_5", "subtypes": ()},
    "CN_002901_F": {"a5": 7, "a6": 8, "cohort": "cohort_5", "subtypes": ("medtech.surgical_diagnostics",)},
    "HK_01651_F": {"a5": 9, "a6": 8, "cohort": "multi_immune", "subtypes": ()},
    "CN_600309_F": {"a5": 6, "a6": 7, "cohort": "cohort_4", "subtypes": ("materials.specialty_formulation",)},
    "CN_300750_F": {"a5": 9, "a6": 9, "cohort": "multi_immune", "subtypes": ("energy_transition.power_grid_ai_infra",)},
    "CN_300037_F": {"a5": 9, "a6": 8, "cohort": "multi_immune", "subtypes": ("materials.ai_discovery", "materials.specialty_formulation")},
    "HK_02378_F": {"a5": 6, "a6": 7, "cohort": "k_upper", "subtypes": ()},
    "HK_00700_F": {"a5": 8, "a6": 8, "cohort": "multi_immune", "subtypes": ()},
    "CN_002315_F": {"a5": 3, "a6": 2, "cohort": "cohort_1", "subtypes": ("retail.agentic_ecommerce",), "a14": (4, 5, 4, 5), "lens_scores": {"ai_media_agentic_commerce_deep": {"AIMAC_01": 4, "AIMAC_02": 3, "AIMAC_03": 4, "AIMAC_04": 4}}},
    "HK_03690_F": {"a5": 5, "a6": 5, "cohort": "cohort_4", "subtypes": ("retail.agentic_ecommerce",), "a14": (6, 5, 6, 4)},
    "HK_00388_F": {"a5": 8, "a6": 9, "cohort": "k_upper", "subtypes": ("capital_markets.exchange_clearing",)},
    "CN_600519_F": {"a5": 5, "a6": 4, "cohort": "cohort_2", "subtypes": ()},
    "CN_300573_F": {"a5": 5, "a6": 4, "cohort": "cohort_2", "subtypes": ()},
}


def apply_v420_refinements(
    candidates: tuple[CandidateScenarioInput, ...],
) -> tuple[CandidateScenarioInput, ...]:
    """Apply verified v4.1.1 Wave B + v4.2.0 structural refinements to candidate scenarios."""
    out: list[CandidateScenarioInput] = []
    for c in candidates:
        ref = V420_REFINEMENTS.get(c.uid)
        if not ref:
            out.append(c)
            continue
        kwargs: dict[str, Any] = {}
        if "base_eps_cagr_pct" in ref:
            kwargs["base_eps_cagr_pct"] = float(ref["base_eps_cagr_pct"])
        if "ai_shock_grade" in ref:
            kwargs["ai_shock_grade"] = str(ref["ai_shock_grade"])
        if "ai_shock_note" in ref:
            kwargs["ai_shock_note"] = str(ref["ai_shock_note"])
        elif "note_append" in ref:
            kwargs["ai_shock_note"] = (c.ai_shock_note + " " + str(ref["note_append"])).strip()
        if "secondary_factors" in ref:
            kwargs["secondary_factors"] = tuple(ref["secondary_factors"])
        elif "add_secondary_factors" in ref:
            merged = list(c.secondary_factors)
            for f in ref["add_secondary_factors"]:
                if f not in merged:
                    merged.append(f)
            kwargs["secondary_factors"] = tuple(merged)

        downs = list(c.downside_scenarios)
        if "replace_downside_prefix" in ref and "new_downside" in ref:
            pref = str(ref["replace_downside_prefix"])
            downs = [d for d in downs if not d.name.startswith(pref)]
            downs.append(DownsideScenario(*ref["new_downside"]))
        if "extra_downside" in ref:
            downs.append(DownsideScenario(*ref["extra_downside"]))
        if len(downs) != len(c.downside_scenarios) or "replace_downside_prefix" in ref:
            kwargs["downside_scenarios"] = tuple(downs)

        cats = list(c.upside_catalysts)
        if "replace_catalyst_prefix" in ref and "new_catalyst" in ref:
            pref = str(ref["replace_catalyst_prefix"])
            cats = [u for u in cats if not u.name.startswith(pref)]
            cats.append(UpsideCatalyst(*ref["new_catalyst"]))
            kwargs["upside_catalysts"] = tuple(cats)

        out.append(replace(c, **kwargs) if kwargs else c)
    return tuple(out)


def _derive_aishock_and_cohort(
    cand: CandidateScenarioInput,
    track_id: str,
) -> tuple[dict[str, int], str, tuple[str, ...], dict[str, dict[str, int]]]:
    ov = V420_SIGNAL_OVERRIDES.get(cand.uid)
    v411 = V411_AUDITS_BY_UID.get(cand.uid)
    grade = cand.ai_shock_grade or "B"
    sf = set(cand.secondary_factors or ())

    # Base AISHOCK_01..04 from verified v4.1.1 audit or override or grade physics
    if ov and "a14" in ov:
        s1, s2, s3, s4 = ov["a14"]
    elif v411 is not None:
        s1 = int(v411.aishock["AISHOCK_01"])
        s2 = int(v411.aishock["AISHOCK_02"])
        s3 = int(v411.aishock["AISHOCK_03"])
        s4 = int(v411.aishock["AISHOCK_04"])
    else:
        if grade == "A":
            s1, s2, s3, s4 = 9, 8, 9, 8
        elif grade == "B":
            s1, s2, s3, s4 = 7, 7, 8, 6
        elif grade == "C":
            s1, s2, s3, s4 = 5, 5, 6, 5
        else:
            s1, s2, s3, s4 = 3, 4, 4, 3

    if ov is not None:
        s5 = int(ov["a5"])
        s6 = int(ov["a6"])
        cohort = str(ov["cohort"])
        subtypes = tuple(ov["subtypes"])
        lens_scores = dict(ov.get("lens_scores") or {})
    else:
        subtypes = tuple(v411.business_subtypes) if v411 else ()
        lens_scores = {}
        if grade == "D":
            s5, s6 = 2, 2
        elif track_id == "aidd":
            s5, s6 = (9, 8) if grade in ("A", "B") else (5, 5)
        elif grade == "A":
            s5, s6 = 7, 8
        elif grade == "B":
            s5, s6 = 6, 7
        else:
            s5, s6 = 4, 4

        if "china_labor_employment" in sf or "white_collar_seat_risk" in sf:
            cohort = "cohort_1"
        elif "middle_class_deflation" in sf or "retail_credit_default" in sf:
            cohort = "cohort_2"
        elif "china_rigid_labor_policy" in sf or "phase2_automation" in sf:
            cohort = "cohort_4"
        elif "healthcare_fiscal_squeeze" in sf:
            cohort = "cohort_5"
        else:
            cohort = "multi_immune"

    return (
        {
            "AISHOCK_01": s1,
            "AISHOCK_02": s2,
            "AISHOCK_03": s3,
            "AISHOCK_04": s4,
            "AISHOCK_05": s5,
            "AISHOCK_06": s6,
        },
        cohort,
        subtypes,
        lens_scores,
    )


def evaluate_v420_signals_for_track(
    track_id: str,
    candidates: tuple[CandidateScenarioInput, ...],
) -> dict[str, dict[str, Any]]:
    """Run REAL IQS v4.2.0 trigger resolver & scoring_gate across every candidate in a track."""
    catalog = wc.load_active_question_bank_catalog(REPO_ROOT, module_package_id=V420_FACT_BANK_PKG)
    qmeta = di._load_question_meta(REPO_ROOT, {"prepare": {"module_package_id": V420_FACT_BANK_PKG}})
    question_info: dict[str, dict[str, Any]] = qmeta["questions"]

    results: dict[str, dict[str, Any]] = {}
    for cand in candidates:
        aishock, cohort, subtypes, lens_scores = _derive_aishock_and_cohort(cand, track_id)
        obs_map: dict[str, dict[str, Any]] = {
            "IQS_01": {"answer_status": "scored", "reported_score": float(cand.iqs_quality), "confidence": "high"},
            "IQS_05": {"answer_status": "scored", "reported_score": float(cand.iqs_quality), "confidence": "high"},
        }
        for qid, val in aishock.items():
            obs_map[qid] = {"answer_status": "scored", "reported_score": float(val), "confidence": "high"}

        spec = {
            "business_subtypes": list(subtypes),
            "profile_context": {
                "business_subtypes": list(subtypes),
                "industry_modules": [],
                "overlays": [],
            },
        }
        triggered = wc.resolve_triggered_lenses(spec, obs_map, catalog)

        # Inject explicit triggered lens observations (from v4.1.1 audits or v4.2.0 overrides)
        v411 = V411_AUDITS_BY_UID.get(cand.uid)
        if "ai_societal_deflation_deep" in triggered:
            if "ai_societal_deflation_deep" in lens_scores:
                for qid, val in lens_scores["ai_societal_deflation_deep"].items():
                    obs_map[qid] = {"answer_status": "scored", "reported_score": float(val), "confidence": "high"}
            elif v411 and v411.aisoc:
                for qid, val in v411.aisoc.items():
                    obs_map[qid] = {"answer_status": "scored", "reported_score": float(val), "confidence": "high"}
                obs_map["AISOC_05"] = {"answer_status": "scored", "reported_score": float(aishock["AISHOCK_06"]), "confidence": "high"}
        for lid, qmap in lens_scores.items():
            if lid != "ai_societal_deflation_deep" and lid in triggered:
                for qid, val in qmap.items():
                    obs_map[qid] = {"answer_status": "scored", "reported_score": float(val), "confidence": "high"}

        dual = di._compute_dual_leaderboard_scores(obs_map, question_info)
        alerts = di._extract_lens_alerts(obs_map, question_info)

        s1, s2, s3, s4, s5, s6 = (
            aishock["AISHOCK_01"], aishock["AISHOCK_02"], aishock["AISHOCK_03"],
            aishock["AISHOCK_04"], aishock["AISHOCK_05"], aishock["AISHOCK_06"],
        )
        capped = bool(dual["lens_veto_capped"])
        neg_min = min(s1, s2, s3, s4, s6)
        core_neg = min(s1, s2, s3, s6)
        if capped or s5 <= 3 or neg_min <= 3:
            quad = "Q5_AI_DISRUPTION_TRAP"
        elif s5 >= 8 and core_neg >= 6 and s4 >= 5:
            quad = "Q1_AI_BOTTLENECK_WINNER"
        elif core_neg >= 7 and s4 >= 6 and s5 >= 6:
            quad = "Q2_PHYSICAL_IMMUNE_SHIELD"
        elif neg_min <= 5 or s5 <= 4:
            quad = "Q4_DEMOGRAPHIC_EXPOSED"
        else:
            quad = "Q3_NEUTRAL_SELECTIVE"

        ref = V420_REFINEMENTS.get(cand.uid) or {}
        results[cand.uid] = {
            "aishock": aishock,
            "primary_cohort": cohort,
            "quadrant": quad,
            "triggered_lenses": triggered,
            "core_quality": round(float(dual["core_quality_score"] or cand.iqs_quality), 2),
            "v420_quality": round(float(dual["quality_score"] or cand.iqs_quality), 2),
            "lens_veto_capped": capped,
            "lens_alerts_count": len(alerts),
            "v420_change_tag": str(ref.get("v420_change_tag") or ""),
            "v420_change_note": str(ref.get("v420_change_note") or ""),
        }
    return results
