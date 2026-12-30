# Set up Atlas Terminal with an AI assistant

Give the following instructions to an agent with shell access to your Linux host. Replace the bracketed fields and leave unneeded sources blank. Keep credentials out of prompts.

> Read README.md, docs/AI-SETUP.en.md and docs/API.en.md. Set up a private Atlas Terminal instance in [demo or public data] mode with [symbols], [fed, ecb or neither] and [X handles or none]. Check running projects, disk space and directory permissions first. Preserve existing deployments and volumes. Use only loopback access or SSH forwarding. Leave unrequested sources, trading, private accounts and notifications off. I will enter any X token locally in the hidden prompt. Never display secrets, commit settings or publish builds. Report build status, mode, subscription counts, latest timestamps and failed checks without showing identifiers or raw responses. Verify ingestion separately from saved preferences.

## Prepare the server

Use a private Linux account with Python 3.12, Node.js 22, npm, Docker and Compose v2. Check `docker compose version`, `docker compose ls` and `df -h`. Collectors pause below 30 GB free on the Docker volume.

Run commands from the repository root. The server builds and serves the static browser client alongside the API. Anyone with access to the loopback port can read subscriptions and change settings. Keep the port private. Each mode has its own Compose project and volumes, but both use the same port and frontend build directory. Stop the current stack before switching and use separate browser profiles to isolate local preferences.

## Run with synthetic data

```sh
python3 configure.py demo
(cd frontend && npm ci && npm run check && npm run build)
MARKET_MODE=fixture docker compose config --quiet
MARKET_MODE=fixture docker compose up -d --build
MARKET_MODE=fixture docker compose ps
```

The first build downloads dependencies and images. The synthetic worker needs no account or exchange access. Open http://127.0.0.1:8780 and check the mode, candles and symbol picker. Enable the sample toggle in the information center. The demo omits live depth, external news and private accounts. Stop with `MARKET_MODE=fixture docker compose down`.

### Choose a language

The default is Simplified Chinese. Select **EN** in the top bar, refresh and check that the interface stays in English. Select **中文** to switch back. The [language API](API.en.md#terminal-language) changes the same setting for every browser on this deployment.

For an upgrade, rebuild the frontend and API together. If you run optional AI, brief or Telegram workers, update them to the same revision and make sure they can reach `http://api:8000` on the private network. Each new job reads the setting. If the API is unavailable, workers use their last known language or Simplified Chinese on a cold start. The switch does not enable any integrations.

<a id="live"></a>

## Start public market data

Run the following once per contract. Validation uses public Binance market metadata. No exchange key is required.

```sh
read -r -p 'USDT perpetual symbol: ' SYMBOL
python3 configure.py add "$SYMBOL"
```

Use `python3 configure.py live` to restore a saved catalog. For optional X access, the owner must first run `python3 configure.py x-token` in an interactive terminal and enter a bearer token with recent search access. X requests may incur charges. Only enable the additional Compose file after checking provider limits.

```sh
(cd frontend && npm ci && npm run check && npm run build)
export MARKET_MODE=binance
export COMPOSE_FILE=compose.yaml:compose.live.yaml
# Uncomment only to enable X in the feeds service.
# export COMPOSE_FILE="$COMPOSE_FILE:compose.x.yaml"
docker compose config --quiet
docker compose up -d --build --force-recreate
docker compose ps
```

Keep these environment variables in the same terminal. Use the [API reference](API.en.md) to add news sources and accounts. The schema runs automatically only on a new database. Back up existing volumes and review migrations before upgrading.

After rotating the X token, recreate the feeds container. To disable X, drop compose.x.yaml from COMPOSE_FILE and recreate feeds. Revoke retired credentials at the provider.

## Check the result locally

Wait at least one collection cycle. Missing timestamps can mean no matching posts or an unavailable source. Inspect the feeds service and provider permissions locally. Do not share raw logs.

```sh
python3 - <<'PY'
import json, urllib.request
def get(path):
    with urllib.request.urlopen('http://127.0.0.1:8780/api/v1/' + path, timeout=10) as r:
        return json.load(r)
market = get('market/overview')
rows = market['instruments']
print('mode', market['mode'], 'contracts', len(rows))
print('tick ms', max((r['channels'].get('tickers', {}).get('ts', 0) for r in rows), default=0))
print('news enabled', len(get('subscriptions/news')['enabled']))
print('X enabled', len(get('social/accounts')))
events = get('events?demo=true' if market['mode']=='fixture' else 'events')['items']
for source in ('Official', 'X'):
    print(source, 'latest published ms', max((e['published'] for e in events if e['source']==source), default=None))
PY
```

If the catalog appears without quotes, check market-worker, network access, disk space and contract status. If the browser and server disagree, regenerate the catalog, rebuild and recreate the services. Stop with `docker compose down` to preserve data. Run `unset COMPOSE_FILE MARKET_MODE` before returning to the demo.

Keep local/ private with mode 0700. Some files within it must be readable by different container users. Never publish the configured frontend or copy local files to shared storage. Verify that `git ls-files -- local frontend/instruments.json frontend/out backend/atlas/instruments.json` produces no output.

<a id="remote"></a>

## Connect from another computer

On your desktop, replace USER and HOST with your SSH details and verify the host fingerprint on first use.

```sh
ssh -N -L 127.0.0.1:8780:127.0.0.1:8780 USER@HOST
```

Open http://127.0.0.1:8780 in your browser.

## Offline tests

Install backend/requirements.txt in an isolated Python environment. Run `PYTHONPATH=backend python3 -m unittest discover -s tests -v`. These tests use temporary files, a mock transport and database doubles. They cannot verify provider access or billing.
