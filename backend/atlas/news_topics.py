"""Local, literal headline classification. A topic never grants an impact or a rating."""

import re
import unicodedata

# Order gives narrow events precedence over a company, country or venue mention.
# The first piece of supporting text is surfaced alongside the label.
RULES = (
    (
        "SECURITY",
        "网络与链上安全",
        "网络攻击 黑客攻击 黑客入侵 漏洞利用 安全漏洞 私钥泄露 遭黑客 合约漏洞 资金被盗 链上被盗 代币被盗 遭盗币 数据泄露 勒索软件 钓鱼攻击 cyberattack ransomware hacked exploit",
    ),
    (
        "TRADE",
        "贸易政策",
        "反倾销 关税 出口管制 出口禁令 进口禁令 出口限制 进口限制 出口许可 贸易协定 贸易谈判 贸易战 tariff tariffs",
    ),
    (
        "PRICES",
        "通胀与物价",
        "CPI PCE PPI 消费者物价 生产者物价 居民消费价格 消费者价格 生产者价格 核心通胀 通胀率 物价指数 通胀 Inflation",
    ),
    (
        "LABOR",
        "就业数据",
        "非农 初请失业 续请失业 申领失业金 申请失业金 失业率 就业人数 薪资增速 小时工资 就业数据 职位空缺 劳动力参与率 JOLTS payrolls nonfarm payroll unemployment",
    ),
    (
        "OUTPUT",
        "经济增长与景气",
        "GDP PMI 国内生产总值 采购经理人 制造业指数 工业产出 工业增加值 耐用品订单 零售销售 消费者信心 消费者信心指数 社会消费品零售 进出口数据 贸易帐 贸易账 商业景气指数 经济景气指数 经济增长率",
    ),
    (
        "RATES",
        "政策利率",
        "利率决议 政策利率 基准利率 利率目标 降息 加息 减息 降准 逆回购 联邦基金利率 点阵图 货币政策会议纪要 公开市场委员会 FOMC rate-cut",
    ),
    (
        "OIL_BALANCE",
        "能源库存",
        "原油库存 汽油库存 成品油库存 天然气库存 原油储备 取暖油库存 馏分油库存 库欣原油",
    ),
    (
        "EARNINGS",
        "财报与指引",
        "财报 业绩预告 业绩快报 业绩指引 盈利预测 业绩展望 收入指引 收入预期 营收 净利润 每股收益 单季利润 净亏损 扭亏为盈 财季收入 revenue earnings EPS",
    ),
    (
        "DEALS",
        "收购与重组",
        "资产重组 并购 要约收购 收购股权 收购股份 拟收购 将收购 反垄断审查 合并交易 merger acquisition",
    ),
    (
        "CAPITAL",
        "融资与股东动向",
        "定向增发 增持股份 减持股份 股东减持 股东增持 首次公开募股 发行股份 股份回购 回购股份 股息 分红 股权激励 增发股票 上市申请 IPO 可转债 股票回购 融资轮 完成融资 轮融资",
    ),
    (
        "ESTIMATE",
        "机构评级",
        "目标价 目标股价 上调评级 下调评级 维持评级 首次覆盖 买入评级 卖出评级 中性评级 增持评级",
    ),
    (
        "CRYPTO_VENUE",
        "加密交易平台",
        "永续合约 币安 Binance Bybit Binance Coinbase Hyperliquid 链上合约 合约下架 合约上线 币币交易 代币上架",
    ),
    (
        "CRYPTO",
        "加密资产",
        "比特币 以太坊 以太币 稳定币 加密市场 加密货币 数字货币 数字资产 链上钱包 加密资产 DeFi Web3 BTC ETH USDT USDC Bitcoin Ethereum Solana 代币解锁 链上数据显示 NFT 山寨币 XRP",
    ),
    (
        "BONDS",
        "债券与收益率",
        "美债 国债 债券收益率 公债收益率 政府债券 主权债 期限利差 收益率曲线 长债收益率 短债收益率 TIPS Treasuries",
    ),
    (
        "METALS",
        "贵金属",
        "黄金 白银 金价 银价 现货铂金 现货钯金 贵金属 伦敦金 纽约金 沪金 沪银 金银比 XAU XAG XAUUSD XAGUSD",
    ),
    (
        "ENERGY",
        "能源与原油",
        "原油 油价 油轮 产油国 天然气 成品油 石油 油田 炼油厂 液化气 汽油期货 柴油期货 油气设施 OPEC WTI Brent LNG",
    ),
    (
        "FX",
        "外汇与汇率",
        "美元指数 美元兑 汇率 人民币兑 人民币中间价 离岸人民币 外汇储备 日元兑 欧元兑 英镑兑 外汇市场 外汇干预 非美货币 汇市 美元走强 美元走弱 日元升值 日元贬值 USDJPY EURUSD DXY",
    ),
    (
        "INDEX",
        "股票指数",
        "标普500 标普指数 纳指 纳斯达克综合指数 纳斯达克指数 纳斯达克100 道指 道琼斯 美股三大指数 美股股指 斯托克 上证指数 沪指 沪深300 深成指 创业板指 科创50 日经225 东证指数 恒指 恒生指数 恒生科技 富时100 DAX KOSPI 股指期货 VIX",
    ),
    (
        "MATERIALS",
        "工业品与农产品",
        "伦铜 伦铝 沪铜 沪铝 沪镍 铜价 铝价 铜期货 铁矿石 螺纹钢 碳酸锂 焦炭 焦煤 稀土 玉米期货 大豆期货 棕榈油期货 小麦期货 豆粕 伦敦金属交易所 LME 现货铜",
    ),
    (
        "CENTRAL_BANK",
        "央行动态",
        "美联储 欧洲央行 欧央行 日本央行 日本银行 英国央行 加央行 瑞士央行 澳洲联储 新西兰联储 央行行长 中国央行 中国人民银行 货币政策 央行公布 央行副行长 Fed BOJ ECB",
    ),
    (
        "GEO",
        "地缘与外交",
        "军事冲突 军事行动 战斗机 无人机袭击 空袭 导弹 拦截 停火 停战 战事 战争 防空 军方 武装冲突 袭击 美军 以军 俄军 乌军 国防部 外交部 外交部长 总统与 和谈 和平协议 制裁措施 军援 核谈判 霍尔木兹 海峡封锁 谈判代表 北约 停火协议 人质 加沙 黎巴嫩南部 胡塞武装",
    ),
    (
        "COMPUTE",
        "芯片与算力",
        "英伟达 NVIDIA NVDA 黄仁勋 台积电 TSMC 半导体 芯片 晶圆 代工厂 显卡 光刻机 存储器 内存价格 SK海力士 海力士 三星电子 美光科技 GPU HBM 算力 数据中心 AMD 博通 英特尔 高通 人工智能基础设施",
    ),
    (
        "AI",
        "人工智能",
        "OpenAI Anthropic Claude ChatGPT Gemini DeepSeek 人工智能 大模型 AI 智能体 生成式模型 基础模型 机器学习",
    ),
    (
        "TRANSPORT",
        "汽车与出行",
        "特斯拉 Tesla TSLA 电动汽车 新能源汽车 自动驾驶 新车交付 乘用车 汽车销量 汽车制造商 比亚迪 无人驾驶 Robotaxi",
    ),
    (
        "SPACE",
        "航天与卫星",
        "SpaceX Starlink 火箭发射 卫星发射 商业航天 星链 航天器 运载火箭",
    ),
    (
        "ROBOT",
        "机器人与自动化",
        "人形机器人 机器人 工业自动化 协作机械臂 具身智能 工业母机",
    ),
    (
        "HEALTH",
        "医药与生物科技",
        "新药获批 药品审批 临床试验 药监局 获批适应症 临床研究 FDA 生物制药 制药公司 医疗器械",
    ),
    (
        "TECH",
        "科技企业",
        "苹果公司 苹果股价 苹果发布 苹果产业链 亚马逊 谷歌 微软 甲骨文 阿里巴巴 腾讯控股 字节跳动 百度公司 小米集团 Meta AAPL GOOG GOOGL MSFT ORCL AMZN CoreWeave Azure",
    ),
    (
        "REGULATION",
        "监管与法规",
        "证监会 金融监管 交易委员会 监管机构 监管部门 证券监管 财政部发布 反垄断 金融监督管理 交易所公告 监管政策 上市规则 行政处罚 监管调查 CFTC SEC 司法部 起诉",
    ),
    (
        "PUBLIC",
        "财政与政治",
        "总统选举 内阁 大选 政府停摆 联邦预算 预算案 财政赤字 财政支出 债务上限 参议院 众议院 议会投票 财政政策 签署法案 财长 白宫发言人",
    ),
    (
        "PROPERTY",
        "房地产",
        "住房开工 新屋开工 新屋销售 成屋销售 待售房屋 房价指数 房贷利率 房地产 住房抵押贷款 商品房销售",
    ),
    (
        "FUNDS",
        "资金流与基金",
        "ETF 资金净流入 资金净流出 净申购 净赎回 北向资金 南向资金 主力资金 公募基金 共同基金 基金持仓 对冲基金",
    ),
    (
        "FUTURES",
        "期货市场",
        "期货主力 主力合约 国内期货 期货市场 持仓变动 交易保证金 期货交易 期货涨 期货跌 期货收盘 期货开盘 持仓量",
    ),
    (
        "EQUITIES",
        "股票市场",
        "美股盘前 美股盘后 美股开盘 美股收盘 美股异动 A股开盘 A股收盘 港股开盘 港股收盘 A股异动 涨停板 盘中涨超 盘中跌超 股票停牌 继续停牌 复牌 盘前涨 盘前跌 盘初涨 盘初跌 股价 股票交易 港股科技股",
    ),
    (
        "FIRM",
        "公司动态",
        "上市公司 董事会公告 公司公告 子公司 股份有限公司 控股股东 公司发布公告 公司披露 公司宣布 法定代表人 证券代码 公司拟 重大合同 控制权变更 公司董事 股东大会 公司股东 盘后公告 签订合同 公司签署 公司收到",
    ),
    (
        "DIPLOMACY",
        "国际事务",
        "俄罗斯总统 乌克兰总统 乌克兰局势 伊朗总统 伊朗外长 伊朗核问题 伊核协议 以色列总理 以色列总统 美国总统 总统特朗普 英国首相 美国国务卿 欧盟委员会 国际原子能机构 联合国安理会 外长会晤 外交关系 双边关系 国际关系 两国领导人 访问美国 外交使团 战略伙伴关系",
    ),
    (
        "CREDIT",
        "信贷与流动性",
        "银行间 市场利率 抵押贷款 贷款利率 新增贷款 贷款余额 社会融资 融资成本 借贷成本 货币供应 shibor SOFR 同业拆借 隔夜回购",
    ),
    (
        "WATCH",
        "市场盘点",
        "市场要闻 要闻速递 财经日历 期货热点追踪 今日市场关注 数据一览 重要数据一览 早盘回顾 午盘回顾 收盘综述 风险提示汇总 机构观点汇总 重点关注 金十图示 金十数据整理 今日重要事件",
    ),
)


