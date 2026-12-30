<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/wordmark-dark.svg">
    <img src="docs/wordmark.svg" width="280" alt="Atlas Terminal">
  </picture>
</h1>

<p align="center"><strong>自托管的 Binance U 本位永续合约交易终端</strong><br>在同一个终端看行情、读消息、收提醒。AI 帮你解读 K 线、筛选重要事件，生成盘前简报。</p>
<p align="center"><a href="docs/FEATURES.md">完整功能清单</a>　·　<a href="#quick-start">快速开始</a>　·　<a href="docs/AI-SETUP.md">交给 AI 配置</a>　·　<a href="docs/API.md">接口文档</a>　·　<a href="README.md">English</a></p>

<p align="center"><sub>以下演示中的数据和消息均为虚构。</sub></p>

### 行情与图表

<table>
<tr>
<td width="33%" valign="top"><a href="assets/readme/overview.gif"><img src="assets/readme/overview.gif" width="100%" alt="市场总览"></a><br><strong>市场总览</strong><br>把合约涨跌、资金费率和宏观指数放在一起，快速看出哪些市场正在走强，哪些合约出现异动。</td>
<td width="33%" valign="top"><a href="assets/readme/candles.gif"><img src="assets/readme/candles.gif" width="100%" alt="合约 K 线"></a><br><strong>合约 K 线</strong><br>在不同周期的 K 线上对照成交量、技术指标和相关消息，了解价格在事件前后如何变化。</td>
<td width="33%" valign="top"><a href="assets/readme/analysis.gif"><img src="assets/readme/analysis.gif" width="100%" alt="AI 解图"></a><br><strong>AI 解图</strong><br>AI 结合量价和技术指标解读走势，直接在图上标出支撑、阻力和潜在形态，帮你找到值得关注的价位。</td>
</tr>
</table>

### 消息与回顾

<table>
<tr>
<td width="33%" valign="top"><a href="assets/readme/news.gif"><img src="assets/readme/news.gif" width="100%" alt="信息中心"></a><br><strong>信息中心</strong><br>AI 汇总新闻和 X 动态，提取配图要点，给消息分类、评分并匹配合约，方便按合约查看重要消息。</td>
<td width="33%" valign="top"><a href="assets/readme/recap.gif"><img src="assets/readme/recap.gif" width="100%" alt="离开回顾"></a><br><strong>离开回顾</strong><br>AI 帮你梳理离开期间的重要消息，结合合约涨跌和原始报道，快速补上错过的市场变化。</td>
<td width="33%" valign="top"><a href="assets/readme/premarket.gif"><img src="assets/readme/premarket.gif" width="100%" alt="AI 盘前简报"></a><br><strong>AI 盘前简报</strong><br>AI 合并重复报道，结合量价和持仓变化生成简报，梳理市场分歧与开盘后值得关注的合约。</td>
</tr>
</table>

### 市场监控与分析

<table>
<tr>
<td width="33%" valign="top"><a href="assets/readme/whales.gif"><img src="assets/readme/whales.gif" width="100%" alt="巨鲸动向"></a><br><strong>巨鲸动向</strong><br>对比大额成交中的开仓、加仓和减仓，了解巨鲸近期的多空倾向。</td>
<td width="33%" valign="top"><a href="assets/readme/cross.gif"><img src="assets/readme/cross.gif" width="100%" alt="跨资产联动"></a><br><strong>跨资产联动</strong><br>用相关性矩阵筛选走势相近或相反的合约，叠加价格曲线，观察它们何时开始背离。</td>
<td width="33%" valign="top"><a href="assets/readme/alerts.gif"><img src="assets/readme/alerts.gif" width="100%" alt="智能预警"></a><br><strong>智能预警</strong><br>在 K 线上标记价位，或直接告诉 AI 想跟踪的条件。关闭浏览器后，服务器仍会继续监控。</td>
</tr>
</table>

### 交易员追踪与仓位分析

