# 让 AI 配置 Atlas Terminal

把下面的任务交给能操作你自己主机的 AI。按需填写模式、合约、新闻和账号，未填写的项目保持关闭。公开数据需要外网，X 的 API 可能计费。不要在提示词中填写密钥。

> 阅读 README.zh-CN.md、docs/AI-SETUP.md 和 docs/API.md。请在我的 Linux 主机上配置 Atlas Terminal，浏览器走本机回环地址或 SSH 隧道。模式为【虚拟演示 / 公开数据】，合约为【自行填写】，新闻来源为【fed、ecb 或留空】，X 账号为【自行填写或留空】。先检查现有服务、目录权限和磁盘，不要覆盖已有实例或删除数据卷。只启用我指定的来源。不连接私有交易账户、不下单、不启用推送、不公开端口、不提交配置。令牌由我在终端隐藏输入，禁止读取或回显。完成后分别报告构建结果、运行模式、合约数、订阅数、各类最新数据时间和未通过的检查。若无外网或 API 权限，明确标为未验证。不要输出账号、合约列表或原始响应。


## 1. 准备服务器

- 使用独立 Linux 用户和私有目录。准备 Python 3.12、Node.js 22、npm、Docker 和 Compose v2。检查 `docker compose version`、`docker compose ls`、`df -h`。Docker 数据卷可用空间低于 30 GB 时采集会暂停。
- 从仓库根目录运行。浏览器前端在服务器构建，静态页面通过 Caddy 提供，浏览器无需安装 Node.js。API、数据库、Redis 和 NATS 不发布宿主机端口。
- 这是单用户部署。回环地址上的服务没有独立登录认证。不要在共享主机上向其他用户暴露端口，也不要把 8780 转发到公网。
- 不要同时运行两个模式。它们使用不同的 Compose 项目和数据卷，但共用前端构建目录和端口。切换模式前先停止当前项目，使用独立浏览器配置文件隔离缓存、布局和最近访问记录。

## 2. 虚拟演示

```sh
python3 configure.py demo
(cd frontend && npm ci && npm run check && npm run build)
MARKET_MODE=fixture docker compose config --quiet
MARKET_MODE=fixture docker compose up -d --build
MARKET_MODE=fixture docker compose ps
```

首次构建需要下载依赖和镜像。运行时合成行情不请求交易所，无需 API 密钥。打开 http://127.0.0.1:8780，检查“合成测试”、K 线更新、合约切换和信息中心的“本地样例”。演示不包含真实账户、订单簿服务或实时新闻采集。停止演示用 `MARKET_MODE=fixture docker compose down`。

### 切换语言

默认使用简体中文。点击顶栏的 **EN**，刷新后确认界面仍为英文。点击 **中文** 即可切回。也可以通过[语言接口](API.md#终端语言)设置，连接同一套服务的浏览器共用该设置。

升级时一起构建前端和 API。如果已启用 AI、简报或 Telegram 后台进程，请同步更新到同一版本，确认它们可以在内网访问 `http://api:8000`。每个新任务会读取语言设置。API 暂时不可用时，进程沿用上次读取的语言，首次读取失败则使用简体中文。切换语言不会启用任何外部服务。

<a id="live"></a>
## 3. 公开行情与新闻

在主机终端输入所选代码。每个合约运行一次 add，成功后统一构建。无需 Binance 账户密钥。主机必须允许访问 Binance 公开行情服务。

```sh
read -r -p 'USDT perpetual symbol: ' SYMBOL
python3 configure.py add "$SYMBOL"
```

已保存目录可用 `python3 configure.py live` 恢复。首次使用 X 时，在下一步启动前先完成第 4 节的令牌配置。

```sh
(cd frontend && npm ci && npm run check && npm run build)
export MARKET_MODE=binance
export COMPOSE_FILE=compose.yaml:compose.live.yaml
# 仅启用 X 时执行下一行
# export COMPOSE_FILE="$COMPOSE_FILE:compose.x.yaml"
docker compose config --quiet
docker compose up -d --build --force-recreate
docker compose ps
```

在同一终端保持上述两个环境变量。通过 [API](API.md) 对每个选定新闻源发一次 PUT，随后 GET 核对 enabled。订阅表按模式保存在数据库内。新建数据库会自动执行 backend/schema.sql。已有数据库不会自动重跑初始化脚本，请先审查迁移并做本地备份。

## 4. X 可选配置

由主机所有者在交互终端执行 `python3 configure.py x-token`，按隐藏提示输入有最近搜索权限的 X Bearer Token。不要将令牌写在命令行、聊天、前端变量、提交或日志中。确认接受 API 用量后，在第 3 节启用 compose.x.yaml。该文件只给 feeds 服务挂载令牌。

启动后，在终端界面添加 X 账号，或调用 [账号接口](API.md)。不需要 Telegram，也不修改 X 远端过滤规则。轮换令牌后重新创建 feeds 容器。停用时恢复不含 compose.x.yaml 的 COMPOSE_FILE 并重建 feeds；不再使用的令牌在提供方撤销。

## 5. 私密验收

下面的命令只打印数量和时间。公开数据模式下等待一个采集周期再复查。只有新闻和 X 来源确实发布并成功抓取后，才会出现对应时间。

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

- 只有目录没有行情时，检查 market-worker、磁盘余量、合约状态和网络。前后端目录不一致时重新生成配置、构建网页并重建容器。
- 看到 403 时核对 Origin 与访问地址，包括端口。看到 422 时核对来源代码或用户名。X 没有数据时检查 feeds 是否启动、令牌是否已挂载、最近搜索权限和用量限制。不要打印令牌内容。
- 只在本机查看日志。可用 `docker compose down` 停止当前项目并保留卷。不要加删除卷的选项。切回演示前执行 `unset COMPOSE_FILE MARKET_MODE`。
- 部署前确认 `git ls-files -- local frontend/instruments.json frontend/out backend/atlas/instruments.json` 无输出。local/ 权限为 0700，容器需要读取的文件在该私有目录内允许跨 UID 只读。不要复制到共享目录。前端构建包含所选合约，不能上传到公开静态托管服务。

<a id="remote"></a>
## 6. 异地访问

在自己的电脑上运行 `ssh -N -L 127.0.0.1:8780:127.0.0.1:8780 USER@HOST`，将 USER 和 HOST 换成你自己的 SSH 连接信息。浏览器仍打开 http://127.0.0.1:8780。首连时核对主机指纹。

## 开发检查

在隔离 Python 环境安装 backend/requirements.txt 后，从根目录执行 `PYTHONPATH=backend python3 -m unittest discover -s tests -v`。测试使用临时目录、模拟网络和数据库替身。它们不验证实际服务、网络权限或计费状态。
