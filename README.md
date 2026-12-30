<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/wordmark-dark.svg">
    <img src="docs/wordmark.svg" width="280" alt="Atlas Terminal">
  </picture>
</h1>

<p align="center"><strong>A self-hosted trading terminal for Binance USDT perpetuals</strong><br>Track contracts, news and alerts in one place. AI reads charts, ranks stories and writes premarket briefs.</p>
<p align="center"><a href="docs/FEATURES.en.md">Feature guide</a>　·　<a href="#quick-start">Quick start</a>　·　<a href="docs/AI-SETUP.en.md">Set up with AI</a>　·　<a href="docs/API.en.md">API reference</a>　·　<a href="README.zh-CN.md">简体中文</a></p>

<p align="center"><sub>All data and messages in the demos are simulated.</sub></p>

### Markets and charts

<table>
<tr>
<td width="33%" valign="top"><a href="assets/readme/en/overview.gif"><img src="assets/readme/en/overview.gif" width="100%" alt="Market overview"></a><br><strong>Market overview</strong><br>Compare returns, funding rates and macro indexes to spot unusual moves and see which markets are gaining strength.</td>
<td width="33%" valign="top"><a href="assets/readme/en/candles.gif"><img src="assets/readme/en/candles.gif" width="100%" alt="Contract charts"></a><br><strong>Contract charts</strong><br>Compare price, volume and indicators across time frames. See how a contract traded around a news event.</td>
<td width="33%" valign="top"><a href="assets/readme/en/analysis.gif"><img src="assets/readme/en/analysis.gif" width="100%" alt="AI chart analysis"></a><br><strong>AI chart analysis</strong><br>AI interprets price and volume, marks support and resistance on the chart and highlights patterns worth watching.</td>
</tr>
</table>

### News and research

<table>
<tr>
<td width="33%" valign="top"><a href="assets/readme/en/news.gif"><img src="assets/readme/en/news.gif" width="100%" alt="News and X"></a><br><strong>News and X</strong><br>AI summarizes, classifies and scores stories, reads images in X posts and links updates to the contracts they concern.</td>
<td width="33%" valign="top"><a href="assets/readme/en/recap.gif"><img src="assets/readme/en/recap.gif" width="100%" alt="Catch up"></a><br><strong>Catch up</strong><br>AI pairs the biggest moves with relevant stories and original sources so you can catch up after time away.</td>
<td width="33%" valign="top"><a href="assets/readme/en/premarket.gif"><img src="assets/readme/en/premarket.gif" width="100%" alt="AI premarket brief"></a><br><strong>AI premarket brief</strong><br>AI combines news, trading volume and open interest into a brief that highlights conflicting signals and contracts to watch at the open.</td>
</tr>
</table>

### Market monitoring and analysis

<table>
<tr>
<td width="33%" valign="top"><a href="assets/readme/en/whales.gif"><img src="assets/readme/en/whales.gif" width="100%" alt="Whale activity"></a><br><strong>Whale activity</strong><br>Compare large trades to see how buying and selling pressure shifts as whales open, add to or trim positions.</td>
<td width="33%" valign="top"><a href="assets/readme/en/cross.gif"><img src="assets/readme/en/cross.gif" width="100%" alt="Cross-asset correlations"></a><br><strong>Cross-asset correlations</strong><br>Find contracts that move together or in opposite directions, then compare their price charts to spot divergences.</td>
<td width="33%" valign="top"><a href="assets/readme/en/alerts.gif"><img src="assets/readme/en/alerts.gif" width="100%" alt="Smart alerts"></a><br><strong>Smart alerts</strong><br>Mark a price on the chart or tell AI what to watch. The server keeps monitoring after you close the browser.</td>
</tr>
</table>

### Trader activity and positions

<table>
<tr>
<td width="33%" valign="top"><a href="assets/readme/en/traders.gif"><img src="assets/readme/en/traders.gif" width="100%" alt="Trader timelines on X"></a><br><strong>Trader timelines on X</strong><br>AI reads posts and screenshots from X, separates plans from position changes and links each update to its source.</td>
<td width="33%" valign="top"><a href="assets/readme/en/heat.gif"><img src="assets/readme/en/heat.gif" width="100%" alt="Liquidation heatmap"></a><br><strong>Liquidation heatmap</strong><br>See where estimated liquidation levels cluster for longs and shorts as mark prices and open interest change.</td>
<td width="33%" valign="top"><a href="assets/readme/en/portfolio.gif"><img src="assets/readme/en/portfolio.gif" width="100%" alt="Portfolio and positions"></a><br><strong>Portfolio and positions</strong><br>Track equity, open positions and unrealized P&L in a read-only account view. Compare net returns across time periods.</td>
</tr>
</table>

### Server health and Telegram alerts

<table>
<tr>
<td width="66%" align="center" valign="middle"><a href="assets/readme/en/status.gif"><img src="assets/readme/en/status.gif" width="100%" alt="Telegram notifications when the market feed goes offline and recovers"></a></td>
<td width="34%" valign="middle">
<p><strong>Server health</strong><br>Check resource usage and uptime. Get notified when data goes stale, a service goes offline or it recovers.</p>
<p><strong>Market updates</strong><br>Receive price alerts, unusual moves, news, exchange notices, X posts and AI premarket briefs.</p>
<sub>Telegram is off by default. Configure a bot and start the notification workers to enable delivery.</sub>
</td>
</tr>
</table>

<a id="quick-start"></a>

## Run the demo

Use a Linux host with Python 3.12, Node.js 22, npm, Docker Compose v2 and more than 30 GB free on the Docker volume. Run these commands at the repository root in a fresh clone.

```sh
python3 configure.py demo
(cd frontend && npm ci && npm run build)
MARKET_MODE=fixture docker compose up -d --build
```

Open [Atlas Terminal](http://127.0.0.1:8780). Look for the synthetic-data indicator. In the news feed, enable local samples to explore the demo stories. Stop with `MARKET_MODE=fixture docker compose down`. The volumes persist.

Use **EN** or **中文** in the top bar to switch languages for the whole terminal. New AI analyses, pre-market briefs, PDFs and Telegram alerts follow the same setting. Original posts and past reports keep their language.

## Browser and server

| Component | Responsibility |
| --- | --- |
| [Browser](frontend/app) | Next.js static export, React, TypeScript and Lightweight Charts. The bundle contains the selected symbol catalog. |
| [Server](backend/atlas) | FastAPI, WebSocket delivery, market workers, subscriptions and analytics. PostgreSQL with TimescaleDB stores history. NATS carries frames and Redis caches live snapshots. |
| [Gateway](Caddyfile) | Caddy serves the browser and proxies same-origin requests to the server. Only the loopback port is published. |

Keep the deployment private. Anyone with access to the port can read subscriptions and change settings. Never publish a configured frontend build. For a remote server, use the [SSH instructions](docs/AI-SETUP.en.md#remote).

See [configuration and verification](docs/AI-SETUP.en.md) for the public-data stack. The source also includes optional AI, account, execution and notification modules. These require separate infrastructure and are outside the supplied launch profiles.

Charts use [TradingView Lightweight Charts](https://www.tradingview.com/lightweight-charts/). Atlas Terminal is an independent project.

Released under the [MIT License](LICENSE).
