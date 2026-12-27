"""IQS v4.2.0 Global AI Frontier Ecosystem (Track 5: 40 Curated Global Candidates)
and Curated A+H Forensic Overrides for the 1,194-Stock Scope B Full Rescan.

All Track 5 financials & forward P/E multiples are anchored to 2026-12 verified
reports/guidance (IQS_22 hard valuation discipline). High-multiple great businesses
(e.g. PANW 50x, VRT 45x, Advantest 45x, LYV 100x, ISRG 40x) are scored honestly
so the deterministic buy-side optimizer separates 'core_buy' from 'watch_wait_price'.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from iqs_scan.foundation.buy_side_scenarios import (
    CandidateScenarioInput,
    DownsideScenario,
    SleeveConfig,
    UpsideCatalyst,
)

D = DownsideScenario
U = UpsideCatalyst

TRACK5_CONFIG = SleeveConfig(
    name="轨道 5：全球 AI 跨行业正负冲击全生态组合 (¥100万)",
    risk_free_ann_pct=2.5,
    min_er_ann_pct=12.0,
    min_payoff_ratio=2.0,
    min_sortino=1.0,
    min_effective_yield_pct=0.0,
    max_expected_div_cut_pct=100.0,
    max_severe_tail_pct=65.0,
    max_single_weight=0.15,
    tail_risk_single_cap=0.08,
    max_cluster_weight=0.26,
    min_position_weight=0.05,
    max_positions=10,
    kelly_fraction=0.25,
    max_secondary_factor_caps=(
        ("ai_capex_cycle", 0.36),
        ("us_china_geopolitics", 0.22),
        ("white_collar_seat_risk", 0.16),
    ),
)

TRACK5_STRESS_SHOCKS: tuple[tuple[str, str, dict[str, float]], ...] = (
    (
        "AI 算力 CapEx 阶段冬眠 + 滞胀高利率杀估值",
        "云巨头暂停资本开支增速叠加美债长端利率跳升，高估值算力/电网/设备承压，低PE核电/版权/支付与现金牛网安抗跌",
        {
            "ai_capex_cycle": 26.0,
            "ai_grid_cooling": 24.0,
            "eda_cpo_testing": 24.0,
            "cyber_nhi_security": 16.0,
            "cad_materials_science": 15.0,
            "copyright_live_experience": 10.0,
            "agentic_payments_commerce": 12.0,
            "surgical_defense_physical": 12.0,
            "*": 15.0,
        },
    ),
    (
        "AI 白领大裁员(阶梯消失) + 中美政策分化干预",
        "阶段1：22-48岁白领收缩打击中产可选与商办，欧美QE/UBI托底名义消费/支付/版权，中国逆周期电网与出海隐形冠军受益",
        {
            "white_collar_seat_risk": 22.0,
            "us_qe_inflation_hedge": 7.0,
            "copyright_live_experience": 8.0,
            "agentic_payments_commerce": 9.0,
            "ai_grid_cooling": 10.0,
            "cyber_nhi_security": 8.0,
            "*": 11.0,
        },
    ),
    (
        "中美科技脱钩与关税壁垒全面升级",
        "半导体/光通信/电网设备出口管制与关税加码，纯欧美内需核电/版权/支付免疫，跨境供应链承压",
        {
            "us_china_geopolitics": 28.0,
            "eda_cpo_testing": 22.0,
            "ai_grid_cooling": 14.0,
            "copyright_live_experience": 6.0,
            "cyber_nhi_security": 8.0,
            "*": 12.0,
        },
    ),
)


@dataclass(frozen=True)
class Track5CandidateMeta:
    candidate: CandidateScenarioInput
    sector_pillar: str
    business_subtypes: tuple[str, ...]
    aishock: dict[str, int]  # AISHOCK_01..06
    lens_scores: dict[str, dict[str, int]]  # triggered lens -> qid:score
    primary_cohort: str  # cohort_1..cohort_5 | k_upper | multi_immune
    one_liner: str


def _c(
    uid: str, name: str, ticker: str, market: str, cluster: str, pe: float | None,
    y_pct: float, cagr: float, drift: float, q: float, tier: str,
    downs: tuple[DownsideScenario, ...], ups: tuple[UpsideCatalyst, ...],
    sf: tuple[str, ...], grade: str, note: str,
) -> CandidateScenarioInput:
    return CandidateScenarioInput(
        uid=uid, name=name, ticker=ticker, market=market, sleeve="ai_frontier",
        cluster=cluster, current_pe=pe, after_tax_yield_pct=y_pct,
        base_eps_cagr_pct=cagr, base_multiple_drift_pct=drift, iqs_quality=q,
        stage1_tier=tier, downside_scenarios=downs, upside_catalysts=ups,
        notes=note, secondary_factors=sf, ai_shock_grade=grade, ai_shock_note=note,
    )


TRACK5_CANDIDATES: tuple[Track5CandidateMeta, ...] = (
    # --- 1. Cybersecurity & Non-Human Identity (NHI) ---
    Track5CandidateMeta(
        candidate=_c(
            "US_CHKP", "Check Point Software", "CHKP", "US", "cyber_nhi_security", 15.5,
            5.0, 9.0, 4.0, 8.20, "TIER1_VALUE_CYBER",
            (
                D("云巨头与PANW/CRWD平台化挤压致营收增速跌破4%", "competition_disruption", 0.25, 22.0, 0.0),
                D("以色列地缘冲突升级影响研发与估值折价", "geopolitical_regulatory", 0.18, 20.0, 0.0),
                D("AI安全转型慢于同行致长期市占流失", "competition_disruption", 0.22, 18.0, 0.0),
            ),
            (
                U("AI混合云/边缘安全产品拉动增速重返8%+且15x PE重估至20x", "valuation_re_rating", 0.45, 24.0),
                U("每年$11亿+真FCF持续激进注销回购缩股5%+", "capital_return", 0.60, 12.0),
            ),
            ("us_qe_inflation_hedge",), "A",
            "网安赛道唯一15x Fwd PE真现金牛：$11亿+年FCF持续注销回购，脱离100x泡沫兼具AI安全底盘。",
        ),
        sector_pillar="网络安全与NHI",
        business_subtypes=("software.cybersecurity",),
        aishock={"AISHOCK_01": 8, "AISHOCK_02": 8, "AISHOCK_03": 8, "AISHOCK_04": 8, "AISHOCK_05": 8, "AISHOCK_06": 8},
        lens_scores={"ai_cyber_agentic_security_deep": {"AICYB_01": 7, "AICYB_02": 7, "AICYB_03": 9}},
        primary_cohort="multi_immune",
        one_liner="15.5x Fwd PE + $11亿真FCF回购的稀缺低估网安现金牛。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "US_PANW", "Palo Alto Networks", "PANW", "US", "cyber_nhi_security", 50.0,
            1.5, 17.0, -18.0, 8.85, "TIER1_WAIT_PRICE",
            (
                D("50x Fwd PE在滞胀高利率或增速放缓至15%时剧烈杀估值", "valuation_capex_trap", 0.35, 32.0, 0.0),
                D("平台化免费过渡期压制短期账单与毛利", "competition_disruption", 0.22, 18.0, 0.0),
                D("云巨头原生安全捆绑竞争加剧", "competition_disruption", 0.18, 16.0, 0.0),
            ),
            (
                U("NHI非人类身份与Agent运行时治理引爆NGS ARR超预期", "earnings_inflection", 0.50, 22.0),
            ),
            ("us_qe_inflation_hedge",), "A",
            "基本面满分（FY26营收$120亿/FCF $43亿），纯因50x Fwd PE留作回调击球池。",
        ),
        sector_pillar="网络安全与NHI",
        business_subtypes=("software.cybersecurity",),
        aishock={"AISHOCK_01": 8, "AISHOCK_02": 8, "AISHOCK_03": 9, "AISHOCK_04": 8, "AISHOCK_05": 10, "AISHOCK_06": 8},
        lens_scores={"ai_cyber_agentic_security_deep": {"AICYB_01": 9, "AICYB_02": 9, "AICYB_03": 6}},
        primary_cohort="multi_immune",
        one_liner="全球网安平台化绝对龙头，等估值回调至≤32x PE重仓介入。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "US_FTNT", "Fortinet", "FTNT", "US", "cyber_nhi_security", 42.0,
            2.0, 14.0, -14.0, 8.60, "TIER1_WAIT_PRICE",
            (
                D("防火墙硬件换机周期见顶叠加42x PE杀估值", "valuation_capex_trap", 0.32, 28.0, 0.0),
                D("SASE云安全转型遭PANW/Zscaler夹击", "competition_disruption", 0.22, 20.0, 0.0),
            ),
            (
                U("ASIC专用安全芯片+统一OS驱动30%+真FCF持续回购", "earnings_inflection", 0.45, 18.0),
            ),
            ("us_qe_inflation_hedge",), "A",
            "自研ASIC芯片+高毛利($24亿FCF)极硬，42x Fwd PE赔率略紧列观察待价。",
        ),
        sector_pillar="网络安全与NHI",
        business_subtypes=("software.cybersecurity",),
        aishock={"AISHOCK_01": 8, "AISHOCK_02": 8, "AISHOCK_03": 9, "AISHOCK_04": 8, "AISHOCK_05": 9, "AISHOCK_06": 8},
        lens_scores={"ai_cyber_agentic_security_deep": {"AICYB_01": 8, "AICYB_02": 8, "AICYB_03": 7}},
        primary_cohort="multi_immune",
        one_liner="自研安全ASIC+80%毛利现金机器，等30x以下击球。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "CN_688561", "奇安信", "688561.SH", "CN", "cyber_nhi_security", None,
            0.0, 2.0, 0.0, 4.80, "TRAP_CYBER_LABOR",
            (
                D("重人工项目定制与政企高应收持续吞噬现金流并致亏损", "ai_societal_shock", 0.45, 38.0, 0.0),
                D("地方财政收紧压缩传统合规安全采购", "macro_cycle_demand", 0.35, 25.0, 0.0),
            ),
            (U("政企信创预算阶段性回暖", "macro_cycle_demand", 0.25, 15.0),),
            ("china_rigid_labor_policy",), "D",
            "反面标尺：重人工定制项目制网安，无法享受AI云订阅杠杆，触发AICYB_03≤3硬封顶。",
        ),
        sector_pillar="网络安全与NHI",
        business_subtypes=("software.cybersecurity",),
        aishock={"AISHOCK_01": 4, "AISHOCK_02": 4, "AISHOCK_03": 4, "AISHOCK_04": 3, "AISHOCK_05": 4, "AISHOCK_06": 4},
        lens_scores={"ai_cyber_agentic_security_deep": {"AICYB_01": 4, "AICYB_02": 3, "AICYB_03": 2}, "ai_societal_deflation_deep": {"AISOC_01": 3, "AISOC_02": 2, "AISOC_03": 2, "AISOC_04": 3, "AISOC_05": 3}},
        primary_cohort="cohort_5",
        one_liner="重人工项目制网安反面镜：缺订阅真FCF，触发5.0硬封顶。",
    ),

    # --- 2. Power Grid, Nuclear Baseload & Liquid Cooling ---
    Track5CandidateMeta(
        candidate=_c(
            "US_VST", "Vistra Corp", "VST", "US", "ai_grid_cooling", 14.5,
            2.5, 15.0, 6.0, 8.25, "TIER1_POWER_CORE",
            (
                D("美国电价监管干预或天然气价格大跌压低边际电价", "geopolitical_regulatory", 0.25, 24.0, 0.0),
                D("AI数据中心并网节奏低于预期压制容量电价拍卖", "valuation_capex_trap", 0.22, 22.0, 0.0),
                D("核电机组非计划停机或高杠杆利率波动", "operational_risk", 0.15, 20.0, 0.0),
            ),
            (
                U("PJM容量电价锁至2029+与云巨头再签20年核电PPA重估至19x", "earnings_inflection", 0.55, 26.0),
                U("强FCF驱动持续大额回购注销缩股", "capital_return", 0.50, 12.0),
            ),
            ("ai_capex_cycle", "us_qe_inflation_hedge"), "A",
            "手握美国核电+气电稀缺基荷资产(FY26 TTM $205亿+19.7%)，仅14.5x Fwd PE直吃AI电力物理短缺！",
        ),
        sector_pillar="电力电网与液冷",
        business_subtypes=("energy_transition.power_grid_ai_infra",),
        aishock={"AISHOCK_01": 10, "AISHOCK_02": 9, "AISHOCK_03": 10, "AISHOCK_04": 8, "AISHOCK_05": 10, "AISHOCK_06": 9},
        lens_scores={"power_grid_ai_infra_deep": {"PWRGRID_01": 9, "PWRGRID_02": 9, "PWRGRID_03": 8}},
        primary_cohort="multi_immune",
        one_liner="14.5x Fwd PE稀缺美国核电/气电基荷霸主，AI能源终极咽喉。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "CN_002028", "思源电气", "002028.SZ", "CN", "ai_grid_cooling", 23.0,
            1.5, 19.0, 0.0, 8.55, "TIER1_GRID_CORE",
            (
                D("欧美电网设备贸易关税壁垒限制高压开关出口增速", "geopolitical_regulatory", 0.24, 24.0, 0.0),
                D("铜/取向硅钢暴涨挤压设备交付毛利率", "macro_cycle_demand", 0.22, 16.0, 0.0),
                D("海外电网资本开支周期阶段回落", "valuation_capex_trap", 0.20, 20.0, 0.0),
            ),
            (
                U("海外高压开关/变压器订单与44.1亿合同负债(+48%)持续超预期兑现", "earnings_inflection", 0.55, 24.0),
                U("全球电网设备稀缺性驱动23x PE向欧美同行30x折中修复", "valuation_re_rating", 0.40, 18.0),
            ),
            ("ai_capex_cycle", "us_china_geopolitics", "us_qe_inflation_hedge"), "A",
            "民营高压电网设备出海绝对龙头：FY25营收+39%、9M-26+28.5%、合同负债+48%，估值仅GEV一半。",
        ),
        sector_pillar="电力电网与液冷",
        business_subtypes=("industrial.power_grid_ai_infra",),
        aishock={"AISHOCK_01": 9, "AISHOCK_02": 8, "AISHOCK_03": 9, "AISHOCK_04": 8, "AISHOCK_05": 9, "AISHOCK_06": 8},
        lens_scores={"power_grid_ai_infra_deep": {"PWRGRID_01": 9, "PWRGRID_02": 9, "PWRGRID_03": 8}},
        primary_cohort="multi_immune",
        one_liner="23x PE的民营全球电网设备瓶颈赢家（合同负债+48%）。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "US_GEV", "GE Vernova", "GEV", "US", "ai_grid_cooling", 35.0,
            0.5, 20.0, -16.0, 8.70, "TIER1_WAIT_PRICE",
            (
                D("35x Fwd PE在AI电荒叙事降温时回撤杀估值", "valuation_capex_trap", 0.30, 28.0, 0.0),
                D("海上风电遗留亏损订单再度拖累利润", "operational_risk", 0.20, 18.0, 0.0),
            ),
            (
                U("$1,970亿天量积压订单+燃气轮机提价释放超预期OPM", "earnings_inflection", 0.55, 22.0),
            ),
            ("ai_capex_cycle", "us_qe_inflation_hedge"), "A",
            "$1,970亿积压订单的燃气轮机与电网之王，仅35x PE赔率略逊于Vistra与思源电气。",
        ),
        sector_pillar="电力电网与液冷",
        business_subtypes=("energy_transition.power_grid_ai_infra",),
        aishock={"AISHOCK_01": 9, "AISHOCK_02": 8, "AISHOCK_03": 9, "AISHOCK_04": 8, "AISHOCK_05": 10, "AISHOCK_06": 8},
        lens_scores={"power_grid_ai_infra_deep": {"PWRGRID_01": 10, "PWRGRID_02": 9, "PWRGRID_03": 8}},
        primary_cohort="multi_immune",
        one_liner="$1,970亿天量Backlog燃气轮机/电网寡头，回调至≤26x即买。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "US_VRT", "Vertiv", "VRT", "US", "ai_grid_cooling", 44.0,
            0.2, 22.0, -18.0, 8.65, "TIER1_WAIT_PRICE",
            (
                D("AI服务器CapEx放缓叠加44x Fwd PE引发戴维斯双杀", "valuation_capex_trap", 0.35, 36.0, 0.0),
                D("云巨头液冷CDU自研/二供引入压低毛利", "competition_disruption", 0.22, 20.0, 0.0),
            ),
            (
                U("GB300/Rubin全液冷渗透引爆FY26 $140亿营收与递延收入", "earnings_inflection", 0.50, 22.0),
            ),
            ("ai_capex_cycle", "us_qe_inflation_hedge"), "A",
            "芯片级直接液冷绝对物理霸主(FY26指引$140亿)，但44x Fwd PE已透支2年高增，列观察待价。",
        ),
        sector_pillar="电力电网与液冷",
        business_subtypes=("industrial.power_grid_ai_infra",),
        aishock={"AISHOCK_01": 9, "AISHOCK_02": 8, "AISHOCK_03": 9, "AISHOCK_04": 8, "AISHOCK_05": 10, "AISHOCK_06": 8},
        lens_scores={"power_grid_ai_infra_deep": {"PWRGRID_01": 9, "PWRGRID_02": 9, "PWRGRID_03": 7}},
        primary_cohort="multi_immune",
        one_liner="AI液冷热管理全球龙头，纯因44x高估等回调击球。",
    ),

    # --- 3. Semiconductor EDA, Advanced Packaging & CPO/ATE Testing ---
    Track5CandidateMeta(
        candidate=_c(
            "HK_00522", "ASMPT", "00522.HK", "HK", "eda_cpo_testing", 14.5,
            2.8, 18.0, 4.0, 8.15, "TIER1_CPO_CORE",
            (
                D("传统SMT贴片设备周期波动拖累综合毛利率", "macro_cycle_demand", 0.28, 22.0, 0.0),
                D("中美半导体设备出口管制收紧影响中国大陆客户交付", "geopolitical_regulatory", 0.22, 26.0, 0.0),
                D("HBM TCB键合面临韩/日设备对手竞争", "competition_disruption", 0.20, 18.0, 0.0),
            ),
            (
                U("TCB先进封装+800G/1.6T光通信与CPO订单破$11亿驱动估值由14.5x向22x重估", "earnings_inflection", 0.55, 28.0),
                U("剥离/优化传统SMT业务聚焦纯AI先进封装估值重塑", "valuation_re_rating", 0.35, 18.0),
            ),
            ("ai_capex_cycle", "us_china_geopolitics", "us_qe_inflation_hedge"), "A",
            "全市场最便宜的AI先进封装(TCB)+800G/1.6T光通信/CPO卡位龙头：订单破$11亿、季度营收+48%，Fwd PE仅14.5x（Advantest的三分之一）！",
        ),
        sector_pillar="EDA/先进封装与CPO测试",
        business_subtypes=("semiconductors.eda_ip_test", "semiconductors.equipment"),
        aishock={"AISHOCK_01": 9, "AISHOCK_02": 8, "AISHOCK_03": 9, "AISHOCK_04": 8, "AISHOCK_05": 9, "AISHOCK_06": 8},
        lens_scores={"ai_science_eda_simulation_deep": {"AISCI_01": 9, "AISCI_02": 9, "AISCI_03": 8}},
        primary_cohort="multi_immune",
        one_liner="14.5x Fwd PE卡位HBM TCB键合与CPO硅光封装，订单破$11亿！",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "TW_2360", "致茂电子(Chroma ATE)", "2360.TW", "US", "eda_cpo_testing", 26.0,
            2.0, 22.0, -4.0, 8.55, "TIER1_CPO_CORE",
            (
                D("AI服务器与CPO光电联测资本开支阶段性消化", "valuation_capex_trap", 0.28, 28.0, 0.0),
                D("台海地缘政治左尾与供应链集中风险", "geopolitical_regulatory", 0.16, 35.0, 0.0),
                D("Advantest/Teradyne切入系统级测试(SLT)分流", "competition_disruption", 0.20, 18.0, 0.0),
            ),
            (
                U("Bernstein点名CPO光电热联测+AI电源测试26年营收翻倍(+120%)直通2027", "earnings_inflection", 0.55, 26.0),
            ),
            ("ai_capex_cycle", "us_china_geopolitics", "us_qe_inflation_hedge"), "A",
            "Bernstein首推CPO光电联测与AI服务器电源测试隐形冠军，26年累计营收暴增+120%，地缘尾险锁8%硬顶。",
        ),
        sector_pillar="EDA/先进封装与CPO测试",
        business_subtypes=("semiconductors.eda_ip_test",),
        aishock={"AISHOCK_01": 9, "AISHOCK_02": 8, "AISHOCK_03": 9, "AISHOCK_04": 7, "AISHOCK_05": 10, "AISHOCK_06": 8},
        lens_scores={"ai_science_eda_simulation_deep": {"AISCI_01": 9, "AISCI_02": 10, "AISCI_03": 9}},
        primary_cohort="multi_immune",
        one_liner="CPO光电热联测+SLT系统级测试绝对赢家，26年营收+120%。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "JP_6857", "爱德万测试(Advantest)", "6857.T", "US", "eda_cpo_testing", 45.0,
            0.8, 18.0, -18.0, 8.90, "TIER1_WAIT_PRICE",
            (
                D("45x Fwd PE+14.4x PS高基数叠加半导体测试周期回调", "valuation_capex_trap", 0.35, 34.0, 0.0),
                D("Teradyne二供切入主要XPU大客户分流70%高份额", "competition_disruption", 0.22, 18.0, 0.0),
            ),
            (
                U("SoC+HBM+CPO多域测试机垄断延续驱动FY26营收迈向$90亿", "earnings_inflection", 0.50, 20.0),
            ),
            ("ai_capex_cycle", "us_qe_inflation_hedge"), "A",
            "全球70%高端AI芯片测试机垄断王，纯因45x PE/14.4x PS过贵列观察待价。",
        ),
        sector_pillar="EDA/先进封装与CPO测试",
        business_subtypes=("semiconductors.eda_ip_test",),
        aishock={"AISHOCK_01": 9, "AISHOCK_02": 8, "AISHOCK_03": 9, "AISHOCK_04": 8, "AISHOCK_05": 10, "AISHOCK_06": 8},
        lens_scores={"ai_science_eda_simulation_deep": {"AISCI_01": 10, "AISCI_02": 10, "AISCI_03": 9}},
        primary_cohort="multi_immune",
        one_liner="AI芯片/HBM测试70%份额霸主，等估值回落至≤28x介入。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "US_TER", "Teradyne", "TER", "US", "eda_cpo_testing", 44.0,
            0.4, 17.0, -16.0, 8.35, "TIER1_WAIT_PRICE",
            (
                D("44x Fwd PE在AI测试占比达70%后遇CapEx减速剧烈回撤", "valuation_capex_trap", 0.35, 32.0, 0.0),
                D("工业协作机器人板块周期疲软拖累估值", "macro_cycle_demand", 0.22, 16.0, 0.0),
            ),
            (U("拿下Google/ASIC二供突破推动26年营收冲向$60亿", "earnings_inflection", 0.45, 20.0),),
            ("ai_capex_cycle", "us_qe_inflation_hedge"), "A",
            "AI测试二供放量极快(+70-104%单季增速)，但44x Fwd PE已充分定价。",
        ),
        sector_pillar="EDA/先进封装与CPO测试",
        business_subtypes=("semiconductors.eda_ip_test",),
        aishock={"AISHOCK_01": 9, "AISHOCK_02": 8, "AISHOCK_03": 9, "AISHOCK_04": 8, "AISHOCK_05": 9, "AISHOCK_06": 8},
        lens_scores={"ai_science_eda_simulation_deep": {"AISCI_01": 9, "AISCI_02": 9, "AISCI_03": 8}},
        primary_cohort="multi_immune",
        one_liner="AI测试二供高速突破，44x Fwd PE暂列观察。",
    ),

    # --- 4. 3D CAD / Physical Simulation, AI Materials, Precision Ag & Subsurface ---
    Track5CandidateMeta(
        candidate=_c(
            "FR_DSY", "达索系统(Dassault Systèmes)", "DSY.PA", "US", "cad_materials_science", 17.0,
            1.4, 10.5, 10.0, 8.50, "TIER1_CAD_CORE",
            (
                D("欧洲汽车与工业制造资本开支疲软压制短期云订阅增速", "macro_cycle_demand", 0.28, 18.0, 0.0),
                D("生成式3D工具压缩低端SOLIDWORKS常规绘图席位", "competition_disruption", 0.20, 18.0, 0.0),
                D("生命科学Medidata板块复苏慢于预期", "segment_drag", 0.20, 15.0, 0.0),
            ),
            (
                U("17x历史底部PE叠加3DEXPERIENCE物理孪生+工业AI加速重估至24x", "valuation_re_rating", 0.50, 26.0),
                U("€15亿稳定年FCF+€44亿高粘性ARR支撑稳健复利", "earnings_inflection", 0.50, 14.0),
            ),
            ("us_qe_inflation_hedge",), "A",
            "全球航空航天/汽车/精密制造物理级3D CAD+CAE数字孪生霸主，€15亿真FCF跌至17x多年估值冰点！",
        ),
        sector_pillar="3D仿真/新材料/AI科学",
        business_subtypes=("software.cad_cae_bim",),
        aishock={"AISHOCK_01": 7, "AISHOCK_02": 8, "AISHOCK_03": 9, "AISHOCK_04": 8, "AISHOCK_05": 8, "AISHOCK_06": 8},
        lens_scores={"ai_science_eda_simulation_deep": {"AISCI_01": 9, "AISCI_02": 8, "AISCI_03": 8}},
        primary_cohort="multi_immune",
        one_liner="17x Fwd PE历史冰点的工业物理数字孪生霸主（€15亿真FCF）。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "CN_300037_T5", "新宙邦", "300037.SZ", "CN", "cad_materials_science", 18.5,
            1.9, 17.0, 0.0, 8.35, "TIER1_MAT_CORE",
            (
                D("电解液板块价格战出清慢于预期拖累短期综合盈利", "macro_cycle_demand", 0.28, 22.0, 0.0),
                D("欧美半导体与电池供应链地缘壁垒影响海外放量", "geopolitical_regulatory", 0.20, 22.0, 0.0),
                D("高端含氟冷却液新竞争者扩产压低超额毛利", "competition_disruption", 0.18, 18.0, 0.0),
            ),
            (
                U("承接3M退出全球空白：AI浸没式氟化液+半导体氟化工放量驱动业绩重估", "earnings_inflection", 0.55, 26.0),
                U("锂电电解液周期触底反转形成双引擎共振", "macro_cycle_demand", 0.45, 18.0),
            ),
            ("ai_capex_cycle", "us_china_geopolitics", "us_qe_inflation_hedge"), "A",
            "AI液冷含氟冷却液+半导体氟化学品国产绝对卡位（承接3M退出），特种配方材料+AI科学验证双高分。",
        ),
        sector_pillar="3D仿真/新材料/AI科学",
        business_subtypes=("materials.ai_discovery", "materials.specialty_formulation"),
        aishock={"AISHOCK_01": 9, "AISHOCK_02": 8, "AISHOCK_03": 9, "AISHOCK_04": 8, "AISHOCK_05": 9, "AISHOCK_06": 8},
        lens_scores={"ai_science_eda_simulation_deep": {"AISCI_01": 9, "AISCI_02": 8, "AISCI_03": 8}},
        primary_cohort="multi_immune",
        one_liner="18.5x PE卡位AI浸没液冷氟化液+半导体特材（承接3M退出）。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "US_SLB", "SLB (斯伦贝谢)", "SLB", "US", "cad_materials_science", 17.0,
            4.5, 9.5, 4.0, 8.15, "TIER1_SUBSURFACE_CORE",
            (
                D("国际原油跌破$55压制海上与中东油气资本开支", "macro_cycle_demand", 0.28, 24.0, 10.0),
                D("ChampionX整合慢于预期或地缘制裁影响中东交付", "geopolitical_regulatory", 0.18, 18.0, 0.0),
            ),
            (
                U("欧美QE滞胀推升油气与AI数据中心热能/深海勘探需求+每年$40亿+股东回报", "macro_cycle_demand", 0.50, 22.0),
                U("AI地下地震成像与自主钻井数字软件(Delfi)高毛利放量重估", "earnings_inflection", 0.45, 16.0),
            ),
            ("us_qe_inflation_hedge",), "A",
            "全球油服与AI地下地震成像/自主钻井霸主：17x Fwd PE + $40亿+年FCF回报，天然对冲欧美QE油价通胀。",
        ),
        sector_pillar="3D仿真/新材料/AI科学",
        business_subtypes=("resources.ai_subsurface_energy",),
        aishock={"AISHOCK_01": 9, "AISHOCK_02": 9, "AISHOCK_03": 9, "AISHOCK_04": 8, "AISHOCK_05": 8, "AISHOCK_06": 8},
        lens_scores={"ai_science_eda_simulation_deep": {"AISCI_01": 8, "AISCI_02": 8, "AISCI_03": 8}},
        primary_cohort="multi_immune",
        one_liner="17x PE + $40亿股东回报的AI地下勘探与抗QE油价通胀龙头。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "US_DE", "John Deere (迪尔)", "DE", "US", "cad_materials_science", 35.0,
            2.2, 10.0, -10.0, 8.55, "TIER1_WAIT_PRICE",
            (
                D("大农机周期底部拖长叠加35x低谷高PE估值回撤", "macro_cycle_demand", 0.30, 24.0, 0.0),
                D("农产品价格低迷延迟农户升级See & Spray精准AI农机", "macro_cycle_demand", 0.25, 18.0, 0.0),
            ),
            (U("2027农机上行周期+精准AI喷洒订阅放量释放盈利弹性", "macro_cycle_demand", 0.50, 22.0),),
            ("us_qe_inflation_hedge",), "A",
            "精准AI农业与无人农机绝对霸主(See & Spray)，但35x PE已提前计价27年复苏，列观察待价。",
        ),
        sector_pillar="3D仿真/新材料/AI科学",
        business_subtypes=("agriculture.precision_ai_breeding",),
        aishock={"AISHOCK_01": 9, "AISHOCK_02": 9, "AISHOCK_03": 10, "AISHOCK_04": 8, "AISHOCK_05": 8, "AISHOCK_06": 9},
        lens_scores={"ai_science_eda_simulation_deep": {"AISCI_01": 9, "AISCI_02": 8, "AISCI_03": 9}},
        primary_cohort="multi_immune",
        one_liner="精准AI农业绝对霸主，35x周期底部估值已贵，等回调。",
    ),

    # --- 5. Copyright IP, Live Scarcity & Creative Media ---
    Track5CandidateMeta(
        candidate=_c(
            "NL_UMG", "环球音乐(Universal Music)", "UMG.AS", "US", "copyright_live_experience", 16.5,
            3.0, 11.0, 8.0, 8.55, "TIER1_IP_CORE",
            (
                D("流媒体平台提价放缓或AI生成曲库分流泛娱乐背景音乐时长", "competition_disruption", 0.24, 20.0, 0.0),
                D("高价曲库并购导致短期FCF转化波动与债务上升", "capital_allocation", 0.22, 16.0, 0.0),
                D("顶级艺人续约分成比例抬升挤压毛利", "operational_risk", 0.18, 14.0, 0.0),
            ),
            (
                U("Streaming 2.0提价+AI合规训练版权授权收费站确立，16.5x重估至22x", "valuation_re_rating", 0.55, 24.0),
                U("超级粉丝(Superfan)高客单订阅与欧美QE名义提价兑现", "earnings_inflection", 0.45, 16.0),
            ),
            ("us_qe_inflation_hedge",), "A",
            "全球最大不可替代音乐版权库(Q2-26营收+10.5%)：AI训练合法版权守门人+Streaming 2.0提价，Fwd PE仅16.5x！",
        ),
        sector_pillar="版权IP与稀缺线下体验",
        business_subtypes=("leisure_media.ip_live_experience",),
        aishock={"AISHOCK_01": 8, "AISHOCK_02": 8, "AISHOCK_03": 8, "AISHOCK_04": 8, "AISHOCK_05": 9, "AISHOCK_06": 9},
        lens_scores={"ai_media_agentic_commerce_deep": {"AIMAC_01": 9, "AIMAC_02": 8, "AIMAC_03": 9, "AIMAC_04": 8}},
        primary_cohort="k_upper",
        one_liner="16.5x Fwd PE全球音乐版权守门人（Q2-26+10.5%），AI合法训练必经收费站！",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "HK_01698", "腾讯音乐-SW", "01698.HK", "HK", "copyright_live_experience", 15.0,
            2.5, 13.5, 4.0, 8.30, "TIER1_IP_CORE",
            (
                D("汽水音乐等字节系低价流量竞争压制SVIP提价节奏", "competition_disruption", 0.26, 22.0, 0.0),
                D("中国无UBI偏通缩环境下社交娱乐直播继续萎缩", "macro_cycle_demand", 0.22, 16.0, 0.0),
                D("版权采买续约成本周期性抬升", "operational_risk", 0.18, 14.0, 0.0),
            ),
            (
                U("1.25亿+付费会员叠加SVIP与线下粉丝演唱会高毛利放量驱动15x重估至20x", "earnings_inflection", 0.55, 24.0),
                U("强劲净现金流支撑持续股票回购与分红提升", "capital_return", 0.50, 12.0),
            ),
            (), "A",
            "中国正版音乐版权订阅+粉丝经济绝对龙头(1.25亿付费会员、TTM $50亿)，十元月费完美契合口红效应，15x PE赔率优异。",
        ),
        sector_pillar="版权IP与稀缺线下体验",
        business_subtypes=("leisure_media.ip_live_experience",),
        aishock={"AISHOCK_01": 8, "AISHOCK_02": 8, "AISHOCK_03": 8, "AISHOCK_04": 7, "AISHOCK_05": 8, "AISHOCK_06": 8},
        lens_scores={"ai_media_agentic_commerce_deep": {"AIMAC_01": 8, "AIMAC_02": 8, "AIMAC_03": 8, "AIMAC_04": 8}},
        primary_cohort="multi_immune",
        one_liner="15x PE的1.25亿会员音乐版权+线下粉丝经济现金牛。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "US_LYV", "Live Nation", "LYV", "US", "copyright_live_experience", 95.0,
            0.0, 14.0, -25.0, 8.20, "TIER1_WAIT_PRICE",
            (
                D("美国司法部反垄断分拆Ticketmaster诉讼与巨额和解赔偿($4.5亿+计提)", "geopolitical_regulatory", 0.35, 35.0, 0.0),
                D("极低GAAP净利率(1-2%)叠加高估值在消费降温时剧烈杀倍数", "valuation_capex_trap", 0.30, 30.0, 0.0),
            ),
            (U("全球稀缺演唱会需求爆发推动TTM营收破$280亿", "earnings_inflection", 0.55, 20.0),),
            ("us_qe_inflation_hedge",), "A",
            "线下稀缺现场体验逻辑100分，但面临DOJ反垄断诉讼+$4.5亿计提+极低GAAP利润率，买方估值严格淘汰进观察池。",
        ),
        sector_pillar="版权IP与稀缺线下体验",
        business_subtypes=("leisure_media.ip_live_experience",),
        aishock={"AISHOCK_01": 8, "AISHOCK_02": 8, "AISHOCK_03": 10, "AISHOCK_04": 6, "AISHOCK_05": 9, "AISHOCK_06": 9},
        lens_scores={"ai_media_agentic_commerce_deep": {"AIMAC_01": 10, "AIMAC_02": 8, "AIMAC_03": 8, "AIMAC_04": 9}},
        primary_cohort="k_upper",
        one_liner="线下演唱会垄断王，因DOJ反垄断与超高PE列观察待价。",
    ),
    # Media & Creative RED Contrasts
    Track5CandidateMeta(
        candidate=_c(
            "US_SSTK", "Shutterstock", "SSTK", "US", "copyright_live_experience", 12.0,
            3.0, -6.0, -10.0, 4.50, "TRAP_GENAI_GLUT",
            (
                D("零边际成本生成式图像/视频持续摧毁核心图库订阅基本盘", "ai_societal_shock", 0.65, 45.0, 50.0),
                D("与Getty合并面临反垄断阻滞与高债务整合风险", "geopolitical_regulatory", 0.30, 28.0, 20.0),
            ),
            (U("向AI厂商打包授权历史图库数据获得一次性现金流", "earnings_inflection", 0.30, 15.0),),
            ("white_collar_seat_risk",), "D",
            "经典反面镜：零边际成本GenAI供给爆炸直接摧毁商用图库，触发AIMAC_01=1硬封顶5.0。",
        ),
        sector_pillar="版权IP与稀缺线下体验",
        business_subtypes=("leisure_media.ad_agency_stock",),
        aishock={"AISHOCK_01": 3, "AISHOCK_02": 4, "AISHOCK_03": 2, "AISHOCK_04": 4, "AISHOCK_05": 1, "AISHOCK_06": 3},
        lens_scores={"ai_media_agentic_commerce_deep": {"AIMAC_01": 1, "AIMAC_02": 3, "AIMAC_03": 2, "AIMAC_04": 3}, "ai_societal_deflation_deep": {"AISOC_01": 2, "AISOC_02": 3, "AISOC_03": 4, "AISOC_04": 3, "AISOC_05": 3}},
        primary_cohort="cohort_1",
        one_liner="零边际成本GenAI摧毁图库经典陷阱（触发5.0硬封顶）。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "US_WPP", "WPP", "WPP", "US", "copyright_live_experience", 9.0,
            4.0, -4.0, -8.0, 4.70, "TRAP_AD_AGENCY",
            (
                D("品牌方改用Meta/Google原生AI投放与内部生成创意永久削减4A工时代理费", "ai_societal_shock", 0.60, 40.0, 45.0),
                D("高人力占比叠加持续裁员重组侵蚀现金流与分红", "macro_cycle_demand", 0.35, 25.0, 30.0),
            ),
            (U("低估值私有化或局部大客户回流", "valuation_re_rating", 0.20, 18.0),),
            ("white_collar_seat_risk",), "D",
            "传统4A广告代理反面镜：9x表观低PE实为AI工时替代融冰块，触发AIMAC_01=2硬封顶。",
        ),
        sector_pillar="版权IP与稀缺线下体验",
        business_subtypes=("leisure_media.ad_agency_stock",),
        aishock={"AISHOCK_01": 2, "AISHOCK_02": 4, "AISHOCK_03": 3, "AISHOCK_04": 3, "AISHOCK_05": 2, "AISHOCK_06": 3},
        lens_scores={"ai_media_agentic_commerce_deep": {"AIMAC_01": 2, "AIMAC_02": 2, "AIMAC_03": 3, "AIMAC_04": 3}, "ai_societal_deflation_deep": {"AISOC_01": 2, "AISOC_02": 3, "AISOC_03": 3, "AISOC_04": 3, "AISOC_05": 3}},
        primary_cohort="cohort_2",
        one_liner="4A广告代理低PE融冰块（触发5.0硬封顶）。",
    ),

    # --- 6. Agentic Commerce, Payments & Fulfillment ---
    Track5CandidateMeta(
        candidate=_c(
            "US_AMZN", "Amazon", "AMZN", "US", "agentic_payments_commerce", 23.0,
            0.0, 18.0, 2.0, 9.00, "TIER1_AGENTIC_CORE",
            (
                D("巨额AI算力与AWS数据中心CapEx在短期压制自由现金流转化", "valuation_capex_trap", 0.32, 22.0, 0.0),
                D("外部通用AI入口(ChatGPT/Gemini)争夺部分高毛利零售站内广告", "competition_disruption", 0.22, 18.0, 0.0),
                D("欧美反垄断与AI暴利税政策干预", "geopolitical_regulatory", 0.18, 16.0, 0.0),
            ),
            (
                U("AWS增速飙升至39%+北美仓储机器人降本推动营业利润率突破15%", "earnings_inflection", 0.55, 24.0),
                U("智能体商业爆发期，AI代理最信赖亚马逊极速物理履约与库存确定性", "valuation_re_rating", 0.45, 16.0),
            ),
            ("ai_capex_cycle", "us_qe_inflation_hedge"), "A",
            "AWS(+39%)+北美物理履约机器人化双皇冠：23x Fwd PE、14%创纪录OPM，智能体商业物理终点最大赢家。",
        ),
        sector_pillar="智能体商业与支付履约",
        business_subtypes=("retail.agentic_ecommerce",),
        aishock={"AISHOCK_01": 8, "AISHOCK_02": 9, "AISHOCK_03": 9, "AISHOCK_04": 8, "AISHOCK_05": 9, "AISHOCK_06": 10},
        lens_scores={"ai_media_agentic_commerce_deep": {"AIMAC_01": 8, "AIMAC_02": 10, "AIMAC_03": 9, "AIMAC_04": 9}},
        primary_cohort="multi_immune",
        one_liner="23x Fwd PE垄断AWS(+39%)与智能体商业物理履约终点。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "US_V", "Visa", "V", "US", "agentic_payments_commerce", 29.0,
            3.3, 12.0, -4.0, 9.20, "TIER1_PAYMENT_CORE",
            (
                D("美国信用卡刷卡费反垄断立法(CCCA)与稳定币通道长周期分流", "geopolitical_regulatory", 0.24, 20.0, 0.0),
                D("全球消费衰退压低跨境旅游与名义支付额增速", "macro_cycle_demand", 0.20, 16.0, 0.0),
            ),
            (
                U("AI智能体商业引爆微支付/反欺诈代币化增值服务+$205亿年回购缩股", "earnings_inflection", 0.55, 18.0),
                U("欧美QE/UBI通胀天然抬升名义刷卡额实现无痛通胀收税", "macro_cycle_demand", 0.50, 12.0),
            ),
            ("us_qe_inflation_hedge",), "A",
            "FY26营收$459亿(+14.8%)、FCF $220亿、回购$205亿、50%+净利率，智能体商业绝对信任与安全托管铁轨。",
        ),
        sector_pillar="智能体商业与支付履约",
        business_subtypes=("retail.agentic_ecommerce",),
        aishock={"AISHOCK_01": 8, "AISHOCK_02": 9, "AISHOCK_03": 9, "AISHOCK_04": 8, "AISHOCK_05": 9, "AISHOCK_06": 10},
        lens_scores={"ai_media_agentic_commerce_deep": {"AIMAC_01": 8, "AIMAC_02": 10, "AIMAC_03": 10, "AIMAC_04": 9}},
        primary_cohort="multi_immune",
        one_liner="50%+净利率+$205亿回购的智能体商业全球可信支付铁轨。",
    ),

    # --- 7. Physical Surgical Robotics, Defense & Structural Contrast Traps ---
    Track5CandidateMeta(
        candidate=_c(
            "US_ISRG", "Intuitive Surgical", "ISRG", "US", "surgical_defense_physical", 40.0,
            0.5, 16.0, -14.0, 9.10, "TIER1_WAIT_PRICE",
            (
                D("40x Fwd PE叠加美敦力/强生多平台手术机器人竞争致倍数压缩", "valuation_capex_trap", 0.30, 26.0, 0.0),
                D("医院资本开支与医保支付控费放缓装机斜率", "geopolitical_regulatory", 0.20, 18.0, 0.0),
            ),
            (
                U("da Vinci 5全面放量+高值耗材装机年金推动TTM营收迈向$120亿", "earnings_inflection", 0.55, 22.0),
            ),
            ("healthcare_fiscal_squeeze", "us_qe_inflation_hedge"), "A",
            "莫拉维克物理手术终极皇冠(da Vinci 5爆发、TTM $116亿)，纯因40x Fwd PE偏贵暂列观察待价。",
        ),
        sector_pillar="手术机器人与物理执行",
        business_subtypes=("medtech.surgical_diagnostics",),
        aishock={"AISHOCK_01": 10, "AISHOCK_02": 9, "AISHOCK_03": 10, "AISHOCK_04": 7, "AISHOCK_05": 9, "AISHOCK_06": 9},
        lens_scores={"ai_science_eda_simulation_deep": {"AISCI_01": 10, "AISCI_02": 9, "AISCI_03": 9}},
        primary_cohort="cohort_5",
        one_liner="莫拉维克物理手术终极霸主，回调至≤30x Fwd PE即买。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "US_SLG", "SL Green Realty", "SLG", "US", "office_bpo_traps", 25.0,
            3.5, -3.0, -10.0, 4.30, "TRAP_OFFICE_REIT",
            (
                D("白领缩编与远程办公致曼哈顿写字楼空置率与再融资利息持续施压", "ai_societal_shock", 0.50, 38.0, 40.0),
                D("滞胀高利率推高商办资本化率引发净资产减值", "macro_cycle_demand", 0.35, 30.0, 30.0),
            ),
            (U("美联储大幅降息缓解利息压力", "macro_cycle_demand", 0.30, 18.0),),
            ("white_collar_seat_risk",), "D",
            "人群1/2白领缩编冲击传统商办REIT反面镜。",
        ),
        sector_pillar="商办REIT与BPO/外包排雷对照",
        business_subtypes=("property_owner.office_reit",),
        aishock={"AISHOCK_01": 2, "AISHOCK_02": 4, "AISHOCK_03": 4, "AISHOCK_04": 3, "AISHOCK_05": 3, "AISHOCK_06": 2},
        lens_scores={"ai_media_agentic_commerce_deep": {"AIMAC_01": 4, "AIMAC_02": 3, "AIMAC_03": 3, "AIMAC_04": 2}, "ai_societal_deflation_deep": {"AISOC_01": 3, "AISOC_02": 2, "AISOC_03": 3, "AISOC_04": 2, "AISOC_05": 2}},
        primary_cohort="cohort_1",
        one_liner="初级白领缩编冲击传统商办REIT反面镜（触发5.0硬封顶）。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "US_EVER", "EverQuote", "EVER", "US", "office_bpo_traps", 22.0,
            0.0, 4.0, -12.0, 4.60, "TRAP_INS_BROKER",
            (
                D("AI智能体一键比价与险企直连绕开标准化个人险比价导流中介", "ai_societal_shock", 0.55, 42.0, 0.0),
                D("车险周期波动导致险企广告导流预算骤降", "macro_cycle_demand", 0.35, 28.0, 0.0),
            ),
            (U("险企阶段性恢复线上买量拉动短季业绩", "macro_cycle_demand", 0.30, 18.0),),
            ("ai_disintermediation",), "D",
            "智能体商业直接穿透标准化保险经纪/比价中介反面镜（AIMAC_02=1硬封顶）。",
        ),
        sector_pillar="商办REIT与BPO/外包排雷对照",
        business_subtypes=("insurer.broker_agency",),
        aishock={"AISHOCK_01": 4, "AISHOCK_02": 4, "AISHOCK_03": 3, "AISHOCK_04": 4, "AISHOCK_05": 2, "AISHOCK_06": 1},
        lens_scores={"ai_media_agentic_commerce_deep": {"AIMAC_01": 3, "AIMAC_02": 1, "AIMAC_03": 2, "AIMAC_04": 3}, "ai_societal_deflation_deep": {"AISOC_01": 3, "AISOC_02": 3, "AISOC_03": 4, "AISOC_04": 3, "AISOC_05": 3}},
        primary_cohort="cohort_2",
        one_liner="智能体穿透保险比价中介反面镜（触发5.0硬封顶）。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "HK_00354", "中软国际", "00354.HK", "HK", "office_bpo_traps", 13.0,
            1.5, 1.0, -6.0, 4.80, "TRAP_IT_BODYSHOP",
            (
                D("AI编程代理压缩大客户按人天IT软件外包预算与毛利率", "ai_societal_shock", 0.55, 38.0, 30.0),
                D("中国大型外包团队面临稳就业人工刚性与应收回款放缓", "macro_cycle_demand", 0.35, 24.0, 20.0),
            ),
            (U("鸿蒙与大模型集成外包带来阶段性项目订单", "earnings_inflection", 0.30, 15.0),),
            ("white_collar_seat_risk", "china_rigid_labor_policy"), "D",
            "IT人天外包反面镜：AI编程代理直接削减初级码农人头，触发AISOC/AIMAC硬封顶。",
        ),
        sector_pillar="商办REIT与BPO/外包排雷对照",
        business_subtypes=("professional_services.consulting_bpo_staffing",),
        aishock={"AISHOCK_01": 2, "AISHOCK_02": 4, "AISHOCK_03": 3, "AISHOCK_04": 2, "AISHOCK_05": 2, "AISHOCK_06": 3},
        lens_scores={"ai_media_agentic_commerce_deep": {"AIMAC_01": 2, "AIMAC_02": 3, "AIMAC_03": 2, "AIMAC_04": 3}, "ai_societal_deflation_deep": {"AISOC_01": 2, "AISOC_02": 3, "AISOC_03": 2, "AISOC_04": 2, "AISOC_05": 2}},
        primary_cohort="cohort_1",
        one_liner="按人天IT软件外包遭AI编程压缩反面镜（触发5.0硬封顶）。",
    ),
    Track5CandidateMeta(
        candidate=_c(
            "HK_00020", "商汤-W", "00020.HK", "HK", "office_bpo_traps", None,
            0.0, 3.0, -15.0, 4.40, "TRAP_AI_SHELL",
            (
                D("重算力CapEx+连年巨亏+频繁折价配股摊薄无自造血闭环", "valuation_capex_trap", 0.60, 45.0, 0.0),
                D("基础大模型开源平权压缩独立AI软件毛利", "competition_disruption", 0.45, 35.0, 0.0),
            ),
            (U("生成式AI政企订单放量阶段提振市场情绪", "earnings_inflection", 0.25, 20.0),),
            ("ai_capex_cycle",), "D",
            "伪AI自造血反面镜：大算力投入+持续亏损稀释，验证AI概念≠AI真赢家。",
        ),
        sector_pillar="商办REIT与BPO/外包排雷对照",
        business_subtypes=("software.vertical_ai_app",),
        aishock={"AISHOCK_01": 4, "AISHOCK_02": 4, "AISHOCK_03": 3, "AISHOCK_04": 2, "AISHOCK_05": 3, "AISHOCK_06": 3},
        lens_scores={"ai_media_agentic_commerce_deep": {"AIMAC_01": 3, "AIMAC_02": 3, "AIMAC_03": 2, "AIMAC_04": 3}, "ai_societal_deflation_deep": {"AISOC_01": 3, "AISOC_02": 2, "AISOC_03": 3, "AISOC_04": 3, "AISOC_05": 3}},
        primary_cohort="cohort_5",
        one_liner="烧钱增发摊薄AI模型壳反面镜（触发5.0硬封顶）。",
    ),
)

# High-precision company-level overrides inside the 1,194-stock A+H Scope B universe
# Keys match normalized ticker strings from ranked_1194.json (e.g. "002028", "00522", "688012")
AH_1194_CURATED_OVERRIDES: dict[str, dict[str, Any]] = {
    # Positive AI bottlenecks in A+H
    "002028": {"aishock": [9, 8, 9, 8, 9, 8], "cohort": "multi_immune", "subtypes": ["industrial.power_grid_ai_infra"], "note": "民营高压电网开关/变压器出海龙头，卡位全球电网与AI供电2-4年认证咽喉"},
    "600406": {"aishock": [9, 8, 9, 6, 9, 8], "cohort": "cohort_5", "subtypes": ["industrial.power_grid_ai_infra"], "note": "国电南瑞：国家电网二次调度/柔直绝对垄断，逆周期电网基建受益（微察国企节奏）"},
    "300037": {"aishock": [9, 8, 9, 8, 9, 8], "cohort": "multi_immune", "subtypes": ["materials.ai_discovery", "materials.specialty_formulation"], "note": "新宙邦：半导体含氟特材+AI浸没液冷氟化液承接3M退出空白"},
    "688012": {"aishock": [9, 8, 9, 8, 9, 8], "cohort": "multi_immune", "subtypes": ["semiconductors.equipment"], "note": "中微公司：高端介质/导体刻蚀设备，AI先进制程物理咽喉"},
    "002371": {"aishock": [9, 8, 9, 7, 9, 8], "cohort": "multi_immune", "subtypes": ["semiconductors.equipment"], "note": "北方华创：国产半导体平台型WFE龙头，直吃AI芯片先进制程国产化"},
    "688188": {"aishock": [9, 8, 9, 8, 9, 8], "cohort": "multi_immune", "subtypes": ["software.cad_cae_bim"], "note": "柏楚电子：激光切割运动控制+AI免示教焊接，阶段2工业自动化卖铲子"},
    "00522": {"aishock": [9, 8, 9, 8, 9, 8], "cohort": "multi_immune", "subtypes": ["semiconductors.eda_ip_test", "semiconductors.equipment"], "note": "ASMPT：HBM TCB先进封装+800G/1.6T光通信与CPO设备14.5x PE稀缺咽喉"},
    "01651": {"aishock": [9, 8, 10, 8, 9, 8], "cohort": "multi_immune", "subtypes": [], "note": "津上机床中国：AI液冷快接头+人形机器人行星滚柱丝杠精密母机卖铲子"},
    "300750": {"aishock": [9, 8, 9, 8, 9, 9], "cohort": "multi_immune", "subtypes": ["energy_transition.power_grid_ai_infra"], "note": "宁德时代：全球AI数据中心电网级储能与电动化绝对霸主"},
    "000333": {"aishock": [9, 8, 9, 8, 8, 9], "cohort": "multi_immune", "subtypes": ["industrial.power_grid_ai_infra"], "note": "美的集团：灯塔自动化出海白电+库卡机器人+楼宇AIDC液冷"},
    "601965": {"aishock": [9, 8, 9, 6, 9, 8], "cohort": "cohort_5", "subtypes": ["professional_services.tic_certification"], "note": "中国汽研：L2/L3智驾碰撞与法定强检物理收费站"},
    "002322": {"aishock": [9, 8, 8, 9, 8, 8], "cohort": "cohort_5", "subtypes": ["industrial.power_grid_ai_infra"], "note": "理工能科：电网造价软件标准垄断，逆周期电网基建反周期现金牛"},
    "00700": {"aishock": [7, 7, 8, 5, 8, 8], "cohort": "multi_immune", "subtypes": [], "note": "腾讯控股：国民社交生态+AI定向广告+海外游戏百亿美元+800亿注销回购"},
    "09999": {"aishock": [8, 8, 8, 7, 8, 8], "cohort": "multi_immune", "subtypes": ["leisure_media.ip_live_experience"], "note": "网易：顶级自研游戏IP+AI研发降本+低客单口红效应"},
    "01698": {"aishock": [8, 8, 8, 7, 8, 8], "cohort": "multi_immune", "subtypes": ["leisure_media.ip_live_experience"], "note": "腾讯音乐：1.25亿正版音乐付费会员+粉丝现场演出稀缺变现"},
    "09899": {"aishock": [8, 8, 8, 7, 8, 8], "cohort": "multi_immune", "subtypes": ["leisure_media.ip_live_experience"], "note": "网易云音乐：高粘性年轻社群正版音乐订阅+净现金"},
    "300308": {"aishock": [9, 8, 8, 7, 8, 8], "cohort": "multi_immune", "subtypes": ["semiconductors.eda_ip_test"], "note": "中际旭创：全球800G/1.6T光模块绝对龙头，短期大受益AI互联，中期须紧盯CPO利润池迁移"},
    "300502": {"aishock": [9, 8, 8, 7, 8, 8], "cohort": "multi_immune", "subtypes": ["semiconductors.eda_ip_test"], "note": "新易盛：高速光模块高毛利赢家，中期同样须追踪NPO/CPO演进"},
    "002463": {"aishock": [9, 8, 8, 8, 8, 8], "cohort": "multi_immune", "subtypes": [], "note": "沪电股份：AI服务器高速高层数PCB核心物理瓶颈供应商"},
    "601138": {"aishock": [9, 8, 8, 7, 8, 8], "cohort": "multi_immune", "subtypes": [], "note": "工业富联：全球AI服务器机柜与液冷制造核心组装龙头（注意大客户集中与低毛利）"},
    "601899": {"aishock": [10, 9, 9, 8, 9, 9], "cohort": "multi_immune", "subtypes": ["resources.ai_subsurface_energy"], "note": "紫金矿业：全球铜金超级矿业霸主，直吃AI电网铜需求+欧美QE通胀对冲"},
    "02888": {"aishock": [5, 7, 7, 7, 7, 8], "cohort": "k_upper", "subtypes": ["bank.retail_wealth"], "note": "渣打集团：跨境富裕财富管理+38%吃K型上翼与QE流动性，免税回购极强"},
    "09985": {"aishock": [9, 9, 8, 8, 7, 9], "cohort": "multi_immune", "subtypes": [], "note": "卫龙美味：十元级口红效应刚需+高自动化食品产线+高派息"},
    "00270": {"aishock": [10, 9, 10, 8, 7, 9], "cohort": "multi_immune", "subtypes": [], "note": "粤海投资：香港80%淡水物理特许垄断，终极AI与通缩防空洞"},
    "600900": {"aishock": [10, 9, 10, 8, 8, 9], "cohort": "multi_immune", "subtypes": ["energy_transition.power_grid_ai_infra"], "note": "长江电力：全球最大梯级水电物理垄断，AI电力需求与通缩期终极永续现金牛"},
    "00388": {"aishock": [7, 8, 9, 8, 8, 9], "cohort": "k_upper", "subtypes": ["capital_markets.exchange_clearing"], "note": "香港交易所：唯一跨境证券清算垄断，受益全球QE与K型资本市场活跃"},
    "300012": {"aishock": [9, 8, 9, 7, 8, 8], "cohort": "multi_immune", "subtypes": ["professional_services.tic_certification"], "note": "华测检测：综合物理检验检测法定签字壁垒，免疫AI幻觉替代"},
    "600660": {"aishock": [9, 8, 9, 8, 8, 9], "cohort": "multi_immune", "subtypes": [], "note": "福耀玻璃(A)：全球汽玻霸主+美国本土产线+自动化灯塔工厂，吃欧美QE托底"},
    "03606": {"aishock": [9, 8, 9, 8, 8, 9], "cohort": "multi_immune", "subtypes": [], "note": "福耀玻璃(H)：全球汽玻霸主+美国本土产线+自动化灯塔工厂，吃欧美QE托底"},
    "688690": {"aishock": [9, 8, 9, 7, 9, 8], "cohort": "multi_immune", "subtypes": ["materials.bio_consumables_excipients"], "note": "纳微科技：生物药纯化色谱填料微球卡脖子卖水人，AIDD放量正向乘数"},
    "002901": {"aishock": [9, 8, 9, 6, 7, 8], "cohort": "cohort_5", "subtypes": ["medtech.surgical_diagnostics"], "note": "大博医疗：骨科创伤/脊柱刚需外科植入物龙头（集采已出清并出海），非自费医美"},
    "600563": {"aishock": [9, 8, 9, 8, 8, 8], "cohort": "multi_immune", "subtypes": ["energy_transition.power_grid_ai_infra"], "note": "法拉电子：全球薄膜电容绝对龙头，新能源车+AI电源+电网储能核心元器件"},
    "603259": {"aishock": [8, 8, 9, 5, 9, 8], "cohort": "multi_immune", "subtypes": ["healthcare.aidd_cdmo_cro"], "note": "药明康德：AIDD湿实验/小分子多肽制造咽喉，核心风险仅在地缘BIOSECURE"},
    "02268": {"aishock": [9, 8, 9, 5, 9, 8], "cohort": "multi_immune", "subtypes": ["healthcare.aidd_cdmo_cro"], "note": "药明合联：全球ADC偶联药一体化CDMO物理瓶颈"},
    "301269": {"aishock": [8, 8, 9, 7, 9, 8], "cohort": "cohort_5", "subtypes": ["semiconductors.eda_ip_test"], "note": "华大九天：国产模拟/平板EDA铁轨，业务极硬唯估值偏贵"},
    "300394": {"aishock": [9, 8, 9, 8, 9, 8], "cohort": "multi_immune", "subtypes": ["semiconductors.eda_ip_test"], "note": "天孚通信：全球高速光引擎与无源光学器件核心瓶颈供应商"},
    "688498": {"aishock": [9, 8, 9, 7, 9, 8], "cohort": "multi_immune", "subtypes": ["semiconductors.eda_ip_test"], "note": "源杰科技：高速光模块激光器芯片稀缺国产突破，直吃AI光互联瓶颈"},
    "300811": {"aishock": [9, 8, 9, 8, 9, 8], "cohort": "multi_immune", "subtypes": ["materials.specialty_formulation"], "note": "铂科新材：GPU VRM芯片电感核心软磁材料物理瓶颈供应商"},
    "002409": {"aishock": [9, 8, 9, 7, 9, 8], "cohort": "multi_immune", "subtypes": ["materials.specialty_formulation"], "note": "雅克科技：HBM/先进制程前驱体与电子特气核心材料卡位"},
    "002222": {"aishock": [9, 8, 9, 8, 9, 8], "cohort": "multi_immune", "subtypes": ["materials.specialty_formulation"], "note": "福晶科技：全球非线性光学与激光晶体绝对龙头，光通信/激光核心咽喉"},
    "688536": {"aishock": [8, 7, 8, 6, 6, 7], "cohort": "multi_immune", "subtypes": [], "note": "思瑞浦：国产模拟芯片受成熟制程内卷压制，非核心AI算力瓶颈"},
    "605111": {"aishock": [8, 7, 8, 6, 6, 7], "cohort": "multi_immune", "subtypes": [], "note": "新洁能：功率MOSFET偏周期制造与价格竞争，AI算力拉动属间接"},
    "01209": {"aishock": [6, 5, 7, 6, 5, 5], "cohort": "cohort_2", "subtypes": [], "note": "华润万象生活：高端重奢商场运营+住宅物管，受中产消费分化牵制，非纯写字楼REIT"},
    "00016": {"aishock": [5, 5, 6, 6, 5, 4], "cohort": "cohort_2", "subtypes": [], "note": "新鸿基地产：香港多元龙头（住宅+商场+新意网IDC+写字楼），商办承压但有IDC与低杠杆缓冲"},
    "01972": {"aishock": [4, 4, 6, 6, 4, 4], "cohort": "cohort_1", "subtypes": ["property_owner.office_reit"], "note": "太古地产：香港核心写字楼面临白领缩编空置压力，内地高端太古里提供部分缓冲"},
    "00014": {"aishock": [3, 4, 5, 5, 4, 3], "cohort": "cohort_1", "subtypes": ["property_owner.office_reit"], "note": "希慎兴业：香港铜锣湾商办与零售重仓，直接暴露于人群1/2白领缩编与写字楼空置"},
    "02618": {"aishock": [7, 6, 7, 4, 6, 6], "cohort": "cohort_4", "subtypes": [], "note": "京东物流：实体仓储物流受莫拉维克物理保护且受益自动化，唯须紧盯快递员全员社保刚性"},
    "01928": {"aishock": [7, 6, 8, 7, 7, 7], "cohort": "k_upper", "subtypes": ["leisure_media.ip_live_experience"], "note": "金沙中国：澳门稀缺线下综合度假村体验，抗AI生成替代，受高端客流周期波动"},
    "00027": {"aishock": [7, 6, 8, 7, 7, 7], "cohort": "k_upper", "subtypes": ["leisure_media.ip_live_experience"], "note": "银河娱乐：澳门稀缺线下综合体验与净现金底盘，受益K型上翼旅游消费"},
    # Explicit AI Disruption / Demographic Cohort Shock Exposures in A+H
    "02076": {"aishock": [2, 5, 4, 3, 2, 2], "cohort": "cohort_1", "subtypes": ["internet.intermediary_marketplace"], "note": "BOSS直聘：58%白领岗位直面AI缩编+限裁员冻招，人群1核心震中"},
    "06100": {"aishock": [2, 4, 3, 3, 2, 2], "cohort": "cohort_1", "subtypes": ["internet.intermediary_marketplace"], "note": "同道猎聘：中高端白领招聘直接命中人群1/2阶梯消失与扁平化"},
    "300058": {"aishock": [3, 4, 3, 4, 2, 2], "cohort": "cohort_2", "subtypes": ["leisure_media.ad_agency_stock"], "note": "蓝色光标：低毛利营销广告代理，面临大平台原生AI投放跳过中介"},
    "000681": {"aishock": [3, 4, 2, 4, 2, 3], "cohort": "cohort_1", "subtypes": ["leisure_media.ad_agency_stock"], "note": "视觉中国：商用图库直接承受零边际成本GenAI绘图供给大爆炸"},
    "301236": {"aishock": [2, 4, 3, 2, 2, 3], "cohort": "cohort_1", "subtypes": ["professional_services.consulting_bpo_staffing"], "note": "软通动力：超8万人按人天IT软件外包直面AI编程代理削减人头"},
    "00354": {"aishock": [2, 4, 3, 2, 2, 3], "cohort": "cohort_1", "subtypes": ["professional_services.consulting_bpo_staffing"], "note": "中软国际：IT人天外包商业模式暴露于AI代码自动化与限裁员刚性"},
    "688561": {"aishock": [4, 4, 4, 3, 4, 4], "cohort": "cohort_5", "subtypes": ["software.cybersecurity"], "note": "奇安信：重人工定制项目制网安，缺云订阅杠杆与真FCF"},
    "600588": {"aishock": [3, 4, 4, 3, 3, 3], "cohort": "cohort_1", "subtypes": ["software.enterprise_saas"], "note": "用友网络：重实施人力定制ERP+大亏损，面临AI代码平权与席位通缩"},
    "002410": {"aishock": [3, 4, 4, 4, 3, 3], "cohort": "cohort_1", "subtypes": ["software.cad_cae_bim"], "note": "广联达：地产建筑席位收缩叠加AI绘图平权双重挤压"},
    "02013": {"aishock": [3, 4, 3, 3, 2, 2], "cohort": "cohort_2", "subtypes": ["software.enterprise_saas"], "note": "微盟集团：薄壳营销SaaS+广告代理，遭大模型与平台原生工具绕开"},
    "00909": {"aishock": [3, 3, 4, 3, 2, 2], "cohort": "cohort_1", "subtypes": ["software.enterprise_saas"], "note": "明源云：单一地产行业席位软件面临结构性萎缩"},
    "00020": {"aishock": [4, 4, 3, 2, 3, 3], "cohort": "cohort_5", "subtypes": ["software.vertical_ai_app"], "note": "商汤-W：高算力CapEx连年巨亏+配股稀释，无自造血闭环"},
    "09880": {"aishock": [5, 4, 4, 2, 3, 4], "cohort": "multi_immune", "subtypes": [], "note": "优必选：人形机器人整机烧钱配股阶段，缺盈利护城河"},
    "03690": {"aishock": [6, 5, 6, 4, 5, 5], "cohort": "cohort_4", "subtypes": ["retail.agentic_ecommerce"], "note": "美团：数百万骑手生态处中国强制全员社保/反算法监管政策核心（人群4显性暴露，非AI平替清零）"},
    "09618": {"aishock": [6, 6, 7, 4, 6, 5], "cohort": "cohort_4", "subtypes": ["retail.agentic_ecommerce"], "note": "京东集团：实体履约护城河较稳，但庞大自营员工基数受中国稳就业/全员社保刚性牵制"},
    "01997": {"aishock": [3, 3, 4, 4, 4, 2], "cohort": "cohort_2", "subtypes": ["property_owner.office_reit"], "note": "九龙仓置业：香港中高端商铺与写字楼受白领收缩与中产降级双压"},
    "00667": {"aishock": [5, 6, 5, 5, 5, 6], "cohort": "cohort_1", "subtypes": [], "note": "中国东方教育：81%物理手艺稳健，16.6%IT停滞+四省园区固定用工折旧刚性"},
    "002027": {"aishock": [4, 5, 6, 6, 4, 4], "cohort": "cohort_2", "subtypes": ["leisure_media.ad_agency_stock"], "note": "分众传媒：梯媒广告偏顺中产/白领写字楼景气+增发10.6%买新潮摊薄"},
    "01833": {"aishock": [4, 4, 2, 4, 2, 2], "cohort": "cohort_2", "subtypes": [], "note": "平安好医生：轻问诊极易被免费通用大模型替代"},
    "06993": {"aishock": [5, 3, 4, 4, 3, 2], "cohort": "cohort_2", "subtypes": [], "note": "蓝月亮：高营销费用日化品牌在价格透明化与智能体比价下毛利承压"},
    "002607": {"aishock": [2, 3, 3, 2, 2, 2], "cohort": "cohort_1", "subtypes": ["professional_services.consulting_bpo_staffing"], "note": "中公教育：人群1白领考培高退费杠杆坍塌"},
}
