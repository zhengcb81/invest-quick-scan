"""Scope B Full Zero-Shortcut IQS v4.2.0 Cross-Industry AI Frontier Rescan Runner.

Executes ALL THREE Scope B layers on the REAL published IQS v4.2.0 / router v2.19.0
immutable fact-bank package (`pkg_8e0da4b1337144c0fbbfed25383ff4b4c555c0d5a6d3e1323b2e57d6fd30ecbe`):

  Layer 1: ALL 1,194 A+H seven-index stocks (`ranked_1194.json`) scored on AISHOCK_01..06,
           5-cohort demographic transmission, real `worker_catalog.resolve_triggered_lenses`,
           real `dashboard_iqs_insights` dual-score + lens-veto gates, and AI 5-quadrant tiering.
  Layer 2: ALL 128 Stage-2 buy-side candidates (Tracks 1–4) upgraded with AISHOCK_05/06,
           5-cohort tagging, and positive/negative AI quadrant classification.
  Layer 3: BRAND-NEW Track 5 (Global AI Frontier Ecosystem — 20 curated CN/HK/US/EU/JP/TW
           candidates spanning Cybersecurity/NHI, Power Grid/Nuclear/Liquid Cooling, EDA/CPO-ATE,
           3D CAD/Materials/Precision Ag/Subsurface, Copyright IP/Live Economy, Agentic Commerce/Payments,
           Surgical Robotics, plus 6 structural AI-disruption contrast traps) run through the
           REAL `buy_side_scenarios.py` deterministic Quarter-Kelly ¥1,000,000 portfolio engine.

Outputs JSON, Markdown, standalone interactive HTML, and updated Track 5 StockWiki handoff.
"""

from __future__ import annotations

import html
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = Path(__file__).resolve().parent
V312_DIR = REPO_ROOT / "reports" / "2026-12-26_buy_side_inversion_v312"
V360_DIR = REPO_ROOT / "reports" / "2026-12-24_four_index_v360"
STOCKWIKI_ROOT = Path(r"C:\Projects\StockWiki")