def index_words(entries):
    buckets = {}
    for priority, (code, label, terms) in enumerate(entries):
        for word in terms.split():
            token = word.lower()
            assert len(token) >= 2
            buckets.setdefault(token[:2], []).append((token, priority, code, label))
    for options in buckets.values():
        options.sort(key=lambda item: (item[1], -len(item[0])))
    return buckets


TOPIC_INDEX = index_words(RULES)
BRACKET = re.compile(r"^\s*【([^】]{2,320})】")
ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def headline(text):
    # A long article may cite a different issue in the last paragraph.
    # The category and its short evidence always come from the headline.
    raw = text[:480]
    match = BRACKET.match(raw)
    return match[1] if match else raw[:164]


def _word(ch):
    return ch.isascii() and (ch.isalnum() or ch == "_")


def matches(raw, index):
    normalized = unicodedata.normalize("NFKC", raw)
    if len(normalized) != len(raw):
        normalized = raw
    text = normalized.translate(ASCII_LOWER)
    for start in range(len(text) - 1):
        candidates = index.get(text[start : start + 2])
        if not candidates:
            continue
        for token, priority, code, label in candidates:
            if not text.startswith(token, start):
                continue
            end = start + len(token)
            if _word(token[0]) and start and _word(text[start - 1]):
                continue
            if _word(token[-1]) and end < len(text) and _word(text[end]):
                continue
            yield priority, code, label, raw[start:end]


