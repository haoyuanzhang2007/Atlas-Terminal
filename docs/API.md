# 配置接口

在服务器上用本地命令配置合约，通过回环地址管理订阅。写请求须携带与访问地址一致的 Origin。仅公开数据模式会启动外部采集。

## 终端语言

`GET /api/v1/settings/language` 读取整套终端的语言。用 `PUT` 写入 `en` 或 `zh-CN`（默认值），响应返回已保存的设置。以下示例将终端切换为英文。

```sh
base=http://127.0.0.1:8780
curl -fsS "$base/api/v1/settings/language"
curl -fsS -X PUT "$base/api/v1/settings/language" \
  -H "Origin: $base" -H 'Content-Type: application/json' \
  -d '{"language":"en"}'
```

API 将设置保存到持久化数据卷的 `/state/language`。写入时缺少 Origin 或来源不匹配会返回 403，参数无效返回 422，存储不可用返回 503。新任务使用新语言，执行中的任务和归档内容保留原语言。

## Binance 永续合约

合约是前端构建输入，也是后端启动时的校验范围。用服务器本地命令修改，避免开放能改写文件或触发构建的网页接口。将 `SYMBOL` 设成你选择的完整代码。下方的命令分别用于不同操作。

| 操作 | 接口 | 结果 |
| --- | --- | --- |
| 增加或重新校验 | `python3 configure.py add "$SYMBOL"` | 读取 Binance 公开 exchangeInfo，接受在交易的 USDT 报价且以 USDT 保证金结算的永续合约。重复添加更新同一项。 |
| 移除 | `python3 configure.py remove "$SYMBOL"` | 移除本地目录中的一项，至少保留一项。历史记录仍保留。 |
| 恢复自选目录 | `python3 configure.py live` | 从本地保存的目录重新生成两端输入，不请求交易所。 |
| 使用演示目录 | `python3 configure.py demo` | 使用虚构代码，保留自选目录。 |
| 查询运行中的合约 | `GET /api/v1/instruments` | 数组，每项包含 symbol、instrument_id、channels、trail。 |

代码只接受 ASCII 字母和数字，自动转大写，必须包含 USDT 后缀。第一项是研究基准，第二项是对照。只有一项时不计算配对指标。命令返回非零时先排查输入或网络，勿手工绕过校验。成功后按[启动流程](AI-SETUP.md#live)重新构建前端并重建容器。

## 新闻和 X

```sh
BASE=http://127.0.0.1:8780
curl -fsS "$BASE/api/v1/subscriptions/news"
curl -fsS -X PUT -H "Origin: $BASE" "$BASE/api/v1/subscriptions/news/fed"
curl -fsS -X DELETE -H "Origin: $BASE" "$BASE/api/v1/subscriptions/news/fed"
```

上面三条分别查询、订阅、取消。查询返回 `available` 来源映射和 `enabled` 已选代码数组。支持 `fed`（美联储）和 `ecb`（欧洲央行）。仅访问后端固定的官方 feed。采集进程每分钟检查订阅，正常抓取间隔 15 分钟。结果归入 Official。其余新闻适配器需要单独配置。

```sh
curl -fsS "$BASE/api/v1/social/accounts"
curl -fsS -X PUT -H "Origin: $BASE" -H 'Content-Type: application/json' \
  --data '{"handle":"demo_author","daily_budget":null}' "$BASE/api/v1/social/accounts"
curl -fsS -X DELETE -H "Origin: $BASE" "$BASE/api/v1/social/accounts/demo_author"
```

示例账号只是占位，使用前替换。用户名去掉 @，限 1 至 15 个 ASCII 字母、数字或下划线，保存时转小写。列表返回用户名、预算和更新时间。轮询器不使用 daily_budget 控制费用，请在 X 服务端设置额度。只有挂载令牌且存在账号才会访问 X。每 5 分钟按最多 10 个账号一组请求最近搜索，每组只取最新一页，最多 50 条，排除回复和转发。高频时可能遗漏，不保证完整回补。

写入成功只代表配置已保存。来源无更新、权限不足或限流时可能没有新消息。取消订阅会停止后续轮询，已发出的请求可能仍会完成，已收录的消息保留。Origin 不匹配返回 403，参数不合法返回 422。

## 读取与验收

| 请求 | 检查项 |
| --- | --- |
| `GET /api/v1/status` | mode、checks 和最近成功时间 |
| `GET /api/v1/market/overview` | 当前目录和最新行情 |
| `GET /api/v1/market/candles?instrument_id=binance:SYMBOL&timeframe=1m` | 用实际代码替换 SYMBOL，检查 bars 的时间和价格 |
| `GET /api/v1/events` | items 中的 Official 与 X，在演示模式追加 `?demo=true` |
| `GET /ws`（WebSocket 升级） | 同源桌面数据流，见 [订阅实现](../frontend/app/desktop-stream.ts) 和 [终端消息格式](../frontend/app/terminal.tsx) |

仅在本机读取原始响应。分享诊断时只给状态码、条数、时间和脱敏错误类型。