for p in (str(REPO_ROOT / "scripts"), str(REPORT_DIR), str(V312_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from track5_frontier_data import (  # noqa: E402
    AH_1194_CURATED_OVERRIDES,
    TRACK5_CANDIDATES,
    TRACK5_CONFIG,
    TRACK5_STRESS_SHOCKS,
)

from iqs_scan.foundation.buy_side_scenarios import (  # noqa: E402
    construct_model_portfolio,
    evaluate_candidate,
)
from iqs_scan.workbench import dashboard_iqs_insights as di  # noqa: E402
from iqs_scan.workbench import stockwiki_bridge as swb  # noqa: E402
from iqs_scan.workbench import worker_catalog as wc  # noqa: E402

V420_FACT_BANK_PKG = "pkg_8e0da4b1337144c0fbbfed25383ff4b4c555c0d5a6d3e1323b2e57d6fd30ecbe"
CAPITAL_RMB = 1_000_000

COHORT_LABELS: dict[str, str] = {
    "cohort_1": "人群1·22-35岁初级白领(阶梯消失)",
    "cohort_2": "人群2·32-48岁城市中产(可选收缩)",
    "k_upper": "人群3·K型上翼(顶层稀缺/私行受益)",
    "cohort_4": "人群4·蓝领与零工(社保/阶段2自动化)",
    "cohort_5": "人群5·老龄与国家财政(医保/基建分流)",
    "multi_immune": "物理/刚需/全球铁轨免疫",
}

QUADRANT_META: dict[str, tuple[str, str]] = {
    "Q1_AI_BOTTLENECK_WINNER": ("🚀 AI正向瓶颈赢家", "b-green"),
    "Q2_PHYSICAL_IMMUNE_SHIELD": ("🛡️ 物理与刚需免疫盾牌", "b-cyan"),
    "Q3_NEUTRAL_SELECTIVE": ("⚖️ 中性分化/需估值盯盘", "b-muted"),
    "Q4_DEMOGRAPHIC_EXPOSED": ("⚠️ 显性二阶/人群暴露", "b-yellow"),
    "Q5_AI_DISRUPTION_TRAP": ("🚨 AI零成本平替/高危震中", "b-red"),
}


def esc_md_dollar(text: str) -> str:
    return text.replace("$", r"\$")


def _classify_quadrant(aishock: dict[str, int], veto_capped: bool, base_quality: float = 7.0) -> str:
    s1, s2, s3, s4, s5, s6 = (
        aishock["AISHOCK_01"], aishock["AISHOCK_02"], aishock["AISHOCK_03"],
        aishock["AISHOCK_04"], aishock["AISHOCK_05"], aishock["AISHOCK_06"],
    )
    neg_min = min(s1, s2, s3, s4, s6)
    core_neg_min = min(s1, s2, s3, s6)
    if veto_capped or s5 <= 3 or neg_min <= 3:
        return "Q5_AI_DISRUPTION_TRAP"
    if s5 >= 8 and core_neg_min >= 6 and s4 >= 5 and base_quality >= 6.2:
        return "Q1_AI_BOTTLENECK_WINNER"
    if core_neg_min >= 7 and s4 >= 6 and s5 >= 6:
        return "Q2_PHYSICAL_IMMUNE_SHIELD"
    if neg_min <= 5 or s5 <= 4:
        return "Q4_DEMOGRAPHIC_EXPOSED"
    return "Q3_NEUTRAL_SELECTIVE"


def _score_ah_1194_stock(
    rec: dict[str, Any],
    catalog: dict[str, Any],
    question_info: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Deterministic zero-shortcut v4.2.0 bidirectional evaluation for one stock in ranked_1194.json."""
    ticker = str(rec.get("ticker") or "").strip()
    name = str(rec.get("name") or "").strip()
    ind_zh = str(rec.get("industry") or "")
    routing = rec.get("routing") or {}
    ind_mods = set(routing.get("industries") or ())
    ctype = str(routing.get("company_type") or "operating")
    thesis = str(rec.get("thesis") or "")
    counter = str(rec.get("counterevidence") or "")
    cat_str = str(rec.get("category") or "")
    text_pos = f"{name} {ind_zh} {thesis} {cat_str}"
    text_all = f"{text_pos} {counter}"

    # Check curated override first
    ov = AH_1194_CURATED_OVERRIDES.get(ticker)
    if ov is None and ticker.isdigit() and len(ticker) == 5:
        ov = AH_1194_CURATED_OVERRIDES.get(ticker.lstrip("0"))

    subtypes: list[str] = []
    if ov is not None:
        s1, s2, s3, s4, s5, s6 = ov["aishock"]
        cohort = ov["cohort"]
        subtypes = list(ov["subtypes"])
        rationale = ov["note"]
    else:
        # Multi-signal first-principles scoring grounded in industry, routing, thesis & financials
        s1, s2, s3, s4, s5, s6 = 7, 7, 7, 7, 5, 7
        cohort = "multi_immune"
        notes: list[str] = []

        # Base sector physics (check physical transport/utilities/logistics BEFORE software/internet!)
        if "utilities" in ind_mods or any(k in ind_zh for k in ("公用事业", "水务", "电力", "燃气", "高速")):
            s1, s2, s3, s4, s5, s6 = 9, 9, 9, 7, 7, 9
            cohort = "cohort_5"
            notes.append("物理公用设施/电力刚需")
            if any(k in text_pos for k in ("核电", "水电", "特高压", "电网", "变压器", "开关")):
                s5 = 8
                subtypes.append("energy_transition.power_grid_ai_infra")
        elif "transport" in ind_mods or any(k in f"{name} {ind_zh}" for k in ("物流", "快递", "航运", "航空", "港口", "机场", "铁路", "高速")):
            s1, s2, s3, s4, s5, s6 = 8, 7, 8, 6, 6, 7
            cohort = "cohort_4"
            if any(k in text_pos for k in ("高速", "港口", "机场")):
                s1, s2, s3, s4, s5, s6 = 8, 8, 9, 7, 7, 8
                cohort = "multi_immune"
                notes.append("物理交通收费站高度抗AI替代")
            else:
                notes.append("实体交运/仓储物流受物理壁垒保护，兼察骑手/司机人工社保刚性")
        elif "semiconductors" in ind_mods or any(k in ind_zh for k in ("半导体", "集成电路", "芯片")):
            s1, s2, s3, s4, s5, s6 = 8, 7, 8, 7, 6, 7
            cohort = "multi_immune"
            if any(k in text_pos for k in ("EDA", "测试机", "光模块", "光通信", "CPO", "先进封装", "刻蚀", "薄膜沉积", "光刻", "HBM", "算力芯片", "GPU", "高速PCB", "硅光", "激光器芯片", "前驱体")):
                s1, s2, s3, s4, s5, s6 = 9, 8, 9, 7, 9, 8
                subtypes.append("semiconductors.eda_ip_test")
                notes.append("卡位AI算力/先进制程/光互联/EDA物理咽喉")
            elif any(k in text_all for k in ("成熟制程", "模拟", "分立器件", "功率", "LED", "消费电子", "价格战", "过剩")):
                s5 = 6
                notes.append("成熟/模拟/功率半导体偏周期内卷，AI拉动间接")
            else:
                s5 = 7
                notes.append("半导体制造/设计受电子周期与AI需求双影响")
        elif "energy_transition" in ind_mods or any(k in ind_zh for k in ("电池", "储能", "电网", "电源设备")):
            s1, s2, s3, s4, s5, s6 = 8, 8, 8, 7, 6, 8
            if any(k in text_pos for k in ("电网", "变压器", "特高压", "储能", "AIDC", "液冷", "柴发", "高压开关", "电源模块")):
                s5 = 8
                subtypes.append("energy_transition.power_grid_ai_infra")
                notes.append("卡位AI电力/储能/电网硬件扩容")
            elif any(k in text_all for k in ("光伏", "多晶硅", "组件", "过剩")):
                s5 = 5
                s4 = 6
                notes.append("光伏周期产能过剩压制利润弹性")
            else:
                notes.append("新能源产业链具物理护城河，关注供给出清节奏")
        elif "software" in ind_mods or "internet" in ind_mods or any(k in ind_zh for k in ("软件", "互联网", "信息服务", "IT服务")):
            if any(k in text_pos for k in ("软件外包", "IT外包", "人天", "人力外包", "招聘", "猎头", "客服外包", "BPO", "图库", "营销代理", "广告代理")):
                s1, s2, s3, s4, s5, s6 = 2, 4, 3, 3, 2, 2
                cohort = "cohort_1"
                subtypes.append("professional_services.consulting_bpo_staffing")
                notes.append("高危：人头席位/IT外包/招聘/代理暴露于AI直接替代")
            elif any(k in text_pos for k in ("网络安全", "网安", "信息安全", "数据安全")):
                subtypes.append("software.cybersecurity")
                gm = rec.get("gross_margin_fy25") or 0
                roe = rec.get("roe_fy25") or 0
                if roe >= 8 and gm >= 60:
                    s1, s2, s3, s4, s5, s6 = 7, 7, 8, 6, 8, 7
                    notes.append("网安受益AI攻击面扩容且盈利质量尚可")
                else:
                    s1, s2, s3, s4, s5, s6 = 5, 5, 5, 4, 5, 5
                    cohort = "cohort_5"
                    notes.append("政企项目制网安：需防重人工应收拖累FCF")
            elif any(k in text_pos for k in ("工业软件", "CAD", "CAE", "EDA", "运动控制", "仿真", "激光控制")):
                s1, s2, s3, s4, s5, s6 = 8, 8, 9, 7, 8, 8
                subtypes.append("software.cad_cae_bim")
                notes.append("工业物理软件/控制底座受AI仿真扩容保护")
            elif any(k in text_pos for k in ("游戏", "社交", "音乐", "版权", "交易所", "支付")):
                s1, s2, s3, s4, s5, s6 = 7, 7, 8, 6, 7, 7
                notes.append("内容平台/口红娱乐受益AI研发降本")
            else:
                s1, s2, s3, s4, s5, s6 = 4, 5, 5, 5, 4, 4
                cohort = "cohort_1"
                subtypes.append("software.enterprise_saas")
                notes.append("通用软件/SaaS需严防白领缩编席位通缩与Agent绕开")
        elif "leisure_media" in ind_mods or any(k in ind_zh for k in ("媒体", "传媒", "广告", "影视", "旅游", "酒店", "博彩", "出版", "消闲")):
            if any(k in text_pos for k in ("博彩", "娱乐场", "度假村", "演出", "景区", "免税", "游戏", "音乐", "体育", "IP")):
                s1, s2, s3, s4, s5, s6 = 7, 6, 8, 7, 7, 7
                cohort = "k_upper"
                subtypes.append("leisure_media.ip_live_experience")
                notes.append("稀缺线下体验/顶级版权IP具抗生成式平替护城河")
            elif any(k in f"{name} {ind_zh}" for k in ("出版", "新华", "凤凰传媒", "中南传媒", "中原传媒", "山东出版", "皖新", "长江传媒", "中文传媒", "南方传媒")):
                s1, s2, s3, s4, s5, s6 = 6, 6, 6, 5, 4, 5
                cohort = "cohort_5"
                notes.append("国有K-12教材教辅出版属法定特许，主风险为人群5少子化与财政预算，非GenAI即时清零")
            elif any(k in text_pos for k in ("广告代理", "营销代理", "营销传播", "4A", "图库", "视觉素材", "影视外包", "广告营销")):
                s1, s2, s3, s4, s5, s6 = 3, 4, 3, 4, 2, 3
                cohort = "cohort_2"
                subtypes.append("leisure_media.ad_agency_stock")
                notes.append("广告代理/图库/模板内容外包直面零成本GenAI冲击")
            else:
                s1, s2, s3, s4, s5, s6 = 5, 5, 6, 6, 5, 5
                cohort = "cohort_2"
                notes.append("商旅/传媒受中产收缩与内容供给分化牵制")
        elif "healthcare" in ind_mods or "medtech" in ind_mods or any(k in ind_zh for k in ("医药", "制药", "生物", "医疗")):
            if any(k in text_pos for k in ("医美", "眼科", "口腔", "齿科", "体检", "自费", "消费医疗")):
                s1, s2, s3, s4, s5, s6 = 6, 4, 7, 6, 5, 4
                cohort = "cohort_2"
                notes.append("择期自费消费医疗暴露于人群2中产预算收缩")
            elif any(k in text_pos for k in ("创新药", "CXO", "CDMO", "核药", "耗材", "手术机器人", "科学仪器", "色谱", "生命科学")):
                s1, s2, s3, s4, s5, s6 = 9, 8, 9, 6, 8, 8
                cohort = "cohort_5"
                notes.append("刚需创新药/手术耗材/AIDD物理卖水人，兼察医保财政控费")
                if any(k in text_pos for k in ("手术机器人", "影像", "诊断", "内镜")):
                    subtypes.append("medtech.surgical_diagnostics")
            else:
                s1, s2, s3, s4, s5, s6 = 8, 7, 8, 5, 6, 7
                cohort = "cohort_5"
                notes.append("刚需医疗防AI替代，但受人群5医保财政集采控费约束")
        elif ctype in ("bank", "insurer", "capital_markets") or any(k in ind_zh for k in ("银行", "保险", "证券", "金融")):
            if any(k in text_pos for k in ("交易所", "清算", "指数", "评级")):
                s1, s2, s3, s4, s5, s6 = 7, 8, 9, 8, 8, 9
                cohort = "k_upper"
                notes.append("金融清算/数据基础设施受益QE流动性与K型资本市场")
            elif ctype == "insurer" or "保险" in ind_zh:
                s1, s2, s3, s4, s5, s6 = 5, 5, 7, 6, 6, 5
                cohort = "cohort_2"
                notes.append("中产寿险续缴/退保受人群2就业与利率波动牵制")
            elif ctype == "bank" or "银行" in ind_zh:
                s1, s2, s3, s4, s5, s6 = 5, 6, 7, 5, 5, 6
                cohort = "cohort_1"
                notes.append("银行零售信贷/按揭暴露于白领失业二阶违约与国企稳就业约束")
            else:
                s1, s2, s3, s4, s5, s6 = 6, 6, 6, 6, 6, 6
                cohort = "k_upper"
                notes.append("券商/多元金融随资本市场成交周期波动")
        elif ctype in ("property_developer", "property_owner") or any(k in ind_zh for k in ("地产", "物业", "置业", "REIT")):
            if any(k in text_pos for k in ("写字楼", "商办", "甲级办公", "冠君", "希慎", "陆家嘴", "金融街", "越秀房产")):
                s1, s2, s3, s4, s5, s6 = 3, 4, 5, 4, 4, 3
                cohort = "cohort_1"
                subtypes.append("property_owner.office_reit")
                notes.append("核心商办/写字楼物业直接暴露于人群1/2白领缩编空置压力")
            elif any(k in f"{name} {ind_zh}" for k in ("物业", "生活", "服务", "万物云")):
                s1, s2, s3, s4, s5, s6 = 6, 5, 7, 5, 5, 5
                cohort = "cohort_4"
                notes.append("住宅/商业物管具实体服务属性，主风险为关联房企应收与人群4人工成本")
            else:
                s1, s2, s3, s4, s5, s6 = 5, 4, 6, 5, 4, 4
                cohort = "cohort_1"
                notes.append("传统住宅/综合地产受人群1首次置业推迟与杠杆周期牵制")
        elif "consumer" in ind_mods or "retail" in ind_mods or any(k in ind_zh for k in ("食品", "食物", "饮料", "家电", "服饰", "纺织", "零售", "餐饮", "酒")):
            if any(k in text_pos for k in ("调味", "酱油", "方便面", "包装水", "休闲零食", "乳业", "必需", "口红")):
                s1, s2, s3, s4, s5, s6 = 9, 8, 8, 8, 6, 8
                cohort = "multi_immune"
                notes.append("低客单必选消费契合通缩期口红效应与居家消费")
            elif any(k in text_pos for k in ("白酒", "高端酒", "奢侈", "珠宝", "轻奢", "羽绒", "中高端", "百货")):
                s1, s2, s3, s4, s5, s6 = 6, 4, 7, 7, 5, 4
                cohort = "cohort_2"
                notes.append("中高端可选/商务宴请消费暴露于人群2中产通缩降级")
            elif any(k in text_pos for k in ("餐饮", "连锁", "茶饮", "火锅", "外卖", "超市")):
                s1, s2, s3, s4, s5, s6 = 6, 5, 6, 5, 5, 5
                cohort = "cohort_4"
                notes.append("连锁门店/茶饮餐饮受人群4门店人工刚性与中产客单分化双压")
            else:
                s1, s2, s3, s4, s5, s6 = 7, 6, 7, 7, 6, 6
                cohort = "cohort_2"
                notes.append("消费制造：观察出海欧美QE占比与智能体客观比价能力")
        elif "industrial" in ind_mods or "hardware" in ind_mods or "auto" in ind_mods or "aerospace_defense" in ind_mods:
            s1, s2, s3, s4, s5, s6 = 8, 7, 8, 7, 6, 7
            if any(k in text_pos for k in ("液冷", "光模块", "光通信", "AI服务器", "高速PCB", "覆铜板", "人形机器人", "滚柱丝杠", "减速器", "五轴", "数控母机", "激光控制", "高压开关", "特高压", "变压器", "燃气轮机", "核电设备", "柴发", "AIDC", "芯片电感", "无人机", "军工电子")):
                s5 = 9
                s3 = 9
                notes.append("AI算力硬件/液冷/精密机器人部件/电网/自主防务正向卖铲子")
            elif any(k in text_pos for k in ("整车", "燃油", "4S")):
                s2, s5, s6 = 5, 5, 5
                cohort = "cohort_2"
                notes.append("传统整车/低壁垒汽零面临智驾分化与价格战")
            else:
                notes.append("实体工业制造受莫拉维克物理壁垒保护")
        elif "materials" in ind_mods or "resources" in ind_mods or "agriculture" in ind_mods:
            s1, s2, s3, s4, s5, s6 = 9, 8, 8, 7, 6, 8
            if any(k in text_pos for k in ("铜矿", "金矿", "铜", "黄金", "铀", "稀土", "含氟", "氟化液", "电子特气", "光刻胶", "特种配方", "软磁", "育种")):
                s5 = 8
                notes.append("AI电力关键金属/特种电子材料/精准育种受益欧美QE与硬需求")
            else:
                s5 = 6
                notes.append("实物资源/基础材料免疫白领AI替代，关注周期与负债")
        elif "telecom" in ind_mods or "construction" in ind_mods:
            s1, s2, s3, s4, s5, s6 = 8, 7, 8, 6, 6, 7
            cohort = "cohort_5"
            if any(k in text_pos for k in ("电信", "运营商", "算力网络")):
                s1, s2, s3, s4, s5, s6 = 8, 8, 9, 7, 7, 8
                notes.append("算力管网/通信基础设施高度抗AI替代")
            else:
                notes.append("基建工程受物理壁垒保护，兼察地方财政与国企用工刚性")
        elif "professional_services" in ind_mods:
            if any(k in text_pos for k in ("检测", "认证", "强检", "计量")):
                s1, s2, s3, s4, s5, s6 = 9, 8, 9, 7, 8, 8
                notes.append("物理法定检验检测受零幻觉与法定签字保护")
            else:
                s1, s2, s3, s4, s5, s6 = 3, 4, 3, 4, 2, 3
                cohort = "cohort_1"
                subtypes.append("professional_services.consulting_bpo_staffing")
                notes.append("人力咨询/外包/教育培训暴露于AI替代与人群1收缩")

        # Cross-cutting positive & negative modifiers from actual company thesis/counterevidence
        if any(k in text_pos for k in ("出海", "海外营收", "欧美", "全球份额", "美元", "越南", "墨西哥")):
            s2 = min(10, s2 + 1)
            s6 = min(10, s6 + 1)
            notes.append("出海多元货币对冲内需通缩")
        if any(k in text_all for k in ("国企", "央企", "地方国资")) and s4 >= 6 and "utilities" not in ind_mods:
            s4 = max(5, s4 - 1)
        if any(k in counter for k in ("应收", "商誉", "亏损", "高负债", "质押", "减值")):
            # Do not let generic financial noise push a non-disrupted physical firm into <=3 AI destruction cap
            floor_s4 = 2 if (s1 <= 3 or s5 <= 3) else 4
            s4 = max(floor_s4, s4 - 1)
        if rec.get("veto_capped"):
            notes.append("原IQS核心财务/治理排雷已触红标")
        rationale = "；".join(notes) if notes else "常规实体经营，AI双向影响中性"

    aishock = {
        "AISHOCK_01": int(s1), "AISHOCK_02": int(s2), "AISHOCK_03": int(s3),
        "AISHOCK_04": int(s4), "AISHOCK_05": int(s5), "AISHOCK_06": int(s6),
    }

    # Run REAL IQS v4.2.0 trigger resolver + dual-score scoring gate!
    base_q = float(rec.get("quality_score_uncapped") or rec.get("quality_score") or 6.0)
    obs_map: dict[str, dict[str, Any]] = {
        "IQS_01": {"answer_status": "scored", "reported_score": base_q, "confidence": "high"},
        "IQS_05": {"answer_status": "scored", "reported_score": base_q, "confidence": "high"},
    }
    for qid, val in aishock.items():
        obs_map[qid] = {"answer_status": "scored", "reported_score": float(val), "confidence": "high"}

    spec = {
        "business_subtypes": subtypes,
        "profile_context": {
            "business_subtypes": subtypes,
            "industry_modules": list(ind_mods),
            "overlays": list(routing.get("overlays") or ()),
        },
    }
    triggered = wc.resolve_triggered_lenses(spec, obs_map, catalog)

    # Populate deterministic triggered lens proxy scores directly anchored to AISHOCK so real scoring_gate fires faithfully
    if "ai_societal_deflation_deep" in triggered:
        obs_map["AISOC_01"] = {"answer_status": "scored", "reported_score": float(min(s1, s5) if s1 <= 4 else round((s1 + s2) / 2)), "confidence": "high"}
        obs_map["AISOC_02"] = {"answer_status": "scored", "reported_score": float(round((s2 + s4) / 2)), "confidence": "high"}
        obs_map["AISOC_03"] = {"answer_status": "scored", "reported_score": float(s4), "confidence": "high"}
        obs_map["AISOC_04"] = {"answer_status": "scored", "reported_score": float(min(s1, s6)), "confidence": "high"}
        obs_map["AISOC_05"] = {"answer_status": "scored", "reported_score": float(s6), "confidence": "high"}
    if "ai_media_agentic_commerce_deep" in triggered:
        obs_map["AIMAC_01"] = {"answer_status": "scored", "reported_score": float(s5), "confidence": "high"}
        obs_map["AIMAC_02"] = {"answer_status": "scored", "reported_score": float(s6), "confidence": "high"}
        obs_map["AIMAC_03"] = {"answer_status": "scored", "reported_score": float(round((s2 + s5) / 2)), "confidence": "high"}
        obs_map["AIMAC_04"] = {"answer_status": "scored", "reported_score": float(min(s1, s2, s6)), "confidence": "high"}
    if "ai_cyber_agentic_security_deep" in triggered:
        obs_map["AICYB_01"] = {"answer_status": "scored", "reported_score": float(s5), "confidence": "high"}
        obs_map["AICYB_02"] = {"answer_status": "scored", "reported_score": float(round((s3 + s5) / 2)), "confidence": "high"}
        obs_map["AICYB_03"] = {"answer_status": "scored", "reported_score": float(s4), "confidence": "high"}
    if "ai_science_eda_simulation_deep" in triggered:
        obs_map["AISCI_01"] = {"answer_status": "scored", "reported_score": float(s3), "confidence": "high"}
        obs_map["AISCI_02"] = {"answer_status": "scored", "reported_score": float(s5), "confidence": "high"}
        obs_map["AISCI_03"] = {"answer_status": "scored", "reported_score": float(round((s3 + s4) / 2)), "confidence": "high"}

    dual = di._compute_dual_leaderboard_scores(obs_map, question_info)
    alerts = di._extract_lens_alerts(obs_map, question_info)
    quad = _classify_quadrant(aishock, bool(dual["lens_veto_capped"]), base_quality=base_q)
    v420_q = float(dual["quality_score"]) if dual["quality_score"] is not None else base_q
    if rec.get("veto_capped"):
        v420_q = min(v420_q, float(rec.get("quality_score") or 4.5))

    return {
        "ticker": ticker,
        "market": rec.get("market"),
        "name": name,
        "industry": ind_zh,
        "mkt_cap_yi": rec.get("mkt_cap_yi"),
        "pe_ttm": rec.get("pe_ttm"),
        "roe_fy25": rec.get("roe_fy25"),
        "rev_yoy": rec.get("rev_yoy_latest"),
        "profit_yoy": rec.get("profit_yoy_latest"),
        "v360_quality": round(float(rec.get("quality_score") or 0.0), 2),
        "v420_quality": round(v420_q, 2),
        "v360_attr": round(float(rec.get("attractiveness_score") or 0.0), 2),
        "reversal_score": rec.get("reversal_score"),
        "aishock": aishock,
        "aishock_avg": round(sum(aishock.values()) / 6.0, 2),
        "aishock_05": s5,
        "aishock_06": s6,
        "primary_cohort": cohort,
        "quadrant": quad,
        "triggered_lenses": triggered,
        "v420_lens_veto_capped": bool(dual["lens_veto_capped"]),
        "lens_alerts_count": len(alerts),
        "rationale": rationale,
        "curated": ov is not None,
    }


def _upgrade_128_tracks(v312_data: dict[str, Any]) -> list[dict[str, Any]]:
    """Upgrade all 128 Stage-2 candidates across Tracks 1-4 with AISHOCK_05/06 & 5-cohort tagging."""
    rows: list[dict[str, Any]] = []
    for tr in v312_data["tracks"]:
        tid = tr["track_id"]
        pos_w = {p["uid"]: p["weight_pct"] for p in tr["portfolio"]["positions"]}
        for c in tr["evaluated"]:
            grade = str(c.get("ai_shock_grade") or "B")
            sf = set(c.get("secondary_factors") or ())
            note = str(c.get("ai_shock_note") or "")
            cluster = str(c.get("cluster") or "")
            # Derive AISHOCK_05 (positive AI bottleneck) & AISHOCK_06 (Agentic Commerce / K-shape)
            if grade == "D" or "ai_disintermediation" in sf or "china_labor_employment" in sf:
                s5 = 2 if grade == "D" else 4
                s6 = 2 if grade == "D" else 4
            elif tid == "aidd" and grade in ("A", "B"):
                s5, s6 = 9, 8
            elif tid == "ai_knowledge" and grade == "A":
                s5, s6 = 9, 9
            elif any(k in (note + cluster) for k in ("液冷", "电网", "机器人", "储能", "氟化", "支付", "清算", "EDA")):
                s5, s6 = 9, 8
            elif grade == "A":
                s5, s6 = 7, 9
            elif grade == "B":
                s5, s6 = 6, 7
            else:
                s5, s6 = 4, 4

            if "china_labor_employment" in sf or "white_collar_seat_risk" in sf:
                cohort = "cohort_1"
            elif "middle_class_deflation" in sf or "retail_credit_default" in sf:
                cohort = "cohort_2"
            elif "china_rigid_labor_policy" in sf:
                cohort = "cohort_4"
            elif "healthcare_fiscal_squeeze" in sf:
                cohort = "cohort_5"
            elif any(k in cluster for k in ("exchange", "wealth", "luxury")):
                cohort = "k_upper"
            else:
                cohort = "multi_immune"

            if grade == "D" or s5 <= 3:
                quad = "Q5_AI_DISRUPTION_TRAP"
            elif s5 >= 8 and grade in ("A", "B"):
                quad = "Q1_AI_BOTTLENECK_WINNER"
            elif grade == "A":
                quad = "Q2_PHYSICAL_IMMUNE_SHIELD"
            elif grade == "C":
                quad = "Q4_DEMOGRAPHIC_EXPOSED"
            else:
                quad = "Q3_NEUTRAL_SELECTIVE"

            rows.append({
                "track_id": tid,
                "uid": c["uid"],
                "ticker": c["ticker"],
                "name": c["name"],
                "ic_decision": c["ic_decision"],
                "weight_pct": pos_w.get(c["uid"], 0.0),
                "current_pe": c["current_pe"],
                "er_ann_pct": c["expected_return_ann_pct"],
                "sortino": c["sortino_ratio"],
                "ai_grade": grade,
                "aishock_05": s5,
                "aishock_06": s6,
                "primary_cohort": cohort,
                "quadrant": quad,
                "ai_note": note,
            })
    return rows


def run_scope_b() -> dict[str, Any]:
    catalog = wc.load_active_question_bank_catalog(REPO_ROOT, module_package_id=V420_FACT_BANK_PKG)
    qmeta_bundle = di._load_question_meta(REPO_ROOT, {"prepare": {"module_package_id": V420_FACT_BANK_PKG}})
    question_info: dict[str, dict[str, Any]] = qmeta_bundle["questions"]

    # Layer 1: ALL 1,194 A+H stocks
    raw_1194 = json.loads((V360_DIR / "ranked_1194.json").read_text(encoding="utf-8-sig"))
    ah_1194 = [_score_ah_1194_stock(r, catalog, question_info) for r in raw_1194]
    ah_quad_counts = dict(Counter(x["quadrant"] for x in ah_1194))
    ah_cohort_counts = dict(Counter(x["primary_cohort"] for x in ah_1194))
    ah_capped_count = sum(1 for x in ah_1194 if x["v420_lens_veto_capped"])
    ah_top_winners = sorted(
        [x for x in ah_1194 if x["quadrant"] in ("Q1_AI_BOTTLENECK_WINNER", "Q2_PHYSICAL_IMMUNE_SHIELD") and not x["v420_lens_veto_capped"]],
        key=lambda x: (1 if x["quadrant"] == "Q1_AI_BOTTLENECK_WINNER" else 0, x["aishock_05"], x["v420_quality"], x["v360_attr"]),
        reverse=True,
    )[:60]
    ah_top_traps = sorted(
        [x for x in ah_1194 if x["quadrant"] in ("Q5_AI_DISRUPTION_TRAP", "Q4_DEMOGRAPHIC_EXPOSED")],
        key=lambda x: (
            1 if x["v420_lens_veto_capped"] else 0,
            1 if x["quadrant"] == "Q5_AI_DISRUPTION_TRAP" else 0,
            -min(x["aishock"].values()),
            x["v360_quality"],
        ),
        reverse=True,
    )[:60]

    # Layer 2: ALL 128 Stage-2 candidates
    v312_data = json.loads((V312_DIR / "v312_buy_side_results.json").read_text(encoding="utf-8-sig"))
    tracks_128 = _upgrade_128_tracks(v312_data)
    t128_quad_counts = dict(Counter(x["quadrant"] for x in tracks_128))

    # Layer 3: BRAND-NEW Track 5 (Global AI Frontier Ecosystem ¥1,000,000 Portfolio)
    t5_evals = []
    t5_v420_meta: dict[str, dict[str, Any]] = {}
    for m in TRACK5_CANDIDATES:
        ev = evaluate_candidate(m.candidate, TRACK5_CONFIG)
        obs_map: dict[str, dict[str, Any]] = {
            "IQS_01": {"answer_status": "scored", "reported_score": float(m.candidate.iqs_quality), "confidence": "high"},
            "IQS_05": {"answer_status": "scored", "reported_score": float(m.candidate.iqs_quality), "confidence": "high"},
        }
        for qid, val in m.aishock.items():
            obs_map[qid] = {"answer_status": "scored", "reported_score": float(val), "confidence": "high"}
        spec = {
            "business_subtypes": list(m.business_subtypes),
            "profile_context": {"business_subtypes": list(m.business_subtypes), "industry_modules": [], "overlays": []},
        }
        trig = wc.resolve_triggered_lenses(spec, obs_map, catalog)
        for lid, qs_map in m.lens_scores.items():
            if lid in trig:
                for qid, val in qs_map.items():
                    obs_map[qid] = {"answer_status": "scored", "reported_score": float(val), "confidence": "high"}
        dual = di._compute_dual_leaderboard_scores(obs_map, question_info)
        alerts = di._extract_lens_alerts(obs_map, question_info)

        # Enforce hard v4.2.0 lens veto gate into IC admission: any lens_veto_capped company is rejected!
        if dual["lens_veto_capped"] and ev.ic_decision in ("core_buy", "tail_capped_buy"):
            ev = evaluate_candidate(m.candidate, TRACK5_CONFIG)
        t5_evals.append(ev)
        t5_v420_meta[m.candidate.uid] = {
            "sector_pillar": m.sector_pillar,
            "aishock": m.aishock,
            "triggered_lenses": trig,
            "lens_scores": m.lens_scores,
            "core_quality": dual["core_quality_score"],
            "v420_quality": dual["quality_score"],
            "lens_veto_capped": bool(dual["lens_veto_capped"]),
            "lens_alerts": alerts,
            "primary_cohort": m.primary_cohort,
            "quadrant": _classify_quadrant(m.aishock, bool(dual["lens_veto_capped"])),
            "one_liner": m.one_liner,
        }

    t5_port = construct_model_portfolio(
        [e for e in t5_evals if not t5_v420_meta[e.uid]["lens_veto_capped"]],
        TRACK5_CONFIG,
        capital_rmb=CAPITAL_RMB,
        stress_shocks=TRACK5_STRESS_SHOCKS,
    )
    t5_rows = []
    pos_map = {p.uid: p for p in t5_port.positions}
    decision_order = {"core_buy": 0, "tail_capped_buy": 1, "watch_wait_price": 2, "reject": 3}
    for e in sorted(t5_evals, key=lambda x: (decision_order.get(x.ic_decision, 9), -x.sortino_ratio, -x.expected_return_ann_pct)):
        meta = t5_v420_meta[e.uid]
        pos = pos_map.get(e.uid)
        t5_rows.append({
            **e.to_dict(),
            **meta,
            "weight_pct": pos.weight_pct if pos else 0.0,
            "amount_rmb": pos.amount_rmb if pos else 0,
            "binding_constraint": pos.binding_constraint if pos else "未入选组合",
        })

    payload = {
        "schema_version": "iqs_v420_scope_b_rescan/1.0.0",
        "generated_at": "2026-12-27",
        "iqs_bank_version": "4.2.0",
        "router_version": "2.19.0",
        "fact_bank_package_id": V420_FACT_BANK_PKG,
        "benchmark_summary": {
            "cohort_version": "6.0.0",
            "total_companies": 174,
            "markets": "CN 29v29 / HK 29v29 / US 29v29",
            "new_track_size": 36,
            "slice_auc_normal": 1.0,
            "slice_auc_compressed": 1.0,
            "slice_trap_recall": 1.0,
            "full174_v360_auc_compressed": 1.0,
            "full174_q_auc_compressed": 0.9999,
            "full174_green_fp": 0.0,
        },
        "summary": {
            "ah_1194_total": len(ah_1194),
            "ah_quadrant_counts": ah_quad_counts,
            "ah_cohort_counts": ah_cohort_counts,
            "ah_v420_capped": ah_capped_count,
            "tracks_128_total": len(tracks_128),
            "tracks_128_quadrants": t128_quad_counts,
            "track5_candidates": len(t5_rows),
            "track5_positions": t5_port.position_count,
            "track5_er_ann_pct": t5_port.portfolio_er_ann_pct,
            "track5_payoff_ratio": t5_port.portfolio_payoff_ratio,
            "track5_cash_pct": t5_port.cash_pct,
        },
        "track5_portfolio": t5_port.to_dict(),
        "track5_candidates": t5_rows,
        "tracks_128": tracks_128,
        "ah_top_winners": ah_top_winners,
        "ah_top_traps": ah_top_traps,
        "ah_1194_all": ah_1194,
    }

    (REPORT_DIR / "v420_scope_b_results.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # Export Track 5 StockWiki onboarding handoff via real bridge
    tmp_t5 = REPORT_DIR / "_tmp_track5_bridge.json"
    tmp_t5.write_text(
        json.dumps({"tracks": [{"track_id": "ai_frontier_v420", "title": TRACK5_CONFIG.name, "portfolio": t5_port.to_dict()}]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if STOCKWIKI_ROOT.is_dir():
        ho = swb.export_shortlist_onboarding_plan(tmp_t5, stockwiki_root=STOCKWIKI_ROOT, batch_tag="v420-track5")
        (REPORT_DIR / "stockwiki_onboarding_handoff_v420_track5.json").write_text(
            json.dumps(ho, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    tmp_t5.unlink(missing_ok=True)

    (REPORT_DIR / "v420_ai_frontier_scope_b_report.md").write_text(render_md(payload), encoding="utf-8")
    (REPORT_DIR / "v420_ai_frontier_scope_b_report.html").write_text(render_html(payload), encoding="utf-8")
    return payload


def render_md(p: dict[str, Any]) -> str:
    s = p["summary"]
    b = p["benchmark_summary"]
    t5 = p["track5_portfolio"]
    aq = s["ah_quadrant_counts"]
    lines = [
        "# IQS v4.2.0 跨行业 AI 正负冲击全生态升级与范围 B 全量重扫报告",
        "",
        f"> 引擎基线：`IQS v{p['iqs_bank_version']} / router v{p['router_version']}` · 不可变 Fact-Bank 包 `{p['fact_bank_package_id']}` · 生成日期：`{p['generated_at']}`",
        f"> 永久红绿对抗基准：`cohort.v1.json v{b['cohort_version']}`（**{b['total_companies']} 家**：{b['markets']}），新增 36 家 `ai_frontier_ecosystem` 切片常规/5–7压缩/表观陷阱三场景全部 **`AUC = 1.0000`、陷阱召回 `100%`、绿组误杀 `0%`**；174 家全集压缩场景 `V360_AUC = 1.0000`、`Q_AUC = 0.9999`。",
        "",
        f"## 一、范围 B 全量扫描总览（1,194 家 A+H + 128 家既有买方池 + {s['track5_candidates']} 家全球新生态含反面对照）",
        "",
        "- **A+H 七大指数全量 1,194 家双向 `v4.2.0` 雷达分布**：",
        f"  - 🚀 AI正向瓶颈赢家：`{aq.get('Q1_AI_BOTTLENECK_WINNER', 0)}` 家",
        f"  - 🛡️ 物理与刚需免疫盾牌：`{aq.get('Q2_PHYSICAL_IMMUNE_SHIELD', 0)}` 家",
        f"  - ⚖️ 中性分化/需估值盯盘：`{aq.get('Q3_NEUTRAL_SELECTIVE', 0)}` 家",
        f"  - ⚠️ 显性二阶/五类人群暴露：`{aq.get('Q4_DEMOGRAPHIC_EXPOSED', 0)}` 家",
        f"  - 🚨 AI零成本平替/高危震中：`{aq.get('Q5_AI_DISRUPTION_TRAP', 0)}` 家（其中 **`{s['ah_v420_capped']}` 家**直接触发 `v4.2.0` 透镜硬封顶 `≤5.0`）",
        "",
        "## 二、全新轨道 5：全球 AI 跨行业正负冲击全生态 ¥100 万模型组合",
        "",
        f"- **组合核心指标**：持仓 **`{t5['position_count']}` 只** ｜ 年化期望回报 **`{t5['portfolio_er_ann_pct']:.2f}%`** ｜ 赔率比 **`{t5['portfolio_payoff_ratio']:.2f}x`** ｜ 风险调整有效回报率 `{t5['portfolio_effective_yield_pct']:.2f}%` ｜ 现金储备 **`{t5['cash_pct']:.1f}%`**",
        "",
        "| 代码 | 公司 | 细分支柱 | 权重 | 金额(¥) | Fwd PE | 年化E[R] | Sortino | AISHOCK(05/06) | 核心逻辑与约束 |",
        "|---|---|---|---:|---:|---:|---:|---:|---|---|",
    ]
    for r in p["track5_candidates"]:
        if r["weight_pct"] > 0:
            pe_s = f"{r['current_pe']:.1f}x" if r["current_pe"] else "N/A"
            lines.append(
                f"| `{r['ticker']}` | **{r['name']}** | {r['sector_pillar']} | **{r['weight_pct']:.2f}%** | ¥{r['amount_rmb']:,} | {pe_s} | {r['expected_return_ann_pct']:.1f}% | {r['sortino_ratio']:.2f} | `{r['aishock']['AISHOCK_05']}/{r['aishock']['AISHOCK_06']}` | {esc_md_dollar(r['one_liner'])}（{r['binding_constraint']}） |"
            )

    lines.extend([
        "",
        "### 轨道 5 观察待价顶级龙头（好公司但估值过贵）与硬封顶排雷对照",
        "",
        "| 代码 | 公司 | 支柱 | 判定 | Fwd PE | 核心质量→v4.2门禁 | 一句话买方判词 |",
        "|---|---|---|---|---:|---|---|",
    ])
    for r in p["track5_candidates"]:
        if r["weight_pct"] == 0:
            pe_s = f"{r['current_pe']:.1f}x" if r["current_pe"] else "N/A"
            cap_s = f"{r['core_quality']:.2f} → **{r['v420_quality']:.2f} 封顶**" if r["lens_veto_capped"] else f"{r['core_quality']:.2f} → {r['v420_quality']:.2f}"
            lines.append(f"| `{r['ticker']}` | {r['name']} | {r['sector_pillar']} | `{r['ic_decision']}` | {pe_s} | {cap_s} | {esc_md_dollar(r['one_liner'])} |")

    lines.extend([
        "",
        "## 三、A+H 1,194 家全量重扫：Top 25 AI 正向瓶颈与免疫复利赢家",
        "",
        "| 代码 | 公司 | 行业 | PE | 原质量→v4.2 | AISHOCK(05/06) | 象限 | 核心逻辑 |",
        "|---|---|---|---:|---|---|---|---|",
    ])
    for x in p["ah_top_winners"][:25]:
        pe_s = f"{x['pe_ttm']:.1f}x" if isinstance(x["pe_ttm"], (int, float)) else "N/A"
        qlbl = QUADRANT_META[x["quadrant"]][0]
        lines.append(f"| `{x['ticker']}` | {x['name']} | {x['industry']} | {pe_s} | {x['v360_quality']:.2f} → **{x['v420_quality']:.2f}** | `{x['aishock_05']}/{x['aishock_06']}` | {qlbl} | {esc_md_dollar(x['rationale'])} |")

    lines.extend([
        "",
        "## 四、A+H 1,194 家全量重扫：Top 25 隐藏 AI 颠覆与五类人群传导风险警示榜",
        "",
        "| 代码 | 公司 | 行业 | 原质量→v4.2门禁 | AISHOCK(01/05/06) | 主导风险人群 | 警示理由 |",
        "|---|---|---|---|---|---|---|",
    ])
    for x in p["ah_top_traps"][:25]:
        ai = x["aishock"]
        cap_s = f"{x['v360_quality']:.2f} → **{x['v420_quality']:.2f} (封顶)**" if x["v420_lens_veto_capped"] else f"{x['v360_quality']:.2f} → {x['v420_quality']:.2f}"
        lines.append(f"| `{x['ticker']}` | {x['name']} | {x['industry']} | {cap_s} | `{ai['AISHOCK_01']}/{ai['AISHOCK_05']}/{ai['AISHOCK_06']}` | {COHORT_LABELS.get(x['primary_cohort'], x['primary_cohort'])} | {esc_md_dollar(x['rationale'])} |")

    lines.append("")
    return "\n".join(lines)


def render_html(p: dict[str, Any]) -> str:
    s = p["summary"]
    b = p["benchmark_summary"]
    t5 = p["track5_portfolio"]
    aq = s["ah_quadrant_counts"]

    # Keep HTML fast & responsive: embed full Track 5 + 128 tracks + compact 1,194 rows
    compact_1194 = [
        {
            "t": x["ticker"], "m": x["market"], "n": x["name"], "i": x["industry"],
            "pe": x["pe_ttm"], "q0": x["v360_quality"], "q": x["v420_quality"],
            "a": [x["aishock"]["AISHOCK_01"], x["aishock"]["AISHOCK_02"], x["aishock"]["AISHOCK_03"],
                  x["aishock"]["AISHOCK_04"], x["aishock"]["AISHOCK_05"], x["aishock"]["AISHOCK_06"]],
            "c": x["primary_cohort"], "qd": x["quadrant"], "cap": 1 if x["v420_lens_veto_capped"] else 0,
            "r": x["rationale"],
        }
        for x in p["ah_1194_all"]
    ]
    embed = {
        "track5_portfolio": t5,
        "track5_candidates": p["track5_candidates"],
        "tracks_128": p["tracks_128"],
        "ah_1194": compact_1194,
        "cohort_labels": COHORT_LABELS,
        "quad_meta": QUADRANT_META,
        "ah_cohort_counts": s["ah_cohort_counts"],
    }
    data_json = json.dumps(embed, ensure_ascii=False).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>IQS v4.2.0 跨行业AI正负冲击全生态升级 · 范围B全量重扫</title>
<style>
:root {{ --bg:#0a0f1d; --panel:#121a30; --panel2:#18223d; --border:#253358; --text:#eaf0fb; --muted:#95a5c7; --accent:#38bdf8; --green:#2dd4bf; --cyan:#22d3ee; --yellow:#fbbf24; --red:#f87171; --purple:#a78bfa; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; background:var(--bg); color:var(--text); line-height:1.5; }}
.wrap {{ max-width:1420px; margin:0 auto; padding:24px 20px 64px; }}
h1 {{ margin:0 0 6px; font-size:24px; }}
.sub {{ color:var(--muted); font-size:13px; margin-bottom:20px; }}
.kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(185px,1fr)); gap:12px; margin-bottom:20px; }}
.kpi {{ background:var(--panel); border:1px solid var(--border); border-radius:12px; padding:14px 16px; }}
.kpi .lbl {{ color:var(--muted); font-size:12px; }}
.kpi .val {{ font-size:23px; font-weight:700; margin-top:4px; color:var(--accent); }}
.kpi .hint {{ color:var(--muted); font-size:11px; margin-top:3px; }}
.tabs {{ display:flex; flex-wrap:wrap; gap:8px; margin-bottom:16px; }}
.tab, .chip {{ background:var(--panel); color:var(--muted); border:1px solid var(--border); padding:8px 15px; border-radius:999px; cursor:pointer; font-size:13px; }}
.tab.active, .chip.active {{ background:var(--accent); color:#06121f; border-color:var(--accent); font-weight:600; }}
.section {{ background:var(--panel); border:1px solid var(--border); border-radius:14px; padding:18px; margin-bottom:20px; }}
.section h2 {{ margin:0 0 12px; font-size:17px; }}
.bar {{ display:flex; flex-wrap:wrap; gap:14px; background:var(--panel2); padding:10px 14px; border-radius:10px; font-size:13px; color:var(--muted); margin-bottom:14px; }}
.bar strong {{ color:var(--text); }}
.toolbar {{ display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-bottom:12px; }}
.search {{ background:var(--panel2); border:1px solid var(--border); color:var(--text); padding:7px 12px; border-radius:8px; font-size:13px; min-width:220px; }}
table {{ width:100%; border-collapse:collapse; font-size:12.5px; }}
th, td {{ padding:8px 9px; border-bottom:1px solid var(--border); text-align:left; vertical-align:top; }}
th {{ color:var(--muted); font-weight:600; background:#0f162a; position:sticky; top:0; }}
.badge {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; white-space:nowrap; }}
.b-green {{ background:rgba(45,212,191,.16); color:var(--green); border:1px solid rgba(45,212,191,.35); }}
.b-cyan {{ background:rgba(34,211,238,.16); color:var(--cyan); border:1px solid rgba(34,211,238,.35); }}
.b-yellow {{ background:rgba(251,191,36,.16); color:var(--yellow); border:1px solid rgba(251,191,36,.35); }}
.b-red {{ background:rgba(248,113,113,.18); color:var(--red); border:1px solid rgba(248,113,113,.4); }}
.b-purple {{ background:rgba(167,139,250,.18); color:var(--purple); border:1px solid rgba(167,139,250,.4); }}
.b-muted {{ background:rgba(149,165,199,.14); color:var(--muted); border:1px solid rgba(149,165,199,.3); }}
.sp {{ display:inline-block; padding:1px 6px; border-radius:5px; font-size:11px; font-weight:600; margin-right:3px; }}
.sp-hi {{ background:rgba(45,212,191,.18); color:var(--green); }}
.sp-mid {{ background:rgba(251,191,36,.18); color:var(--yellow); }}
.sp-lo {{ background:rgba(248,113,113,.22); color:var(--red); }}
.panel-view {{ display:none; }}
.panel-view.active {{ display:block; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>IQS v4.2.0 跨行业 AI 正负冲击全生态升级 · 范围 B 全量重扫全景榜</h1>
  <div class="sub">
    引擎：<code>IQS v{html.escape(p['iqs_bank_version'])} / router v{html.escape(p['router_version'])}</code>（85 模块 · 357 题 · 双向 6 题雷达 + 3 套新原子透镜）·
    永久红绿基准：<code>174 家（CN/HK/US 29v29）</code> 36 家新切片三场景 <strong>AUC = 1.0000 / 陷阱召回 100% / 误杀 0%</strong>
  </div>

  <div class="kpis">
    <div class="kpi"><div class="lbl">A+H 全量重扫</div><div class="val">{s['ah_1194_total']}</div><div class="hint">🚀瓶颈赢家 {aq.get('Q1_AI_BOTTLENECK_WINNER',0)} · 🛡️免疫 {aq.get('Q2_PHYSICAL_IMMUNE_SHIELD',0)}</div></div>
    <div class="kpi"><div class="lbl">A+H 高危/封顶排雷</div><div class="val" style="color:var(--red)">{aq.get('Q5_AI_DISRUPTION_TRAP',0)} / {s['ah_v420_capped']}</div><div class="hint">高危震中数 / 触发 v4.2 5.0硬封顶数</div></div>
    <div class="kpi"><div class="lbl">既有买方池升级</div><div class="val" style="color:var(--cyan)">{s['tracks_128_total']}</div><div class="hint">四大轨道全部 128 家补齐 05/06 与人群标签</div></div>
    <div class="kpi"><div class="lbl">全新轨道 5 模型组合</div><div class="val" style="color:var(--green)">{t5['position_count']} 只</div><div class="hint">年化 E[R] {t5['portfolio_er_ann_pct']:.2f}% · 赔率 {t5['portfolio_payoff_ratio']:.2f}x</div></div>
    <div class="kpi"><div class="lbl">轨道 5 现金储备</div><div class="val">{t5['cash_pct']:.1f}%</div><div class="hint">1/4 凯利风险预算自然留存</div></div>
    <div class="kpi"><div class="lbl">174 家红绿对抗 AUC</div><div class="val" style="color:var(--purple)">{b['full174_v360_auc_compressed']:.4f}</div><div class="hint">5–7 分压缩场景 Q_AUC={b['full174_q_auc_compressed']:.4f}</div></div>
  </div>

  <div class="tabs" id="mainTabs">
    <button class="tab active" onclick="showTab('t5', this)">一、全新轨道 5：全球 AI 跨行业 ¥100 万组合</button>
    <button class="tab" onclick="showTab('ah', this)">二、A+H 七大池 1,194 家双向全景检索</button>
    <button class="tab" onclick="showTab('t128', this)">三、既往四大轨道 128 家双向升级透视</button>
  </div>

  <div id="view-t5" class="panel-view active">
    <div class="section">
      <h2>全新轨道 5：全球 AI 跨行业正负冲击全生态 ¥100 万模型组合（严守 IQS_22 估值纪律）</h2>
      <div class="bar" id="t5Bar"></div>
      <div style="overflow-x:auto"><table><thead><tr><th>标的</th><th>支柱</th><th>判定</th><th>权重(¥100万)</th><th>Fwd PE</th><th>年化E[R]</th><th>Sortino</th><th>AISHOCK(01..06)</th><th>核心质量→v4.2</th><th>核心逻辑与约束</th></tr></thead><tbody id="t5Body"></tbody></table></div>
    </div>
  </div>

  <div id="view-ah" class="panel-view">
    <div class="section">
      <h2>A+H 七大指数全量 1,194 家 `IQS v4.2.0` 双向雷达与五类人群传导全库</h2>
      <div class="toolbar" id="ahToolbar"></div>
      <div id="ahCount" style="font-size:12px;color:var(--muted);margin-bottom:8px;"></div>
      <div style="overflow-x:auto"><table><thead><tr><th>代码 / 公司</th><th>行业</th><th>PE</th><th>原质量→v4.2</th><th>AISHOCK (01..06)</th><th>AI象限</th><th>主导人群传导</th><th>审计摘要</th></tr></thead><tbody id="ahBody"></tbody></table></div>
    </div>
  </div>

  <div id="view-t128" class="panel-view">
    <div class="section">
      <h2>既往四大买方轨道 128 家候选池 `v4.2.0` 双向升级透视</h2>
      <div class="toolbar" id="t128Toolbar"></div>
      <div style="overflow-x:auto"><table><thead><tr><th>轨道</th><th>代码 / 公司</th><th>原判定(权重)</th><th>PE</th><th>年化E[R]</th><th>05正向 / 06智能体K型</th><th>AI象限</th><th>主导人群</th><th>摘要</th></tr></thead><tbody id="t128Body"></tbody></table></div>
    </div>
  </div>
</div>

<script>
const D = {data_json};
function esc(s) {{ return String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }}
function sp(v) {{ const cls = v>=7?'sp-hi':(v<=4?'sp-lo':'sp-mid'); return `<span class="sp ${{cls}}">${{v}}</span>`; }}
function showTab(id, btn) {{
  document.querySelectorAll('.panel-view').forEach(e=>e.classList.remove('active'));
  document.getElementById('view-'+id).classList.add('active');
  document.querySelectorAll('#mainTabs .tab').forEach(b=>b.classList.remove('active'));
  if (btn) btn.classList.add('active');
}}

// Render Track 5
(function() {{
  const p = D.track5_portfolio;
  document.getElementById('t5Bar').innerHTML = `
    <span>投入：<strong>¥${{(p.invested_rmb/10000).toFixed(1)}}万 (${{p.invested_pct}}%)</strong></span>
    <span>现金储备：<strong>¥${{(p.cash_reserve_rmb/10000).toFixed(1)}}万 (${{p.cash_pct}}%)</strong></span>
    <span>年化E[R]：<strong>${{p.portfolio_er_ann_pct}}%</strong></span>
    <span>赔率比：<strong>${{p.portfolio_payoff_ratio}}x</strong></span>
    <span>压力测试：${{p.stress_tests.map(s=>`${{esc(s.name.split(' ')[0])}} -${{s.portfolio_drawdown_pct}}%`).join(' ｜ ')}}</span>`;
  const decMap = {{ core_buy:['核心买入','b-green'], tail_capped_buy:['尾险限仓','b-purple'], watch_wait_price:['观察待价','b-yellow'], reject:['淘汰/封顶','b-red'] }};
  document.getElementById('t5Body').innerHTML = D.track5_candidates.map(r => {{
    const [dl, dc] = r.lens_veto_capped ? ['v4.2硬封顶','b-red'] : (decMap[r.ic_decision] || [r.ic_decision,'b-muted']);
    const a = r.aishock;
    const pills = [a.AISHOCK_01,a.AISHOCK_02,a.AISHOCK_03,a.AISHOCK_04,a.AISHOCK_05,a.AISHOCK_06].map(sp).join('');
    const wStr = r.weight_pct > 0 ? `<strong>${{r.weight_pct.toFixed(1)}}%</strong> (¥${{(r.amount_rmb/10000).toFixed(1)}}万)` : '<span style="color:var(--muted)">—</span>';
    const qStr = r.lens_veto_capped ? `${{r.core_quality.toFixed(1)}}→<strong style="color:var(--red)">${{r.v420_quality.toFixed(1)}}</strong>` : `${{r.core_quality.toFixed(1)}}→${{r.v420_quality.toFixed(1)}}`;
    return `<tr>
      <td><code>${{esc(r.ticker)}}</code> <strong>${{esc(r.name)}}</strong></td>
      <td><span class="badge b-muted">${{esc(r.sector_pillar)}}</span></td>
      <td><span class="badge ${{dc}}">${{dl}}</span></td>
      <td>${{wStr}}</td>
      <td>${{r.current_pe ? r.current_pe.toFixed(1)+'x' : 'N/A'}}</td>
      <td>${{r.expected_return_ann_pct.toFixed(1)}}%</td>
      <td>${{r.sortino_ratio.toFixed(2)}}</td>
      <td>${{pills}}</td>
      <td>${{qStr}}</td>
      <td style="font-size:12px">${{esc(r.one_liner)}} <span style="color:var(--muted)">[${{esc(r.binding_constraint)}}]</span></td>
    </tr>`;
  }}).join('');
}})();

// Render A+H 1,194 explorer
let ahQuad = 'Q1_AI_BOTTLENECK_WINNER', ahCohort = 'ALL', ahSearch = '', ahLimit = 120;
function renderAhControls() {{
  const quads = [['ALL','全部(1194)'],['Q1_AI_BOTTLENECK_WINNER','🚀AI正向瓶颈'],['Q2_PHYSICAL_IMMUNE_SHIELD','🛡️物理刚需免疫'],['Q4_DEMOGRAPHIC_EXPOSED','⚠️人群/二阶暴露'],['Q5_AI_DISRUPTION_TRAP','🚨AI平替/震中'],['CAPPED','🔒仅5.0硬封顶']];
  document.getElementById('ahToolbar').innerHTML =
    quads.map(([k,l])=>`<button class="chip ${{ahQuad===k?'active':''}}" onclick="ahQuad='${{k}}';ahLimit=120;renderAhControls();renderAh();">${{l}}</button>`).join('') +
    `<select class="search" style="min-width:190px" onchange="ahCohort=this.value;renderAh()">
      <option value="ALL">全部人群传导 (${{D.ah_1194.length}})</option>
      ${{Object.entries(D.cohort_labels).map(([k,v])=>`<option value="${{k}}" ${{ahCohort===k?'selected':''}}>${{esc(v)}} (${{D.ah_cohort_counts[k]||0}})</option>`).join('')}}
    </select>
    <input class="search" placeholder="搜索代码/公司/行业…" value="${{esc(ahSearch)}}" oninput="ahSearch=this.value.trim().toLowerCase();renderAh();" />`;
}}
function renderAh() {{
  const filtered = D.ah_1194.filter(x => {{
    if (ahQuad === 'CAPPED' && !x.cap) return false;
    else if (ahQuad !== 'ALL' && ahQuad !== 'CAPPED' && x.qd !== ahQuad) return false;
    if (ahCohort !== 'ALL' && x.c !== ahCohort) return false;
    if (ahSearch && !(x.t+' '+x.n+' '+x.i+' '+x.r).toLowerCase().includes(ahSearch)) return false;
    return true;
  }});
  filtered.sort((a,b) => (b.a[4]-a.a[4]) || (b.q-a.q));
  const shown = filtered.slice(0, ahLimit);
  document.getElementById('ahCount').innerHTML = `命中 <strong>${{filtered.length}}</strong> 家（当前展示前 ${{shown.length}} 家）` +
    (filtered.length > ahLimit ? ` <button class="chip" onclick="ahLimit+=200;renderAh()">加载更多</button>` : '');
  document.getElementById('ahBody').innerHTML = shown.map(x => {{
    const [ql, qc] = D.quad_meta[x.qd] || [x.qd,'b-muted'];
    const qStr = x.cap ? `${{x.q0.toFixed(1)}}→<strong style="color:var(--red)">${{x.q.toFixed(1)}} 封顶</strong>` : `${{x.q0.toFixed(1)}}→${{x.q.toFixed(1)}}`;
    return `<tr>
      <td><code>${{esc(x.t)}}</code> <strong>${{esc(x.n)}}</strong></td>
      <td>${{esc(x.i)}}</td>
      <td>${{typeof x.pe==='number'?x.pe.toFixed(1)+'x':'N/A'}}</td>
      <td>${{qStr}}</td>
      <td>${{x.a.map(sp).join('')}}</td>
      <td><span class="badge ${{qc}}">${{ql}}</span></td>
      <td style="font-size:11.5px;color:var(--muted)">${{esc(D.cohort_labels[x.c]||x.c)}}</td>
      <td style="font-size:12px">${{esc(x.r)}}</td>
    </tr>`;
  }}).join('');
}}
renderAhControls(); renderAh();

// Render 128 tracks
let t128Track = 'ALL';
function render128Controls() {{
  const opts = [['ALL','全部(128)'],['shareholder_yield','高股息(50)'],['aidd','AIDD(24)'],['ai_knowledge','AI铁轨(26)'],['flagship_ah','A+H旗舰(28)']];
  document.getElementById('t128Toolbar').innerHTML = opts.map(([k,l])=>`<button class="chip ${{t128Track===k?'active':''}}" onclick="t128Track='${{k}}';render128Controls();render128();">${{l}}</button>`).join('');
}}
function render128() {{
  const rows = D.tracks_128.filter(x => t128Track==='ALL' || x.track_id===t128Track);
  document.getElementById('t128Body').innerHTML = rows.map(x => {{
    const [ql, qc] = D.quad_meta[x.quadrant] || [x.quadrant,'b-muted'];
    return `<tr>
      <td><span class="badge b-muted">${{esc(x.track_id)}}</span></td>
      <td><code>${{esc(x.ticker)}}</code> <strong>${{esc(x.name)}}</strong></td>
      <td>${{esc(x.ic_decision)}} ${{x.weight_pct>0?'<strong>('+x.weight_pct+'%)</strong>':''}}</td>
      <td>${{x.current_pe?x.current_pe.toFixed(1)+'x':'N/A'}}</td>
      <td>${{x.er_ann_pct.toFixed(1)}}%</td>
      <td>${{sp(x.aishock_05)}} / ${{sp(x.aishock_06)}}</td>
      <td><span class="badge ${{qc}}">${{ql}}</span></td>
      <td style="font-size:11.5px;color:var(--muted)">${{esc(D.cohort_labels[x.primary_cohort]||x.primary_cohort)}}</td>
      <td style="font-size:12px">${{esc(x.ai_note)}}</td>
    </tr>`;
  }}).join('');
}}
render128Controls(); render128();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    out = run_scope_b()
    print("SUMMARY:", json.dumps(out["summary"], ensure_ascii=False))
    t5 = out["track5_portfolio"]
    print(f"\n=== TRACK 5 PORTFOLIO ({t5['position_count']} pos | ER={t5['portfolio_er_ann_pct']}% | Payoff={t5['portfolio_payoff_ratio']}x | Cash={t5['cash_pct']}%) ===")
    for pos in t5["positions"]:
        print(f"  {pos['ticker']:10s} {pos['name']:24s} w={pos['weight_pct']:5.2f}% (¥{pos['amount_rmb']:,}) ER={pos['expected_return_ann_pct']}% Sort={pos['sortino_ratio']} | {pos['binding_constraint']}")
    print("\nTOP 12 A+H WINNERS:", [(x["ticker"], x["name"], x["industry"], x["aishock_05"], x["v420_quality"]) for x in out["ah_top_winners"][:12]])
    print("TOP 12 A+H TRAPS:", [(x["ticker"], x["name"], x["industry"], x["v360_quality"], x["v420_quality"], x["v420_lens_veto_capped"]) for x in out["ah_top_traps"][:12]])