def headline_topic(title):
    winner = min(
        matches(headline(title), TOPIC_INDEX),
        key=lambda p: p[0],
        default=(None, None, "新闻", None),
    )
    return winner[1:]


# A compact second dictionary is used only when forming historical comparison sets.
# Unknown jurisdictions, multiple issuers and editorial roundups cannot form a cohort.
ANCHORS = index_words(
    (
        ("area", "美国", "美国 美联储 FOMC Fed 美债"),
        ("area", "欧元区", "欧洲央行 欧央行 欧元区 ECB"),
        ("area", "日本", "日本 日银 BOJ"),
        ("area", "英国", "英国 英央行"),
        ("area", "中国", "中国 中国人民银行"),
        ("area", "澳大利亚", "澳大利亚 澳洲联储"),
        ("area", "加拿大", "加拿大 加央行"),
        ("area", "德国", "德国"),
        ("area", "法国", "法国"),
        ("area", "瑞士", "瑞士"),
        ("area", "印度", "印度"),
        ("area", "韩国", "韩国"),
        ("issuer", "英伟达", "英伟达 NVIDIA NVDA"),
        ("issuer", "美光", "美光科技 美光公司 MU"),
        ("issuer", "特斯拉", "特斯拉 Tesla TSLA"),
        ("issuer", "台积电", "台积电 TSMC"),
        ("issuer", "Meta", "Meta 脸书"),
        ("issuer", "苹果", "苹果公司 AAPL"),
        ("issuer", "亚马逊", "亚马逊 AMZN"),
        ("issuer", "微软", "微软 MSFT"),
        ("issuer", "谷歌", "谷歌 GOOG GOOGL"),
        ("issuer", "博通", "博通 AVGO"),
        ("issuer", "AMD", "超威半导体 AMD"),
        ("issuer", "甲骨文", "甲骨文 ORCL"),
        ("series", "CPI", "CPI 消费者物价 消费者价格 居民消费价格"),
        ("series", "PCE", "PCE 个人消费支出价格"),
        ("series", "PPI", "PPI 生产者价格 生产者物价"),
        ("series", "PMI", "PMI 采购经理人"),
        ("series", "GDP", "GDP 国内生产总值"),
        ("series", "初请", "初请失业 首次申领失业金"),
        ("series", "续请", "续请失业 持续申领失业金"),
        ("series", "失业率", "失业率"),
        ("series", "非农", "非农 nonfarm"),
        ("series", "JOLTS", "JOLTS 职位空缺"),
        ("series", "零售", "零售销售"),
        ("series", "工业产出", "工业产出 工业增加值"),
        ("series", "利率决议", "利率决议 宣布降息 宣布加息 维持利率"),
        ("energy", "天然气库存", "天然气库存"),
        ("energy", "原油库存", "原油库存"),
        ("energy", "汽油库存", "汽油库存"),
        ("provider", "EIA", "EIA 能源信息署"),
        ("provider", "API", "API 美国石油学会"),
        ("estimate", "目标价", "目标股价 目标价"),
    )
)

