# Atlas Terminal feature guide

[Back to the README](../README.md) · [简体中文](FEATURES.md) · [Setup guide](AI-SETUP.en.md) · [API reference](API.en.md)

Atlas Terminal brings perpetual contracts, news, X posts, AI research and alerts into one self-hosted terminal. The browser displays the workspace and handles input. The server collects and stores data, runs analysis and monitors saved alerts. Check [what each setup includes](#availability) or start with a task below.

| What would you like to do? | Where to start |
| --- | --- |
| Find the biggest moves and compare contracts | [Markets](#markets) · [Cross-asset analysis](#cross) |
| Read a chart and investigate a move | [Contracts](#contracts) · [Chart tools and liquidations](#charts) · [Market AI](#ai) |
| Filter news, follow traders or study an event | [Events](#events) · [Trader timelines on X](#traders) |
| Catch up after a break or prepare for the US open | [Catch-up and premarket briefs](#briefs) |
| Get notified away from the desk | [Monitoring and alerts](#alerts) · [Telegram and Bark](#delivery) |
| Review performance, estimate risk or draft an order | [Portfolio and trading rules](#portfolio) |
| Customize the workspace or check data quality | [Preferences](#workspace) · [Server health and operations](#server) |

<a id="availability"></a>
## What each setup includes

| Setup | Available features | What you need |
| --- | --- | --- |
| Demo | Synthetic prices, minute candles, sample events, workspaces and basic research tools | [Start the demo](../README.md#quick-start) and enable local samples in Events. No exchange account is required |
| Public data | Live trades, order books and price history for Binance USDT perpetuals in the local catalog, plus selected official releases | [Configure contracts and start the public feeds](AI-SETUP.en.md#live). Subscribe separately to the Federal Reserve and European Central Bank feeds |
| X feed | Poll recent posts from selected public accounts and search the local archive | Enable `compose.x.yaml`, supply a token with recent search access and add accounts |
| Add-ons | Macro and market event feeds, AI research, scheduled briefs, watch workers, outbound notifications, private accounts and order execution | The repository includes these modules. The supplied launch profiles leave them off. Each needs its own data sources, processes or permissions |

The README demos use fictional prices, accounts, messages and AI replies. Telegram delivery is simulated. Panels may be empty or marked stale until the relevant feed is connected and enough history has accumulated.

<a id="markets"></a>
## Markets

**Open** Markets · `/` · [Watch the demo](../assets/readme/en/overview.gif)

- **Market breadth** — Switch between 5-minute, 15-minute, hourly, 4-hour and 24-hour returns or compare funding rates. Use the median and the counts of rising and falling contracts to see how widespread a move is.
- **Contract list** — Browse all contracts, popular symbols or favorites. Compare last price, change, recent trend and position within the range. Select a contract to open its chart.
- **Global events** — Scan featured stories, recent releases, newly received items, X subscriptions, top news and scheduled events. Compare publication and arrival times to spot delayed reports.
- **Macro context** — With macro feeds connected, inspect stock indexes, volatility, Treasury yields and spreads, currencies, commodities and crypto market indicators. Expand a series for its history, observation period, update status and original source.
- **Monitor** — Check official announcements, recent signals, position summaries and service health. Open the two-chart comparison to investigate a move. Position summaries require a read-only account connection.

<a id="contracts"></a>
## Contracts

**Open** Contracts · `/chart/` · [Watch the demo](../assets/readme/en/candles.gif)

| Panel | What you can do |
| --- | --- |
| Contract picker and quote strip | Search by symbol, name or alias. Check the last trade, index and mark prices, funding rate and countdown, 24-hour range, volume and open interest |
| Candlesticks | Switch between 1s, 1m, 5m, 15m, 1h, 4h and 1d. Inspect OHLC, change and volume under the crosshair. Load older bars or return from an event timestamp to the latest price |
| Order book and trades | With live data, inspect bid and ask levels, cumulative size, spread, bid/ask size ratio and recent fills. Pick a book price for a draft limit order |
| Details, Indicators and Derivatives | Check contract specifications, tick and lot sizes, indicator readings and recorded histories of mark prices, funding and open interest |
| Chart activity | Filter stories, announcements, X posts, market moves and technical signals to the visible chart window. Open an event from a marker or jump from a story to the corresponding candle |
| Data quality | Compare exchange timestamps, server receipt times and browser latency. Identify gaps, stale channels, forming candles and second bars awaiting updates |

One-second bars come from live aggregate trades. The demo and minute-bar backfills cannot reconstruct past trades at one-second resolution.

<a id="charts"></a>
## Chart tools and liquidation estimates

- **Overlays** — Moving averages, EMA combinations, SMA, EMA, WMA, BBI, SAR, envelopes, VWAP 20, Bollinger Bands, Donchian channels and Keltner channels.
- **Studies** — Volume, relative volume, RSI, StochRSI, MACD, KDJ, Stochastic, Williams %R, MFI, DMI, ADX, ATR, CCI, MTM, ROC, OBV, A/D, BIAS, Bollinger BandWidth and %B.
- **Appearance and calculations** — Adjust supported periods, colors, line widths, styles, visibility and volume opacity. Save an indicator template, inspect definitions or restrict calculations to closed bars.
- **Drawing and measurement** — Add horizontal lines, trend lines, rays, rectangles, ellipses, arrows, triangles, Fibonacci retracements and notes. Measure percentage moves, undo or manage local drawings, zoom and reset the axes.
- **Price levels** — Use a drawing as a visual reference, or choose Draw alert to save a trigger. Stop and target lines populate a draft. Drawing them never submits an order.
- **Short-term entry conditions** — On supported live charts, compare long and short candidate ranges, triggers and invalidation levels based on closed minute bars, one-second trades and current bid and ask prices. The panel flags expired candidates and incomplete data.
- **[Liquidation heatmap](../assets/readme/en/heat.gif)** — Inspect estimated long, short or combined liquidation bands over windows from 15 minutes to 24 hours. Switch between near-price and full-range views, then hover for the price band, mark and relative intensity. The model uses open interest, mark prices and assumed isolated leverage. It does not measure actual liquidation volume or probability.

<a id="events"></a>
## Events

**Open** Events · `/events/` · [Watch the demo](../assets/readme/en/news.gif)

| View | What you can do |
| --- | --- |
| Live feed | Read news, official announcements, economic releases and X posts. Filter by source, author, topic, contract, priority or arrival delay. Group similar stories, check unread items or silence pop-ups across the terminal |
| Market moves | With event feeds connected, inspect volume, open interest, liquidations, whale trades and announcements over 1, 6 or 24 hours. Select a spike to see its candles and records |
| Top news | With AI enabled, review summaries, categories, relevance scores from 1 to 5, contract links, directional impact and source evidence. Filter for downgraded, disputed, unverified or unrated stories |
| Traders | Follow positions, plans and views by account, person, contract or action. See [trader timelines](#traders) |
| Catch up and Premarket | Review new arrivals since your last visit or read a report with a fixed cutoff. See [briefs](#briefs) |
| Archive | Search stored items by date range, keyword, source, account, contract, direction or the presence of image transcripts |
| Following and Saved | Follow contracts, keywords, sources and accounts. Bookmark an event, write notes, copy its terminal link or open the original report |
| Source lag | Inspect time from publication to ingestion, AI processing time and notification receipts. Compare delay distributions and backlogs by source |

**Event research** — Open a story to compare the original, quotes, revisions, score rationale and impact on individual contracts. Compare returns and realized volatility before and after publication, across contracts or against similar past events. Anchor the cross-contract view to publication or receipt. Post-receipt returns start with the next complete minute. Timing alone cannot establish causation.

**[Whale activity](../assets/readme/en/whales.gif)** — Compare the value of large public Hyperliquid buys and sells. Break them down into new positions, additions, reductions, exits and reversals. Drill into the fills behind each direction. The summary only covers identifiable records in the feed and withholds a directional reading when coverage is insufficient.

<a id="traders"></a>
## Trader timelines on X

**Open** Events → Traders · [Watch the demo](../assets/readme/en/traders.gif)

1. **Follow accounts.** Add or remove public accounts. The supplied collector polls recent search in batches and excludes replies and reposts. Busy periods can leave gaps. Removing a subscription preserves the archive.
2. **Read posts and images.** With image processing and AI connected, inspect the original post, quoted material and a transcript for each image. Extract supported details such as instrument, side, size, entry price and P&L.
3. **Distinguish actions.** Separate snapshots from entries, exits, size changes, pending and canceled orders, plans and opinions. Follow a record back to its source or image number. A screenshot captures one point in time.
4. **Follow the timeline.** Compare posts by person and contract, person alone, contract or publishing account. Jump to the chart at publication or receipt. Matching names in public posts do not establish identity.

<a id="briefs"></a>
## Catch-up and premarket briefs

| Feature | Time window | How to use it |
| --- | --- | --- |
| [Catch up](../assets/readme/en/recap.gif) | Last 2, 8, 12 or 24 hours, 3 days, or since your last reading checkpoint | Review arrivals, high-scoring stories, X updates and upcoming events. Compare contract returns, ranges and linked stories. Save your reading position or ask Market AI to summarize the interval |
| [AI premarket briefs](../assets/readme/en/premarket.gif) | Morning brief at 03:30 and opening brief at 09:00 New York time on US trading days. Preparation starts five minutes before each scheduled time | AI groups repeated reporting and combines price, volume, open interest and favorite contracts to explain drivers, conflicting signals and conditions to watch at the open. Browse by date, inspect charts at the cutoff, download the PDF or receive a summary and attachment in Telegram |

Catch up is available on demand. Scheduled reports require a separate digest worker and model service. The scheduler skips weekends and holidays in its NYSE calendar. Archived reports preserve the information available at their cutoff.

<a id="ai"></a>
## Market AI

**Open** Market AI in the top bar, AI chart in Contracts, or the question buttons on event and catch-up pages. A connected model and the relevant tools are required. [Watch the demo](../assets/readme/en/analysis.gif)

| Capability | What you can ask AI to do |
| --- | --- |
| Market questions | Ask follow-ups about the current contract and timeframe, or compare market breadth, volume, order books, indicators, derivatives and signals across symbols |
| Chart analysis | Mark support, resistance, triangles, liquidity, order blocks, breakers, structure and fair value gaps. Inspect the evidence behind a level, recalculate layers from fresh closed bars or clear them |
| News research | Search archived news, X posts and image transcripts alongside contract reactions. With public search enabled, check external sources. The reply indicates whether web search was used |
| Alert management | Ask for active alerts, set or cancel price and range alerts, or start and stop a watch. Review saved rules in Alerts |
| Account review | With authorized read-only access, compare current holdings, account summaries and saved position history with price action around entries and exits |
| Position history | With permission to use personal tools, page through saved position changes by contract and retrieve and store additional exchange fills on request |
| Order drafts | Enable Order form for the turn and specify direction, stop and target to populate a manual ticket. The AI tool cannot submit orders |
| Conversations | Select an available model and reasoning level, start a conversation, ask follow-ups or stop receiving a response. Check progress, quote freshness, related stories and sources. Stopping the stream does not undo completed alert changes |

**Tool access** — The [local MCP server](../backend/atlas/ai_mcp.py) exposes market, chart, news and research tools to compatible clients. A standalone client can list models, ask the assistant questions, inspect event reviews and validate rating formats. Personal position tools require additional authorization.

<a id="cross"></a>
## Cross-asset analysis

**Open** Macro · `/cross/` · [Watch the demo](../assets/readme/en/cross.gif)

- **Correlation monitor** — Scan contract pairs by symbol, direction, strength and sample count. Use the return matrix to find related contracts and see when one fails to follow a move in another.
- **Pair research** — The first two catalog entries serve as the benchmark and comparison. Compare normalized prices, Pearson and Spearman correlations, beta, relative volatility, lead and lag, rolling regression and residual Z-scores. Select a 30, 60, 120, 360 or 1,440-minute window.
- **Custom links** — Save positive, negative, beta, thematic, perpetual/index basis, cross-exchange spread or two-asset basket relationships. Set expected direction, sampling interval, lookback and thresholds. Inspect current readings, review versions or archive a relationship. Comparisons depend on the relevant feeds.

Pair analysis requires two instruments and sufficient continuous history. Historical relationships provide a reference for divergence. They cannot predict whether another contract will follow.

<a id="alerts"></a>
## Monitoring and alerts

**Open** the bell in the top bar, the contract chart or Market AI · [Watch the demo](../assets/readme/en/alerts.gif)

| Type | How it works |
| --- | --- |
| One-time price alert | Pick a price on the chart, type a target or ask AI. The server checks the latest trade or the high and low of a closed one-second bar with trades. Each rule fires once |
| Price range | Save upper and lower boundaries together. Each can be canceled separately and stays active after the other fires |
| Contract watch | Select upward, downward or two-way moves, with an optional key price and expiry. The watch worker tracks setups, breakouts, sudden acceleration, reclaims, reversals and candidate entries |
| Technical signals | Inspect relative volume spikes and lower-band reclaims, including reference prices, invalidation, expiry and cooldown. Open the chart at the trigger or mark a signal as read |
| Alerts panel | Sort active alerts by distance to target, manage watches and review recent triggers, observed prices, timestamps and delivery status |

The server can record price touches after the browser closes. Contract watches, general trend scans and outbound delivery depend on their respective workers. Alerts do not place orders.

<a id="delivery"></a>
## Telegram and Bark

**Setup** Configure a bot, destination and delivery workers. Notifications are off by default. [Watch server health and Telegram together](../assets/readme/en/status.gif)

- **Topic routing** — Separate news, X updates, general market moves, watched contracts, daily briefs and system incidents. Receive notices when data becomes stale, a service fails or normal operation resumes.
- **In-message reading** — Open the source, AI rationale and image transcripts, or page through long articles. Where buttons are available, save an item to Atlas, start a watch or request 5-minute and 15-minute charts for a linked contract.
- **Bot commands** — Enable command processing for `/status`. With the assistant and chat permissions configured, ask questions with `/ai`, reply to follow up, choose a model or reasoning level with `/model` and `/effort`, and set price alerts with `/alert` in the forum’s General topic.
- **Bark** — Configure a device separately for price alerts. The terminal shows available delivery receipts by channel. Provider acceptance does not establish that a notification reached the screen or was read.

<a id="portfolio"></a>
## Portfolio and trading rules

**Open** Portfolio · `/risk/` or the sidebar in Contracts · [Watch the demo](../assets/readme/en/portfolio.gif)

| Feature | Scope and permissions |
| --- | --- |
| Position sizing | Estimate size, notional value and margin from entry price, stop, risk budget, fees, slippage and leverage. No trading permission is required |
| Manual ledger | Record equity, direction, size, entry price, stop and notes independently of the exchange account. Review gross and directional exposure, daily losses, losing streaks and cooldowns |
| Read-only dashboard | Connect a read-only account to see equity, available balance, funds reserved by orders, position notional, unrealized P&L and long/short counts. Hide amounts and account details on screen |
| Position details | Check size, entry and mark prices, estimated liquidation, leverage, margin, break-even and available stop and target information |
| Performance | Switch between 24 hours, 7, 30 and 90 days. The curve combines realized P&L, fees and funding. Transfers are listed separately and unrealized P&L is excluded |
| Entry rules | With the separate execution service, configure fixed capital portions or balance percentages and leverage limits. Execution rules are independent of manual ledger settings |
| Manual orders | The execution module supports isolated market and limit entries and exits, protective prices, partial closes, previews, manual confirmation, receipt lookup and cancellation. It requires separate trading permission, a symbol allowlist and a trading passphrase |

**Deployment boundary** — The supplied [Caddy configuration](../Caddyfile) blocks `/api/execution/*`. Public data and read-only account access confer no order permissions. Execution requires a separate deployment.

<a id="workspace"></a>
## Workspace and preferences

- **Quick search** — Press `Ctrl+K` or `⌘K` to find workspaces, saved layouts, contracts, macro indicators, X accounts, signals and events. Navigate with the arrow keys, open with Enter and close with `Esc`.
- **Layout and theme** — Switch between light and dark themes, arrange contract panels, resize the sidebar and save named layouts or a default workspace. The server stores favorites and layouts. The browser stores indicator templates and drawings locally.
- **Language** — Switch between English and Simplified Chinese in the top bar. The setting is shared across the deployment. New AI analyses, briefs, PDFs and Telegram messages follow it. Original posts, quotes, evidence and archived reports retain their language.

<a id="server"></a>
## Server health and operations

**Open** Status · `/status/` · [Setup and verification](AI-SETUP.en.md) · [Configuration API](API.en.md)

- **Availability** — Check CPU, memory, disk space, message backlog, platform services, market channels and external feeds. Review 24-hour, 7-day or 90-day uptime, filter services that need attention or lack configuration, and inspect incident and recovery history.
- **Browser performance** — Expand the local performance section on Status to inspect recent chart updates, bar counts, time spent submitting chart data and JavaScript heap samples where the browser supports them.
- **Market collection** — The public worker receives quotes, mark prices, minute candles and aggregate trades. It polls open interest and funding data, reconnects after interruptions and performs bounded minute-bar backfills.
- **Browser and backend** — The static Next.js client connects to FastAPI over same-origin HTTP and WebSocket. PostgreSQL and TimescaleDB store history, Redis caches recent data and NATS JetStream carries incoming frames.
- **Local administration** — Use [`configure.py`](../configure.py) to validate, add, remove or restore contracts. Rebuild the frontend and recreate services after catalog changes. Manage news and X subscriptions via the API. Service probes are available at `/health/live` and `/health/ready`.
- **Worker implementations** — Explore [news and X polling](../backend/atlas/subscriptions.py), [AI event analysis](../backend/atlas/event_ai_worker.py), [scheduled briefs](../backend/atlas/digest_worker.py), [watches and price notifications](../backend/atlas/watch_worker.py) and [incident delivery](../backend/atlas/status_alerts.py).
- **Data privacy** — The built frontend contains the local contract catalog. Keep the terminal private and restrict access. Avoid publishing configured builds, credentials, account statements, subscription lists, notes or raw diagnostic responses.