<table>
<tr>
<td width="33%" valign="top"><a href="assets/readme/traders.gif"><img src="assets/readme/traders.gif" width="100%" alt="X 交易员追踪"></a><br><strong>X 交易员追踪</strong><br>AI 从 X 原帖和截图中提取持仓与交易计划，按时间整理仓位变化，方便回看原文。</td>
<td width="33%" valign="top"><a href="assets/readme/heat.gif"><img src="assets/readme/heat.gif" width="100%" alt="清算热力图"></a><br><strong>清算热力图</strong><br>结合标记价格和持仓量，估算多空仓位的潜在清算价带，观察风险集中在哪些价格附近。</td>
<td width="33%" valign="top"><a href="assets/readme/portfolio.gif"><img src="assets/readme/portfolio.gif" width="100%" alt="资产与持仓"></a><br><strong>资产与持仓</strong><br>在只读账户看板上查看权益、持仓和浮动盈亏，结合净收益曲线回顾不同周期的表现。</td>
</tr>
</table>

### 服务器状态与 Telegram 提醒

<table>
<tr>
<td width="66%" align="center" valign="middle"><a href="assets/readme/status.gif"><img src="assets/readme/status.gif" width="100%" alt="行情采集服务中断和恢复时，Telegram 同步收到提醒"></a></td>
<td width="34%" valign="middle">
<p><strong>服务状态</strong><br>查看服务器资源和服务可用性。行情数据过期、服务中断或恢复时，Telegram 会发来通知。</p>
<p><strong>行情与资讯</strong><br>接收到价提醒、市场异动、重要新闻、交易所公告、X 动态和 AI 盘前简报。</p>
<sub>Telegram 推送默认关闭，需配置机器人并启动推送服务。</sub>
</td>
</tr>
</table>

<a id="quick-start"></a>

## 快速开始

在 Linux 主机准备 Python 3.12、Node.js 22、npm 和 Docker Compose v2。Docker 数据卷所在磁盘应有超过 30 GB 可用空间。在新克隆的仓库根目录运行以下命令。

```sh
python3 configure.py demo
(cd frontend && npm ci && npm run build)
MARKET_MODE=fixture docker compose up -d --build
```

打开 [Atlas Terminal](http://127.0.0.1:8780)，确认页面显示「合成测试」。进入信息中心，勾选 **本地样例** 查看虚拟消息。用 `MARKET_MODE=fixture docker compose down` 停止服务并保留数据卷。

点顶栏的 **EN** 或 **中文** 即可切换整套终端的语言。新生成的 AI 分析、盘前简报、PDF 和 Telegram 推送会同步切换，新闻原文、X 原帖和历史报告保留原语言。

## 浏览器与服务器

| 组件 | 职责 |
| --- | --- |
| [浏览器前端](frontend/app) | Next.js 静态导出、React、TypeScript 和 Lightweight Charts。构建产物包含本地选择的合约目录。 |
| [服务器后端](backend/atlas) | FastAPI 和 WebSocket 提供数据，后台进程负责采集与分析。PostgreSQL 和 TimescaleDB 保存历史，NATS 传递行情，Redis 缓存快照。 |
| [访问入口](Caddyfile) | Caddy 提供静态页面，同源转发 API 和 WebSocket。仅在服务器回环地址发布端口。 |

能访问端口的人可以查看订阅和修改设置。请保持私有访问，勿发布配置过的前端产物。异地使用见 [SSH 隧道](docs/AI-SETUP.md#remote)。

[配置与验收指南](docs/AI-SETUP.md) 涵盖合约、新闻和 X。源码还提供 AI、账户、执行和通知模块，这些模块依赖独立服务，随附的启动配置均未启用。

图表使用 [TradingView Lightweight Charts](https://www.tradingview.com/lightweight-charts/)。Atlas Terminal 为独立项目。

本项目采用 [MIT 许可证](LICENSE)。