MACRO_CASES = {"PRICES", "LABOR", "OUTPUT", "RATES"}
SUBTYPES = (
    ("核心", "核心"),
    ("初值", "初值"),
    ("终值", "终值"),
    ("修正", "修正"),
    ("同比", "同比"),
    ("年率", "同比"),
    ("环比", "环比"),
    ("月率", "环比"),
    ("非制造业", "非制造业"),
    ("服务业", "服务业"),
    ("制造业", "制造业"),
)
EXCLUDE = re.compile(
    r"盘点|一览|整理|图示|预测|有望|将公布|将于|即将|公布前|前瞻|据传|传闻|据悉|可能|料将|预计|尚未|尚无|并未|否认|不实|或将|市场押注|[?？]"
)


def peer_label(title):
    """Require a matching topic and one explicitly named issuer or economic series."""
    raw = headline(title)
    code, _, _ = headline_topic(title)
    if code not in MACRO_CASES and code not in {"OIL_BALANCE", "EARNINGS", "ESTIMATE"}:
        return None
    if EXCLUDE.search(raw):
        return None
    anchors = {}
    for _, group, name, _ in matches(raw, ANCHORS):
        anchors.setdefault(group, set()).add(name)

    def only(group):
        values = anchors.get(group, ())
        return next(iter(values)) if len(values) == 1 else None

    if code in MACRO_CASES:
        area, series = only("area"), only("series")
        if not area or not series:
            return None
        if series != "利率决议" and not re.search(
            r"\d+(?:[.,]\d+)?\s*(?:[%％]|万?人|万?亿|点|个|美元|欧元)|前值|录得|终值|初值|公布值",
            raw,
        ):
            return None
        if "预期" in raw and "前值" not in raw and "公布" not in raw:
            return None
        if series == "利率决议" and not re.search(
            r"宣布|维持|公布|决议[:：]|降息\d|加息\d", raw
        ):
            return None
        effects = []
        for term, kind in SUBTYPES:
            if term == "制造业" and "非制造业" in raw:
                continue
            if term in raw and kind not in effects:
                effects.append(kind)
        return " · ".join([area, series, *effects])
    if code == "OIL_BALANCE":
        if not re.search(r"前值|录得|\d+\s*万?桶|\d+\s*亿?立方英尺", raw):
            return None
        collection, commodity = only("provider"), only("energy")
        if collection and commodity:
            return collection + " · " + commodity
    issuer = only("issuer")
    if not issuer or code not in {"EARNINGS", "ESTIMATE"}:
        return None
    if code == "ESTIMATE" and not only("estimate"):
        return None
    if code == "EARNINGS" and re.search(r"指引|展望|预告|预期|预测", raw):
        return None
    return issuer + " · " + ("财报" if code == "EARNINGS" else "目标价")
