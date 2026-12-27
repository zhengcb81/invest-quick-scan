"""IQS v4.1.0 AI Societal Negative Externalities & US/China Policy Intervention Overlay.

Covers ALL 128 evaluated stocks across the 4 ¥1,000,000 tracks with:
  - grade: A (免疫/受益) | B (温和可控) | C (显性二阶暴露) | D (高危直接震中)
  - factors: cross-cluster macro-factor tags for portfolio-level concentration capping
  - note: concise US (QE/UBI inflation + AI windfall tax) vs China (anti-layoff / SOE
          rigid labor / mandatory social security / domestic deflation) mechanism analysis
  - extra_downside: optional incremental Munger DownsideScenario appended ONLY when
          prior v3.12 scenarios underpriced structural AI labor/deflation/policy risk.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from iqs_scan.foundation.buy_side_scenarios import (
    CandidateScenarioInput,
    DownsideScenario,
    SleeveConfig,
)

D = DownsideScenario

AI_GRADE_META: dict[str, tuple[str, str, str]] = {
    "A": ("A · AI冲击免疫/受益", "ai-a", "🛡️"),
    "B": ("B · 温和可控(有缓冲)", "ai-b", "⚖️"),
    "C": ("C · 显性二阶暴露", "ai-c", "⚠️"),
    "D": ("D · 高危直接震中", "ai-d", "🚨"),
}

FACTOR_LABELS: dict[str, str] = {
    "china_labor_employment": "中国就业/招聘敞口",
    "china_rigid_labor_policy": "中国限裁员/国企社保刚性",
    "middle_class_deflation": "中产塌方与偏通缩可选消费",
    "retail_credit_default": "白领失业零售信贷/退保",
    "healthcare_fiscal_squeeze": "失业致医保财政挤出",
    "ai_disintermediation": "AI智能体去中介化/旁路",
    "white_collar_seat_risk": "白领缩编软件席位通缩",
    "phase2_automation": "阶段2具身机器人替代隐忧",
    "us_qe_inflation_hedge": "欧美QE/UBI抗通胀对冲",
}

# Track-level cross-cluster macro-factor hard caps
TRACK_SECONDARY_CAPS: dict[str, tuple[tuple[str, float], ...]] = {
    "shareholder_yield": (
        ("china_labor_employment", 0.14),
        ("middle_class_deflation", 0.18),
        ("china_rigid_labor_policy", 0.14),
    ),
    "aidd": (
        ("healthcare_fiscal_squeeze", 0.48),
    ),
    "ai_knowledge": (
        ("white_collar_seat_risk", 0.26),
        ("ai_disintermediation", 0.16),
    ),
    "flagship_ah": (
        ("china_labor_employment", 0.15),
        ("middle_class_deflation", 0.22),
        ("china_rigid_labor_policy", 0.15),
        ("retail_credit_default", 0.15),
    ),
}

# Two universal AI societal stress scenarios appended to every track's stress tests
AI_STRESS_SHOCKS_BY_TRACK: dict[str, tuple[tuple[str, str, dict[str, float]], ...]] = {
    "shareholder_yield": (
        (
            "AI白领塌方 + 中美分化干预（美QE/UBI · 中限裁员）",
            "阶段1：白领岗位缩编30%，美国QE发钱托底海外消费，中国克制发钱+强推稳就业/限裁员与全员社保，招聘与中产可选承压，水务/电网/出海制造抗跌",
            {
                "HK_02076": 38.0,
                "HK_00667": 12.0,
                "HK_03998": 18.0,
                "HK_03306": 22.0,
                "HK_09987": 16.0,
                "HK_09618": 24.0,
                "HK_02888": 10.0,
                "HK_00005": 8.0,
                "HK_00270": 2.0,
                "HK_00315": 3.0,
                "CN_002322": 3.0,
                "HK_09985": 4.0,
                "AH_000333": 7.0,
                "AH_600690": 6.0,
                "HK_02111": 8.0,
                "china_labor_employment": 32.0,
                "china_rigid_labor_policy": 22.0,
                "middle_class_deflation": 18.0,
                "retail_credit_default": 14.0,
                "*": 8.0,
            },
        ),
        (
            "AI全面就业崩盘 + 深度通缩/冗员成本挤压",
            "阶段2极端左尾：具身自动化扩散叠加深度内需通缩，中国限裁员致重人工与园区固定折旧反噬，仅物理供水/电网/低客单刚需与海外美元资产护盘",
            {
                "HK_02076": 50.0,
                "HK_00667": 34.0,
                "HK_03998": 30.0,
                "HK_09618": 34.0,
                "HK_02888": 22.0,
                "HK_00005": 18.0,
                "HK_00270": 6.0,
                "HK_00315": 8.0,
                "CN_002322": 9.0,
                "HK_09985": 12.0,
                "AH_000333": 16.0,
                "AH_600690": 14.0,
                "HK_02111": 18.0,
                "china_labor_employment": 42.0,
                "china_rigid_labor_policy": 32.0,
                "middle_class_deflation": 28.0,
                "retail_credit_default": 24.0,
                "*": 16.0,
            },
        ),
    ),
    "aidd": (
        (
            "AI失业引发医保财政挤出 + 欧美QE滞胀利率波动",
            "各国财政向失业救济/UBI倾斜，压低非救命医保支付预算并推高长端通胀预期，高PE创新药承压而硬刚需核素/小核酸与特许权抗跌",
            {
                "healthcare_fiscal_squeeze": 16.0,
                "ai_silicon_geopolitics": 26.0,
                "radiopharma_isotopes": 9.0,
                "non_cn_cdmo": 12.0,
                "bio_royalty_platform": 10.0,
                "cn_cxo_biosecure": 16.0,
                "life_science_tools_data": 15.0,
                "*": 12.0,
            },
        ),
        (
            "AI全面就业冲击 + 欧美加征AI/资本利得暴利税",
            "极端左尾：美欧为UBI筹资对科技与高盈利医药平台加税，同时医疗研发融资分化，物理产能咽喉与净现金龙头相对韧性最强",
            {
                "ai_silicon_geopolitics": 34.0,
                "healthcare_fiscal_squeeze": 22.0,
                "radiopharma_isotopes": 14.0,
                "non_cn_cdmo": 16.0,
                "bio_royalty_platform": 15.0,
                "cn_cxo_biosecure": 22.0,
                "*": 18.0,
            },
        ),
    ),
    "ai_knowledge": (
        (
            "AI白领大裁员 + 欧美QE/UBI通胀与AI暴利税",
            "阶段1：欧美企业缩编30%白领压缩席位软件并加征AI税，但QE放水推升金融交易清算名义量与UBI基础消费支付额，交易所与物理强检反而抗跌",
            {
                "white_collar_seat_risk": 24.0,
                "ai_disintermediation": 32.0,
                "ai_cyber_bubble_saas": 42.0,
                "us_hyperscaler_capex": 18.0,
                "global_fin_exchange_data": 6.0,
                "cn_tech_tic_industrial": 8.0,
                "global_payments_marketplace": 11.0,
                "eda_silicon_geopolitics": 12.0,
                "*": 12.0,
            },
        ),
        (
            "AI全面就业崩盘 + 全球滞胀杀估值",
            "阶段2极端左尾：QE滞胀推升美债长端利率压制成长股估值，同时欧美消费承压与中国限裁员抑制企业IT开支，法定垄断收费站最具韧性",
            {
                "white_collar_seat_risk": 32.0,
                "ai_disintermediation": 40.0,
                "ai_cyber_bubble_saas": 50.0,
                "us_hyperscaler_capex": 24.0,
                "global_fin_exchange_data": 12.0,
                "cn_tech_tic_industrial": 14.0,
                "global_payments_marketplace": 18.0,
                "eda_silicon_geopolitics": 18.0,
                "*": 18.0,
            },
        ),
    ),
    "flagship_ah": (
        (
            "AI白领塌方 + 中美分化干预（美QE/UBI · 中限裁员）",
            "阶段1：国内克制发钱且强化国企/平台限裁员与社保合规，中产寿险退保、可选消费与信息撮合承压；出海制造（吃美QE红利）、水务与刚需消费抗跌",
            {
                "HK_02378_F": 18.0,
                "CN_002315_F": 22.0,
                "CN_300573_F": 18.0,
                "HK_09987_F": 16.0,
                "HK_03690_F": 28.0,
                "CN_600872_F": 5.0,
                "CN_002003_F": 7.0,
                "HK_00855_F": 3.0,
                "CN_600566_F": 5.0,
                "HK_03339_F": 10.0,
                "CN_002901_F": 8.0,
                "HK_01651_F": 6.0,
                "middle_class_deflation": 18.0,
                "retail_credit_default": 18.0,
                "ai_disintermediation": 22.0,
                "china_rigid_labor_policy": 22.0,
                "*": 10.0,
            },
        ),
        (
            "AI全面就业崩盘 + 深度通缩/国企稳就业成本挤压",
            "阶段2极端左尾：内需通缩与限裁员冗员成本挤压并发，仅刚性水务、儿科/创伤必需药、基础酱油、机器人母机与高自动化出海冠军守住现金流",
            {
                "HK_02378_F": 28.0,
                "CN_002315_F": 32.0,
                "CN_300573_F": 28.0,
                "CN_600872_F": 12.0,
                "CN_002003_F": 14.0,
                "HK_00855_F": 7.0,
                "CN_600566_F": 10.0,
                "HK_03339_F": 20.0,
                "CN_002901_F": 14.0,
                "HK_01651_F": 12.0,
                "middle_class_deflation": 28.0,
                "retail_credit_default": 28.0,
                "china_rigid_labor_policy": 30.0,
                "*": 18.0,
            },
        ),
    ),
}


def _p(
    grade: str,
    factors: tuple[str, ...],
    note: str,
    extra_downside: DownsideScenario | None = None,
) -> dict[str, Any]:
    return {
        "grade": grade,
        "factors": factors,
        "note": note,
        "extra_downside": extra_downside,
    }


# 128/128 complete AI societal shock profiles
AI_SHOCK_PROFILES: dict[str, dict[str, Any]] = {
    # =========================================================================
    # Track 1: shareholder_yield (50 stocks)
    # =========================================================================
    "AH_000333": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "民营高自动化制造+超40%海外营收吃欧美QE/UBI名义需求红利，且借具身自动化降本并卡位AIDC液冷，免受国内限裁员冗员拖累。",
    ),
    "HK_00667": _p(
        "C",
        ("china_labor_employment", "phase2_automation"),
        "阶段1靠81%物理手艺(烹饪/汽修/美业)对冲白领转轨，但16.6%新华电脑已失速；中国偏通缩无UBI叠加阶段2炒菜机与自建园区固定用工/折旧刚性，须严控仓位。",
        D("AI击穿16.6%IT培训+中国偏通缩餐饮降级与园区固定用工折旧反噬", "ai_societal_shock", 0.20, 28.0, 18.0, "长学制新生报读或餐饮就业率拐头"),
    ),
    "HK_09985": _p(
        "A",
        (),
        "十元级“口红效应”休闲刚需完美契合中国偏通缩消费降级；高度自动化食品产线用工密度极低，基本免疫限裁员冗员与AI替代风险。",
    ),
    "HK_02076": _p(
        "D",
        ("china_labor_employment", "china_rigid_labor_policy"),
        "直接命中AI就业震中：约58%白领基本盘遭雇员缩编+买方市场杀ARPU，且中国“稳就业/限裁员”下企业冻招(不招不裁)冻结招聘周转，大平台亦受监管约束。",
        D("AI替代白领岗位+中国限裁员冻招致中小微付费塌方与AI简历垃圾冲击", "ai_societal_shock", 0.25, 40.0, 30.0, "付费企业数或单季Cash Billings同比转负"),
    ),
    "AH_600690": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "海外营收过半且美国GEA/欧洲本土化产线直吃欧美QE/UBI名义消费托底与通胀顺价，高自动化工厂规避国内单一通缩与限裁员成本挤压。",
    ),
    "HK_03998": _p(
        "C",
        ("middle_class_deflation",),
        "2,000元级中产羽绒服处中国无UBI偏通缩下的消费降级剪刀差，且AI服装设计降低仿制门槛拉平中端差异化，需对客单价弹性做保守折价。",
        D("中国无UBI中产收入缩水致2000元羽绒服消费降级与AI设计平权压利", "ai_societal_shock", 0.22, 22.0, 14.0, "中高端主品牌件单价与终端折扣率恶化"),
    ),
    "HK_02888": _p(
        "B",
        ("retail_credit_default", "us_qe_inflation_hedge"),
        "非内地跨境定位天然分散中国通缩与限裁员风险，且受益美元/亚太QE流动性扩容；主要二阶暴露为全球白领失业引发的亚洲零售信贷与商办拨备上升。",
        D("全球白领失业潮推升香港及新兴市场零售信贷/商办不良拨备", "ai_societal_shock", 0.16, 20.0, 12.0, "信用成本(Credit Impairment)突破45bp"),
    ),
    "CN_002322": _p(
        "A",
        (),
        "博微软件垄断国网/南网电网造价标准：中国应对失业的核心抓手历来是逆周期电网/基建投资，叠加极轻资产零大额人工包袱，堪称AI通缩期的反周期印钞机。",
    ),
    "HK_02111": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "深度绑定欧美运动品牌且越南/中国自动化双产线布局，欧美QE/UBI发钱托底大众运动服饰消费，免受中国内地单一通缩与国企限裁员掣肘。",
    ),
    "HK_09618": _p(
        "C",
        ("china_rigid_labor_policy", "middle_class_deflation"),
        "超大规模自营物流与员工基数最直接暴露于中国“稳就业/限裁员/强制全员社保”政策约束，AI提效难以直接裁员兑现利润，叠加国内带电可选品通缩压力。",
        D("中国大平台限裁员+全员社保刚性吞噬AI降本红利叠加带电品通缩", "ai_societal_shock", 0.22, 24.0, 18.0, "履约人工社保占比持续上升"),
    ),
    "AH_06936": _p(
        "A",
        (),
        "物理包裹履约网络完全受莫拉维克悖论保护，且是阶段2无人物流车/自动化分拣的超级降本买家；唯须盯紧快递员社保合规成本节奏。",
    ),
    "HK_02057": _p(
        "B",
        ("china_rigid_labor_policy",),
        "加盟制轻资产隔离了大部分一线用工刚性，且电商下沉件契合通缩期性价比消费；但行业强制社保与反内卷稳就业政策仍对单票人工有温和上推。",
    ),
    "HK_01789": _p(
        "B",
        ("healthcare_fiscal_squeeze",),
        "人工关节属老龄化刚需医疗，免疫AI直接替代；主要二阶隐患是若失业致医保财政赤字加剧，集采续约控费压力可能偏紧。",
    ),
    "AH_300750": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "全球AI数据中心电力/储能刚需与欧美电动化核心卖铲子，海外高毛利增量直接受益欧美QE/基建放水，且极度自动化灯塔工厂不受人工刚性拖累。",
    ),
    "HK_00945": _p(
        "B",
        ("retail_credit_default", "us_qe_inflation_hedge"),
        "欧美+亚洲多元跨国寿险资管，美欧QE放水推升名义资产管理规模(AUM)但低利率/白领退保带来双向牵制，整体风险温和可控。",
    ),
    "HK_01681": _p(
        "B",
        ("healthcare_fiscal_squeeze",),
        "慢性肾病尿毒清属高刚性治疗用药，完全不受就业周期影响；仅需盯紧医保财政紧张情景下全国中成药集采降价风险。",
    ),
    "HK_09987": _p(
        "C",
        ("middle_class_deflation", "china_rigid_labor_policy"),
        "数十万餐厅一线员工受中国稳就业与最低工资/社保刚性制约，叠加无UBI环境下餐饮消费降级客单价承压，正靠加盟化转嫁人工刚性。",
        D("中国餐饮消费降级+大规模门店用工社保刚性压低单店OPM", "ai_societal_shock", 0.20, 18.0, 10.0, "直营餐厅人工成本占收比持续走高"),
    ),
    "CN_600987": _p(
        "A",
        (),
        "萧山环保排污牌照+热电联产物理硬资产垄断，高自动化印染+38亿净现金无债务杠杆，完全免疫白领AI替代与通缩破产风险。",
    ),
    "HK_00270": _p(
        "A",
        (),
        "香港80%淡水供应东江水物理特许垄断——无论AI替代多少白领、无论通缩还是QE，全香港居民与企业每天照样刚性用水，终极AI免疫盾牌！",
    ),
    "HK_00005": _p(
        "B",
        ("retail_credit_default", "us_qe_inflation_hedge"),
        "港英跨国大行天然避开内地通缩与限裁员，欧美QE流动性利好财富管理与手续费，但降息叠加白领失业仍会温和抬升香港/英国按揭及商办拨备。",
    ),
    "HK_03306": _p(
        "C",
        ("middle_class_deflation",),
        "中高端设计师女装直击中国中产女性可支配收入缩水痛点，且AI图像/版型设计加速平价潮牌平替，叠加杭州20亿园区固定折旧风险。",
        D("中产女性可选消费降级+AI设计平权侵蚀66%设计师品牌溢价", "ai_societal_shock", 0.22, 22.0, 16.0, "老客复购客单价与毛利率双降"),
    ),
    "HK_00315": _p(
        "A",
        (),
        "香港基础移动通信与宽带刚需，5倍FCF覆息+50%市值净现金，且AI智能体时代数据流量只增不减，几乎完全免疫就业崩盘。",
    ),
    "HK_06601": _p(
        "A",
        (),
        "十几元家居驱蚊杀虫日化必需品+净现金超总市值，契合通缩期低客单刚需，几乎无用工刚性与AI替代风险。",
    ),
    "HK_03978": _p(
        "C",
        ("china_labor_employment", "middle_class_deflation"),
        "大湾区中小学素质培训与复读班高度依赖中产家庭教育支付意愿，中国无UBI偏通缩下家长缩减课外班预算叠加教育监管高压。",
    ),
    "CN_603558": _p(
        "B",
        ("us_qe_inflation_hedge",),
        "海外大众棉袜/无缝服饰刚需代工受益欧美QE/UBI底层消费托底，但需关注70%越南产能集中度与现金流纪律。",
    ),
    "HK_02378": _p(
        "C",
        ("retail_credit_default", "middle_class_deflation"),
        "泛亚中产储蓄/保障寿险在白领失业期面临新单减速与退保压力（部分由东南亚/印度分散对冲），且纯红利息率已不达标。",
    ),
    "HK_01299": _p(
        "C",
        ("retail_credit_default", "middle_class_deflation"),
        "大中华及泛亚高端中产寿险龙头，深度绑定中产白领长期缴费能力，AI白领冲击下新业务价值与退保敏感度高于公用/刚需股。",
    ),
    "HK_01523": _p(
        "B",
        ("us_qe_inflation_hedge",),
        "海外企业级多链路SD-WAN硬件+订阅，欧美政府/应急/海事物理联网刚需抗AI冲击且吃海外美元通胀定价。",
    ),
    "HK_01209": _p(
        "C",
        ("middle_class_deflation", "china_labor_employment"),
        "重奢购物中心+高端写字楼物业同时暴露于中产奢侈品降级与白领缩编引发的写字楼空置率上升。",
    ),
    "AH_600036": _p(
        "C",
        ("retail_credit_default", "china_rigid_labor_policy"),
        "中国零售银行之王虽拨备极厚，但信用卡/按揭/中产财富管理直面国内白领失业信用周期，且大型国有控股金融机构受稳就业与让利实体约束。",
    ),
    "CN_603508": _p(
        "A",
        (),
        "铁路机车列控安全监测法定双寡头，直接受益中国应对失业时的逆周期铁路基建投资，高度免疫AI就业冲击。",
    ),
    "AH_603345": _p(
        "A",
        (),
        "低客单速冻火锅料与米面主食刚需，在家做饭比例在通缩期反升且产线高度自动化，极强抗AI通缩能力。",
    ),
    "HK_00135": _p(
        "B",
        ("china_rigid_labor_policy",),
        "城市燃气与LNG物理管网刚需抗通缩，但央企背景受民生限价与稳就业/国企社会责任温和掣肘。",
    ),
    "HK_02388": _p(
        "C",
        ("retail_credit_default",),
        "香港本地按揭与中资对公信贷核心大行，若白领失业叠加香港写字楼空置恶化将推升不良拨备，且港股通税后息率逊于渣打/汇丰。",
    ),
    "CN_603444": _p(
        "C",
        ("ai_disintermediation", "phase2_automation"),
        "AI生成代码与美术素材引发中小游戏供给大爆炸，大幅压缩传统中型游戏研发商的内容壁垒与买量ROI。",
    ),
    "HK_06823": _p(
        "B",
        (),
        "香港固网宽带与通信刚需免疫AI替代，但高财务杠杆在欧美QE滞胀推升长端利率情景下存在再融资成本压制。",
    ),
    "HK_01698": _p(
        "C",
        ("ai_disintermediation", "middle_class_deflation"),
        "AI生成音乐降低版权稀缺性叠加字节汽水音乐免费分流，中产订阅提价空间受阻。",
    ),
    "CN_600285": _p(
        "A",
        (),
        "老龄化骨科外用OTC贴膏刚需，单盒几十元几乎免疫消费降级与医保控费，轻人工自动化生产稳健。",
    ),
    "HK_01378": _p(
        "B",
        ("us_qe_inflation_hedge",),
        "全球低成本电解铝霸主在欧美QE放水大宗通胀情景下具实物对冲属性，但受国内制造业周期波动与重资产折旧牵制。",
    ),
    "CN_600351": _p(
        "B",
        (),
        "儿科外用贴膏与基础普药需求刚性、不惧AI替代，核心短板是自身老品衰退而非AI冲击。",
    ),
    "HK_02688": _p(
        "B",
        (),
        "民企城市燃气物理管网抗AI，但工商业用气量在深度通缩制造业减速情景下略有拖累。",
    ),
    "AH_03288": _p(
        "A",
        (),
        "基础调味品刚需+极高自动化无人工厂，免疫AI就业与限裁员冲击，淘汰纯因高估低息。",
    ),
    "AH_00728": _p(
        "C",
        ("china_rigid_labor_policy",),
        "虽拥基础通信刚需与算力云，但作为超大型央企背负沉重稳就业/限裁员刚性人力成本与国家AIDC政策性重CapEx任务，分红易受政策让利挤压。",
    ),
    "CN_600900": _p(
        "A",
        (),
        "长江水电物理永续垄断+极低用工密度，是终极AI通缩防空洞（唯一硬伤是23x PE高估导致3.3%低息无赔率）。",
    ),
    "CN_600519": _p(
        "C",
        ("middle_class_deflation",),
        "商务宴请与中产政商消费高度绑定宏观就业与企业利润预期，在中国无UBI偏通缩情景下批价与社库承压。",
    ),
    "CN_600887": _p(
        "B",
        ("middle_class_deflation",),
        "基础白奶属民生刚需但高端常温奶/奶粉受中产缩水与出生率拖累，渠道价格战压制毛利。",
    ),
    "CN_000651": _p(
        "C",
        ("middle_class_deflation", "china_rigid_labor_policy"),
        "高度依赖国内单一空调市场且地方国资背景/庞大本土工厂用工包袱重，缺乏美的/海尔的海外QE缓冲与灵活出海产能。",
    ),
    "AH_01513": _p(
        "B",
        ("healthcare_fiscal_squeeze",),
        "处方药与原料药免疫AI直接替代，但受医保财政赤字控费与自身老品专利下滑压制。",
    ),
    "CN_000848": _p(
        "B",
        ("middle_class_deflation",),
        "低客单饮品免疫AI，但传统礼品场景在中国消费通缩与品类老化双重挤压下持续融冰。",
    ),
    "CN_600380": _p(
        "B",
        ("healthcare_fiscal_squeeze",),
        "呼吸吸入药免疫AI就业替代，淘汰主因是透支存量现金的不可持续高派息与医保集采压力。",
    ),
    # =========================================================================
    # Track 2: aidd (24 stocks)
    # =========================================================================
    "DE_EUZ": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "德国医用核素反应堆/GMP物理咽喉，治癌刚需+全球稀缺垄断拥欧美QE硬通胀定价权，且AI加速核药管线研发是纯粹需求乘数。",
    ),
    "KR_237690": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "韩国小核酸CDMO物理化学合成瓶颈，美元结算直吃欧美医药研发与QE流动性，完全独立于中国限裁员与就业通缩。",
    ),
    "AU_TLX": _p(
        "B",
        ("healthcare_fiscal_squeeze", "us_qe_inflation_hedge"),
        "前列腺癌等肿瘤诊疗刚需抗经济衰退且美元营收享欧美通胀顺价，仅需留意美欧财政紧张时医保对创新核药的报销谈判节奏。",
    ),
    "US_ALNY": _p(
        "B",
        ("healthcare_fiscal_squeeze", "us_qe_inflation_hedge"),
        "心脏病siRNA救命重磅药完全免疫就业波动，但美欧为UBI筹资可能扩大IRA药价谈判或对高盈利药企加税。",
    ),
    "CN_603259": _p(
        "B",
        ("us_qe_inflation_hedge",),
        "约八成美元海外收入天然对冲中国内需通缩，且民营极高人效管理；核心风险仍是中美地缘法案(BIOSECURE)而非国内就业。",
    ),
    "HK_02268": _p(
        "B",
        ("us_qe_inflation_hedge",),
        "全球ADC偶联药物理制造咽喉，客户高度国际化且吃全球抗癌新药爆发红利，仅受药明系地缘左尾限制仓位。",
    ),
    "US_RPRX": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "近百人极轻团队坐收35+重磅药终身销售抽成（90% EBITDA率）：零用工刚性、随欧美医药名义通胀自然提价，是终极QE抗滞胀+AI受益收税底座！",
    ),
    "CH_SFZN": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "瑞士/欧美高合规医药原料药与无菌制剂物理底座，受益欧美供应链回流与财政投资，几乎完全免疫AI失业冲击。",
    ),
    "US_IQV": _p(
        "B",
        ("white_collar_seat_risk",),
        "独家医疗真实世界数据壁垒极强，但传统按人头工时计费的临床CRO分部仍需警惕AI自动化压缩工时的过渡摩擦。",
    ),
    "HK_01763": _p(
        "B",
        ("china_rigid_labor_policy", "healthcare_fiscal_squeeze"),
        "中国反应堆核素物理垄断免疫AI替代，但中核央企身份在稳就业/限裁员与国企资本效率上存在天然刚性。",
    ),
    "US_GOOGL": _p(
        "B",
        ("us_qe_inflation_hedge",),
        "AI核心赢家且受益欧美QE/UBI名义广告流水托底，但作为超级科技巨头面临美国为UBI筹资加征AI暴利税与反垄断拆分的政治靶心。",
    ),
    "KR_207940": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "韩国超大分子生物药制造物理霸主，高自动化生物反应器几乎免疫AI替代并直接吃全球大药企美元长单。",
    ),
    "CH_BANB": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "瑞士纯多肽物理制造底座免疫AI就业崩盘，核心矛盾在口服小分子技术路线竞争与高CapEx。",
    ),
    "US_NVDA": _p(
        "C",
        ("ai_disintermediation",),
        "AI算力总龙头虽直吃AI资本开支，但在大规模失业引发的社会政治反噬中处于欧美AI暴利税、反垄断与地缘出口管制的第一政治靶心。",
    ),
    "HK_02269": _p(
        "B",
        ("us_qe_inflation_hedge",),
        "全球大分子生物药外包免疫AI替代，核心压制在于BIOSECURE地缘左尾与偏贵估值。",
    ),
    "HK_01548": _p(
        "B",
        (),
        "基因合成与CAR-T细胞疗法属前沿生命科学刚需，免疫就业通缩，主要矛盾在估值与地缘。",
    ),
    "US_VEEV": _p(
        "B",
        ("white_collar_seat_risk",),
        "药企合规临床/CRM系统锁定极深，但若药企借AI裁减医药代表，CRM按席位模块将面临温和增速天花板。",
    ),
    "CN_688690": _p(
        "A",
        (),
        "生物药色谱微球物理耗材卡脖子咽喉，完全免疫AI就业冲击，淘汰纯因56x高估。",
    ),
    "CH_LONN": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "瑞士生物药台积电物理护城河极深、免疫AI替代且享欧美美元/瑞郎硬定价权，淘汰纯因34x估值偏贵。",
    ),
    "CN_301080": _p(
        "A",
        (),
        "90%毛利重组蛋白科研耗材直接受益AI加速生物实验验证，免疫就业崩盘，淘汰纯因62x估值泡沫。",
    ),
    "US_DHR": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "全球生命科学仪器与生物工艺耗材霸主，高度免疫AI失业且具通胀顺价权，淘汰纯因26.5x PE配低增速。",
    ),
    "IN_DIVISLAB": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "印度非中原料药安全港免疫AI就业替代，淘汰纯因80x严重估值泡沫。",
    ),
    "US_RGEN": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "生物制药过滤耗材物理咽喉免疫AI失业，淘汰纯因70x+估值泡沫。",
    ),
    "US_WST": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "注射剂高端胶塞物理垄断霸主免疫AI失业与通缩，淘汰纯因39x高估。",
    ),
    # =========================================================================
    # Track 3: ai_knowledge (26 stocks)
    # =========================================================================
    "UK_LSEG": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "全球金融清算+33PB权威数据库：欧美QE放水直接扩大全球金融交易与名义资产规模，且借MCP协议向AI智能体按量收费，完美受益QE通胀与AI双顺风！",
    ),
    "CA_CSU": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "上千家市政/公用/交通/医疗刚需底层小软件按机构刚性收费且具年度通胀自动提价条款，AI恐慌反而帮它低价扫货并购，极度反脆弱。",
    ),
    "US_MSFT": _p(
        "B",
        ("white_collar_seat_risk", "us_qe_inflation_hedge"),
        "Azure云与AI底座直接受益AI浪潮并享全球美元通胀提价权；唯一二阶风险是企业大裁员压缩M365白领席位及欧美AI暴利税。",
        D("全球企业AI裁员30%致M365办公席位净萎缩+欧美加征AI暴利税", "ai_societal_shock", 0.18, 18.0, 0.0, "M365商业席位增速转负"),
    ),
    "CN_601965": _p(
        "A",
        (),
        "国家级汽车物理碰撞/智驾法定强检垄断：AI越普及检测越频密，且直吃中国逆周期汽车产业法规与公共安全支出；仅需微察央企用工效率。",
    ),
    "NL_ADYEN": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "全球企业级跨境支付按名义交易额(TPV)抽佣：欧美QE放水与UBI直接发钱将推高大众基础消费的名义支付流水，天然具备抗法币贬值通胀收税属性！",
    ),
    "DE_NEM": _p(
        "B",
        ("white_collar_seat_risk", "us_qe_inflation_hedge"),
        "建筑BIM法规签字记录系统受物理工程与欧美基建QE托底，但设计院用AI提效缩编初级建筑绘图员仍存在中长期席位温和压制。",
        D("设计院借AI大幅裁减初级建筑绘图员导致欧美BIM桌面席位增速放缓", "ai_societal_shock", 0.18, 18.0, 0.0, "ARR增速跌破13%"),
    ),
    "US_ICE": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "纽交所+全球能源期货清算+全美按揭底层软件：欧美QE放水、通胀滞胀与利率剧烈波动反而引爆能源期货与债市交易清算天量，是绝佳QE对冲铁轨！",
    ),
    "US_SNPS": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "芯片流片物理级EDA签核霸主，完全免疫白领就业崩盘与消费通缩，核心变量仅在中美半导体管制与并购去杠杆。",
    ),
    "UK_WISE": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "央行直连跨境名义资金流水按额收费，欧美QE与全球资金跨币种避险流动反增汇兑量，极低人工密度无刚性包袱。",
    ),
    "HK_00700": _p(
        "B",
        ("china_rigid_labor_policy", "middle_class_deflation"),
        "微信国民级生态+游戏口红效应极强，但作为中国最大互联网平台面临国内偏通缩广告预算承压与“稳就业/反算法监管”双重政策温和牵制。",
    ),
    "US_TOST": _p(
        "B",
        ("us_qe_inflation_hedge",),
        "美国餐饮物理POS按名义餐费抽佣：美国UBI发钱与通胀反而托底平价快餐名义GTV流水，且帮助餐厅自动化降人工成本。",
    ),
    "US_INTU": _p(
        "C",
        ("ai_disintermediation", "white_collar_seat_risk"),
        "虽然QuickBooks中小企业财税记录壁垒深，但个人报税TurboTax直面通用AI代理与政府免费报税去中介化冲击，叠加中小白领创业周期波动。",
    ),
    "US_UBER": _p(
        "C",
        ("phase2_automation", "ai_disintermediation"),
        "欧美UBI托底出行与外卖频次，但阶段2面临Waymo/Tesla独立Robotaxi网络绕开聚合平台的终极自动化替代左尾。",
    ),
    "US_RDDT": _p(
        "C",
        ("ai_disintermediation",),
        "手握稀缺人类真实语料，但在大规模AI内容泛滥时代高度暴露于Google零点击旁路与AI垃圾帖污染社区信任危机。",
    ),
    "US_SPGI": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "信用评级+标普指数+普氏能源定价基准：欧美QE放水直接扩大发债再融资规模与指数AUM，近乎完美抗滞胀与抗AI冲击（仅等回调买点）。",
    ),
    "CA_WSP": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "持证工程师法定签字+北美电网与AIDC电力基建工程：欧美大规模失业时政府财政基建兜底反而引爆其工程订单，极度抗AI冲击！",
    ),
    "US_META": _p(
        "B",
        ("us_qe_inflation_hedge",),
        "欧美QE/UBI托底社交电商广告名义投放，但高额CapEx+SBC叠加欧美AI暴利税与未成年人监管压制风险调整赔率。",
    ),
    "CN_688188": _p(
        "A",
        (),
        "激光切割运动控制+AI免示教智能焊接正是阶段2制造业自动化的卖铲子赢家，几乎免疫白领就业崩盘（仅估值28x偏贵）。",
    ),
    "US_NOW": _p(
        "C",
        ("white_collar_seat_risk", "ai_disintermediation"),
        "传统企业ITSM工单席位直面企业大裁员缩席位与模型原生Agent抢夺编排层的双重夹击。",
    ),
    "US_CDNS": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "芯片物理签核EDA双寡头，免疫AI就业与通缩，淘汰纯因31x PE较新思贵。",
    ),
    "US_SHOP": _p(
        "B",
        ("us_qe_inflation_hedge",),
        "欧美UBI发钱托底中小电商名义GMV，但76x高估值在QE滞胀推升长端利率时杀估值风险极大。",
    ),
    "CN_301269": _p(
        "A",
        (),
        "国产芯片EDA硬铁轨受国家自主可控财政强兜底，免疫AI失业，淘汰纯因36x PS泡沫。",
    ),
    "US_NET": _p(
        "C",
        (),
        "业务卡位AI边缘推理，但210x PE在欧美QE滞胀引发长端利率波动与AI暴利税情景下估值泡沫极度脆弱。",
    ),
    "US_PLTR": _p(
        "C",
        (),
        "AI政企操作系统赢家，但105x PE长久期泡沫在滞胀高利率+政治审查反噬下下行方差极高。",
    ),
    "US_CRWD": _p(
        "C",
        ("white_collar_seat_risk",),
        "AI安全刚需但部分按终端设备/员工数计费，叠加175x PE极致泡沫在滞胀利率周期中极度脆弱。",
    ),
    "US_PANW": _p(
        "C",
        (),
        "网络安全刚需但108x PE透支多年增长，欧美QE滞胀期高久期泡沫股杀估值最狠。",
    ),
    # =========================================================================
    # Track 4: flagship_ah (28 stocks)
    # =========================================================================
    "CN_600872_F": _p(
        "A",
        (),
        "十元级厨邦基础酱油调味品刚需，中国偏通缩环境下“在家做饭”反增家庭消费量，且酿造产线高度自动化，极度抗AI就业与通缩冲击。",
    ),
    "CN_002003_F": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "全球服装拉链纽扣隐形冠军（越南/孟加拉双基地+欧美大牌订单）：直接受益欧美QE/UBI大众服饰需求托底，且借自动化制造降本持续抢占YKK份额。",
    ),
    "HK_02378_F": _p(
        "C",
        ("retail_credit_default", "middle_class_deflation"),
        "泛亚中产储蓄与保障型寿险高度依赖香港及亚洲白领中产持续缴费能力，AI白领失业潮将引发新单减速与退保压力（部分由东南亚/印度人口红利对冲）。",
        D("亚洲白领失业潮导致中产寿险新单放缓与退保率上升", "ai_societal_shock", 0.20, 24.0, 14.0, "亚洲NBV增速跌破个位数或退保率跳升"),
    ),
    "HK_03339_F": _p(
        "B",
        ("us_qe_inflation_hedge",),
        "工程机械早周期复苏+电动装载机出海：中国应对失业历来加码逆周期基建且海外新兴市场基建需求对冲内需，仅受重周期波动影响。",
    ),
    "HK_00855_F": _p(
        "A",
        (),
        "60余座城市居民供水特许经营垄断+管道直饮水：无论AI造成多大就业波动、无论通缩还是通胀，居民每日用水刚需固若金汤，终极物理防空洞！",
    ),
    "CN_600566_F": _p(
        "A",
        (),
        "儿科刚需中成药（蒲地蓝/小儿豉翘）+117.6亿类现金零负债：儿童感冒发烧绝不受白领失业或通缩影响，叠加百亿净现金几乎零通缩杠杆风险。",
    ),
    "CN_002901_F": _p(
        "B",
        ("healthcare_fiscal_squeeze",),
        "骨科创伤与脊柱手术属强医疗刚需且集采已彻底出清，欧美出口带来美元增量；仅需留意国内医保财政吃紧时的二阶控费节奏。",
    ),
    "HK_01651_F": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "精密数控走心机直接切入AI服务器液冷接头与人形机器人行星滚柱丝杠加工——阶段2具身机器人越普及，它的精密机床卖得越爆，是终极AI自动化卖铲子！",
    ),
    "CN_002315_F": _p(
        "C",
        ("ai_disintermediation",),
        "短期靠“AI麦可”提ARPU表现亮眼，但中长期若海外采购商普遍使用开源AI智能体绕开B2B黄页直接对接中国工厂，信息撮合平台面临去中介化隐患。",
        D("海外采购商AI智能体绕开B2B平台直连中国工厂引发去中介化", "ai_societal_shock", 0.22, 28.0, 16.0, "中国制造网付费会员数连续两季环比净流失"),
    ),
    "CN_300573_F": _p(
        "C",
        ("middle_class_deflation",),
        "院外自费低浓度阿托品滴眼液属典型中产子女消费医疗：在中国无UBI偏通缩情景下，中产家庭对非救命自费长期用药的续购意愿会明显承压。",
        D("中国无UBI中产收入缩水压制院外自费近视滴眼液渗透与续购斜率", "ai_societal_shock", 0.20, 22.0, 10.0, "院外互联网医院处方增速明显滑坡"),
    ),
    "CN_600309_F": _p(
        "B",
        ("us_qe_inflation_hedge",),
        "全球40%+份额MDI化工霸主在欧美QE再通胀期享大宗顺价红利且CapEx骤降42%释放FCF，唯国企背景与高短债在深度通缩期需防财务杠杆压制。",
    ),
    "CN_300750_F": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "全球AI算力储能+电动车电池绝对霸主，直吃欧美QE基建与AIDC电力刚需，极高自动化产线几乎免疫限裁员与就业通缩。",
    ),
    "CN_300037_F": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "半导体含氟冷却液（AI数据中心/芯片刚需）+出清后电解液龙头，技术密集极低用工刚性，免疫AI失业与国内通缩。",
    ),
    "HK_00700_F": _p(
        "B",
        ("china_rigid_labor_policy", "middle_class_deflation"),
        "微信生态与游戏口红效应筑底，11.5x PE已计价悲观预期，仅需防范中国大平台稳就业与广告通缩带来的二阶温和拖累。",
    ),
    "CN_600989_F": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "民营煤化工成本最左端霸主：欧美QE推升国际油价时油煤价差反而暴扩，且极高自动化园区几乎不受限裁员人工包袱拖累。",
    ),
    "CN_603871_F": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "非洲刚果(金)铜钴矿跨境BOT公路与中蒙口岸物理收费站：美元计价大宗资源过路费天然对冲QE通胀与中国内需通缩。",
    ),
    "HK_03606_F": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "全球汽玻绝对霸主（美国俄亥俄本土产线+38.6%高毛利）：吃欧美QE/UBI汽车消费托底且是智能工厂自动化降本赢家，高度免疫AI就业冲击。",
    ),
    "AH_000333_F": _p(
        "A",
        ("us_qe_inflation_hedge",),
        "民营高自动化出海白电+AIDC液冷，直吃欧美QE消费与自动化降本双红利。",
    ),
    "CN_002415_F": _p(
        "B",
        ("china_rigid_labor_policy",),
        "观澜AI工业大模型与机器视觉顺应自动化浪潮，但央企控股背景叠加庞大研发/政企团队在中国稳就业周期中人力刚性略高于纯民企。",
    ),
    "CN_600267_F": _p(
        "B",
        ("china_rigid_labor_policy", "healthcare_fiscal_squeeze"),
        "瘦身清零债务后底盘扎实、宠物药具情绪消费韧性，但地方国企身份在深度失业期仍具一定稳就业人员刚性与集采压制。",
    ),
    "CN_002372_F": _p(
        "B",
        ("middle_class_deflation",),
        "PPR家装水管“友好中介+低占比关键部件”+零负债22亿现金极其稳健；唯二手房翻新节奏在中国无UBI偏通缩下可能拉长复苏周期。",
    ),
    "HK_09987_F": _p(
        "C",
        ("middle_class_deflation", "china_rigid_labor_policy"),
        "国内餐饮消费降级与数十万门店用工社保刚性并存，需借加盟化转嫁人力成本。",
    ),
    "HK_03690_F": _p(
        "D",
        ("china_rigid_labor_policy", "middle_class_deflation"),
        "数百万骑手用工生态最直接处于中国“稳就业/强制全员社保/反算法剥削”政策监管核心，叠加餐饮通缩与补贴战，AI提效极难留存为股东利润。",
    ),
    "HK_00639_F": _p(
        "B",
        ("us_qe_inflation_hedge",),
        "净现金焦煤资源堡垒享全球QE实物通胀对冲，但受国内钢铁需求通缩牵制。",
    ),
    "CN_688617_F": _p(
        "B",
        ("healthcare_fiscal_squeeze",),
        "电生理心脏介入属强生命刚需免疫AI就业替代，淘汰纯因41.5x高估与医保控费敏感度。",
    ),
    "HK_09633_F": _p(
        "A",
        (),
        "两元包装水与无糖茶饮属极致低客单刚需+高度自动化无人灌装产线，免疫AI就业与限裁员，淘汰纯因28x PE与水价战。",
    ),
    "HK_00388_F": _p(
        "B",
        ("us_qe_inflation_hedge",),
        "香港唯一证券清算所受益全球QE放水带来的跨境资金回流与成交活跃，但23x高基数PE下买方赔率不足。",
    ),
    "CN_600519_F": _p(
        "C",
        ("middle_class_deflation",),
        "商务宴请与中产高端酒在中国偏通缩无UBI环境下批价承压，23.3x PE缺乏赔率。",
    ),
}


def apply_ai_societal_overlay(
    track_id: str,
    config: SleeveConfig,
    candidates: tuple[CandidateScenarioInput, ...],
    base_stress_shocks: tuple[tuple[str, str, dict[str, float]], ...],
) -> tuple[
    SleeveConfig,
    tuple[CandidateScenarioInput, ...],
    tuple[tuple[str, str, dict[str, float]], ...],
]:
    """Enrich SleeveConfig, candidates, and stress tests with IQS v4.1.0 AI societal shock calibration."""
    new_cfg = replace(
        config,
        max_secondary_factor_caps=TRACK_SECONDARY_CAPS.get(track_id, ()),
    )
    enriched: list[CandidateScenarioInput] = []
    for c in candidates:
        prof = AI_SHOCK_PROFILES.get(c.uid)
        assert prof is not None, f"Missing AI societal shock profile for {c.uid}"
        downs = c.downside_scenarios
        extra = prof["extra_downside"]
        if extra is not None:
            downs = (*downs, extra)
        enriched.append(
            replace(
                c,
                downside_scenarios=downs,
                secondary_factors=prof["factors"],
                ai_shock_grade=prof["grade"],
                ai_shock_note=prof["note"],
            )
        )
    all_shocks = (*base_stress_shocks, *AI_STRESS_SHOCKS_BY_TRACK.get(track_id, ()))
    return new_cfg, tuple(enriched), all_shocks
