# Configuration API

Manage the catalog locally on the server. Use the loopback API for subscriptions. Writes require a matching Origin. Only the public-data stack polls external services.

## Terminal language

`GET /api/v1/settings/language` returns the shared language. `PUT` accepts `en` or `zh-CN` (default) and returns the saved value. The following example switches the deployment to English.

```sh
base=http://127.0.0.1:8780
curl -fsS "$base/api/v1/settings/language"
curl -fsS -X PUT "$base/api/v1/settings/language" \
  -H "Origin: $base" -H 'Content-Type: application/json' \
  -d '{"language":"en"}'
```

The API writes `/state/language` on its persistent volume. A missing or mismatched Origin on PUT returns 403, an invalid value returns 422 and storage failures return 503. New jobs use the saved language. Running jobs and archived content retain their original language.

## Binance perpetuals

The browser needs the catalog at build time and the server reads it at startup. Set SYMBOL to the complete code you choose. These commands are separate operations.

| Action | Interface | Effect |
| --- | --- | --- |
| Add or revalidate | `python3 configure.py add "$SYMBOL"` | Checks public exchangeInfo for an actively trading USDT-quoted, USDT-margined perpetual. Repeating it updates the same entry. |
| Remove | `python3 configure.py remove "$SYMBOL"` | Removes an entry, preserving history. Keep at least one contract. |
| Restore | `python3 configure.py live` | Regenerates both catalogs from local settings without contacting the exchange. |
| Demo | `python3 configure.py demo` | Uses fictional symbols while keeping your saved catalog. |
| Read | `GET /api/v1/instruments` | Returns symbol, instrument_id, channels and trail for each contract. |

Use ASCII letters and digits ending in USDT. Codes are converted to uppercase. The first two entries are the baseline and comparison assets. Pair metrics require both. Resolve validation failures before proceeding. After a change, [rebuild and recreate the services](AI-SETUP.en.md#live).

## News and X

Each block shows how to list, add and remove a subscription. Run only the operations you need.

```sh
BASE=http://127.0.0.1:8780
curl -fsS "$BASE/api/v1/subscriptions/news"
curl -fsS -X PUT -H "Origin: $BASE" "$BASE/api/v1/subscriptions/news/fed"
curl -fsS -X DELETE -H "Origin: $BASE" "$BASE/api/v1/subscriptions/news/fed"
```

GET returns the available sources and enabled codes. Supported feeds are fed (Federal Reserve) and ecb (European Central Bank). The worker checks subscriptions every minute and normally fetches releases every 15 minutes. These items appear under Official. Other news adapters require separate setup.

```sh
curl -fsS "$BASE/api/v1/social/accounts"
curl -fsS -X PUT -H "Origin: $BASE" -H 'Content-Type: application/json' \
  --data '{"handle":"demo_author","daily_budget":null}' "$BASE/api/v1/social/accounts"
curl -fsS -X DELETE -H "Origin: $BASE" "$BASE/api/v1/social/accounts/demo_author"
```

Replace the sample handle. Omit @ and use 1–15 ASCII letters, digits or underscores. Handles are saved in lowercase. The response includes the handle, budget and update time. The poller does not enforce daily_budget. Set spending limits with X.

Polling requires a mounted token and at least one account. Every five minutes, the worker queries recent posts in groups of up to ten handles. It takes one page of up to 50 posts per group, excluding replies and reposts. Busy intervals may leave gaps.

A successful write confirms configuration only. Unsubscribing stops future polls. In-flight requests may finish and saved items remain. An Origin mismatch returns 403. Invalid parameters return 422.

## Verify locally

| Request | Check |
| --- | --- |
| `GET /api/v1/status` | Mode and service checks |
| `GET /api/v1/market/overview` | Catalog and latest quotes |
| `GET /api/v1/market/candles?instrument_id=binance:SYMBOL&timeframe=1m` | Substitute a configured symbol and inspect bar times |
| `GET /api/v1/events` | Official and X items. Append `?demo=true` for samples. |
| `GET /ws` with WebSocket upgrade | Same-origin updates. See [connection logic](../frontend/app/desktop-stream.ts) and [messages](../frontend/app/terminal.tsx). |

Share only status codes, counts, timestamps and sanitized error types.
