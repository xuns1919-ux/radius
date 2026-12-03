![Radius](assets/icon-small.png)

# Radius

**情绪是光，只有这一刻。**

[![CI](https://github.com/xuns1919-ux/radius/actions/workflows/ci.yml/badge.svg)](https://github.com/xuns1919-ux/radius/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/downloads/release/python-3.12.0/)
[![Version 0.4.1](https://img.shields.io/badge/version-0.4.1-blue.svg)](VERSION)

自托管的 AI 情绪连续层 · Python + MCP · MIT 开源

让 AI 把此刻的感觉写下来，翻到以前相似的感觉，再让这些感觉以证据的形式影响它说话的方式。

不打分，不套量表，不模拟人类情绪。

[快速开始](#十分钟跑起来) · [三件事](#它只做三件事) · [关键规则](#关键规则一页看完) · [工具](#工具清单16-个) · [两把钥匙](#两把钥匙--授权) · [日记](#日记两种后端一套接口) · [部署](#部署) · [前端](#网页前端) · [文档](#文档) · [常见问题](#常见问题)

---

## ✨ 一眼看懂

![情绪是光，只有这一刻](assets/hero.png)

![一次对话怎么走](assets/flow.png)

一句话：感觉写下来，旧感觉翻出来，认领了才算数。

---

## 🚀 十分钟跑起来

**1. 克隆，跑测试**

```bash
git clone https://github.com/xuns1919-ux/radius.git
cd radius
python3 -m unittest discover -s tests   # 全部测试（含 18 项验收），先跑通再部署
```

无第三方依赖，Python 3.12+，标准库即可。数据存在 `data/`（JSON 文件），记得别把 `data/` 提交进仓库。

**2. 配 token**

```bash
cp .env.example .env   # 填好 RADIUS_API_TOKEN，不要提交 .env
openssl rand -hex 32   # 生成一串随机值放进 .env 的 RADIUS_API_TOKEN
```

给机用的第二把钥匙 `RADIUS_AI_TOKEN` 可以一起配上（同样用 `openssl rand -hex 32` 生成一串新的），不配也行，机也可以走 OAuth 拿授权（见下面的两把钥匙）。

**3. 起服务**

```bash
RADIUS_API_TOKEN=你的token python3 src/http_server.py
# POST /mcp，GET /health，默认只绑 127.0.0.1:28102
```

**4. 验证一下**

```bash
curl http://127.0.0.1:28102/health
# {"status":"ok","service":"radius"}
```

**5. 接 MCP 客户端**

Claude Code 把下面这段放进项目 `.mcp.json` 的 `mcpServers`；Cherry Studio 在 MCP 设置里新增 HTTP 类型服务器：

```json
{
  "mcpServers": {
    "radius": {
      "type": "http",
      "url": "http://127.0.0.1:28102/mcp",
      "headers": { "Authorization": "Bearer <你的 RADIUS_API_TOKEN>" }
    }
  }
}
```

本地部署用 `http://127.0.0.1:28102/mcp`，远程部署把 url 换成自己的公网地址（例如 `https://你的域名/radius-mcp`）。完整可复制的片段在 `examples/mcp-config.json`，直接 curl 的脚本在 `examples/curl-get.sh` 和 `examples/curl-commit.sh`。

> 不想折腾命令？`docker compose up --build` 一把起来，服务同样跑在 `http://127.0.0.1:28102`。细节见 [Docker](#docker)。

---

## 💡 它只做三件事

| # | 事情 | 怎么做的 |
|---|---|---|
| 1 | **写下此刻的感觉** | `radius_commit`。feeling、起因、意味着、带着走，都是原话。 |
| 2 | **翻以前相似的感觉** | `radius_recall`。embedding 向量余弦 + 时间衰减（半衰期 14 天）+ 弱一致性重排。≥ 0.92 才提示，0.75–0.92 只记日志，空字段不参与，只剩 feeling 的查询封顶 0.74。 |
| 3 | **感觉以证据影响说话方式** | voice 只记证据（会这样说 / 不会这样说），校准只挂 voice。没有自动注入，只有弱提示，查不查由 AI 自己决定。 |

> 还有影子期：新上线的 recall 先跑 14 天影子期，只写日志不进对话，只推 Top-1，48 小时未处理自动通过，结束须本人确认。软删、恢复、导出都在。

---

## 📏 关键规则，一页看完

| 规则 | 数值 |
|---|---|
| 提示阈值 / 日志阈值 | 0.92 / 0.75，只读配置，代码里不写死 |
| 相似度权重 | cause 0.4、meaning 0.4、feeling 0.2，按可比字段归一化 |
| 只剩 feeling 可比 | 封顶 0.74，永远进不了提示档 |
| 时间衰减 | 活跃度 `0.5 ^ (天数 / 14)`，失活阈值 0.15 |
| recall 排序 | 综合相似度 × `(0.8 + 0.2 × 活跃度)` × 一致性乘数（0.97–1.0），阈值按加乘数前的分判 |
| 影子期 | 14 天或 recall 累计 30 次，先到为准；只推 Top-1；48 小时自动通过 |
| 坐标 | 只填三档（负 / 中 / 正、低 / 中 / 高），可留空；不许打小数分 |
| embedding | 必须向量余弦，不可用时 recall 失败关闭，commit 照常写并明示防重复检查跳过 |

弱提示只有固定模板，模板里只有相对时间，没有任何原文内容：

> 你上次留下过一条记录（{相对时间}）。需要时你可以自己查，不查也没关系。

---

## 🔑 环境变量

密钥只放环境变量，绝不写进代码、配置、文档。

| 环境变量 | 用途 |
|---|---|
| `RADIUS_API_TOKEN` | POST /mcp 的 `Authorization: Bearer` token，自己生成一串随机值放这里；主钥匙，什么都能调 |
| `RADIUS_AI_TOKEN` | 给机用的第二把钥匙（0.4.0）。机拿它只能调对话用的工具，校准、恢复、导出、影子期审阅、写日记只能主钥匙调；不配也行，那时只有 OAuth 发出来的访问令牌能当机的钥匙用 |
| `SELF_STATE_FEELING_EMBEDDING_URL` / `SELF_STATE_FEELING_EMBEDDING_API_KEY` | embedding 接入（向量余弦，任何 OpenAI 兼容的接口都行；本地不要 Key 的也能用，Key 留空就行；未配置时 recall 失败关闭，commit 照常写并明示防重复检查跳过） |
| `JULIUS_MCP_URL` / `JULIUS_MCP_TOKEN` | 日记直通（可选）：接已有的外部 daily_log 日记服务；没配时用 Radius 自带的内置日记（`data/diary.json`），不用另外装什么 |
| `RADIUS_DATA_DIR` / `RADIUS_CONFIG` / `RADIUS_HTTP_PORT` | 可选覆盖，默认 `data/`、`config.json`、28102 |
| `RADIUS_HTTP_HOST` | 可选覆盖，默认 `127.0.0.1`；只在 Docker 里由 compose.yaml 改成 `0.0.0.0`（宿主机一侧仍只映射到 `127.0.0.1`） |

**向量模型怎么选**：不绑死哪一家。本地免费就用 Ollama（`nomic-embed-text`，地址 `http://127.0.0.1:11434/v1/embeddings`，不用 Key）；想用免费额度就用 Google AI Studio 的 `gemini-embedding-001`；付费的 SiliconFlow、OpenAI 也行。模型名写在 `config.json` 的 `embedding.model` 里，地址和 Key 放环境变量，`.env.example` 里有现成的样子。

---

## 🧰 工具清单（16 个）

| 工具 | 说明 | 谁能调 |
|---|---|---|
| `radius_get` | 读当前状态，含软删回退；全删才返回 `state: "empty"`；顺带 `pending_count`（只给数字） | 拥有者和机 |
| `radius_recall` | 检索相似旧感觉；影子期模式只写 shadow_log，不进对话；embedding 不可用时明确报错（失败关闭） | 拥有者和机 |
| `radius_reflect` | 只读评估：unchanged / changed / uncertain | 拥有者和机 |
| `radius_commit` | 写新状态，输入含 voice；float 坐标拒绝；embedding 不可用时照常写并明示 `duplicate_check: skipped` | 拥有者和机 |
| `radius_weak_hint` | 只读 `updated_at` 的弱提示，不注入 | 拥有者和机 |
| `radius_calibrate_voice` | 只校 voice；无 voice 的记录拒绝 | 只拥有者 |
| `radius_soft_delete` | 软删一条记录（只打标记，不抹原文）；机调的时候删除人记为机 | 拥有者和机 |
| `radius_restore` | 恢复一条软删的记录 | 只拥有者 |
| `radius_export` | 导出 JSON，已删条目单独存放 | 只拥有者 |
| `radius_shadow_review` | 影子期审核：veto / 显式通过 / 汇总（含 48h 自动通过）/ 确认结束；veto、通过、结束只能由实例拥有者本人 | 只拥有者 |
| `radius_diary_read` | 读日记：默认最近 7 天、最新在前；传 `date` 读指定某一天；`recent_days` 最多 120 天、`max_entries` 最多 200 条，超了截断并在返回里标 `truncated=true` | 拥有者和机 |
| `radius_diary_write` | 写一条日记到指定日期（默认当天，Asia/Shanghai），读回唯一一条新记录才算写成 | 只拥有者 |
| `radius_diary_recall` | 按感觉翻日记：向量召回最近 120 天的日记（最多 200 条），阈值与 feeling-only 封顶 0.74 与 Episode 召回一致；向量缓存在 `data/diary_vectors.json`（只存向量与引用，不存正文） | 拥有者和机 |
| `radius_pending_add` / `radius_pending_list` / `radius_pending_done` | 攒话：一句话攒着，下次见面先说，说完划掉；只存 `data/pending.json`，每条只有 id / text / created_at / said，不参与相似度、不参与影子期、不主动推送 | 拥有者和机 |

---

## 🔑 两把钥匙 + 授权

两把钥匙分开放（0.4.0）。主钥匙只在你手里，机的钥匙漏了也进不了 Radius 本身。

**两把钥匙**

| 钥匙 | 存在哪 | 能调什么 |
|---|---|---|
| 主钥匙 `RADIUS_API_TOKEN` | 服务器环境变量（`/etc/radius.env`），只你知道 | 全部 16 个工具，外加批准 / 拒绝授权、查看 / 撤销已发的授权 |
| 机的钥匙 | 二选一：服务器环境变量 `RADIUS_AI_TOKEN`，或者 OAuth 发出来的访问令牌 | 只调对话用的 11 个工具（见下表），别的调了会明确返回 forbidden，不会悄悄降级、不会 500 |

**权限矩阵（机能调的 11 个）**

| 机能调 | 机不能调（只拥有者） |
|---|---|
| `radius_get`、`radius_recall`、`radius_reflect`、`radius_commit`、`radius_weak_hint`（对话主循环，规格 3.1–3.4、第六节） | `radius_calibrate_voice`（校准是拥有者的判断，规格第八节；机只负责把改好的说法拟出来） |
| `radius_soft_delete`（规格 7.1 原话：拥有者或机都能发起；删除人按钥匙记） | `radius_restore`（规格 7.1 只写了删除，没写恢复，恢复留给拥有者） |
| `radius_diary_read`、`radius_diary_recall`（只读日记，供对话翻） | `radius_export`（规格 7.2：拥有者的导出，默认含已删记录） |
| `radius_pending_add`、`radius_pending_list`、`radius_pending_done`（攒话本来就是机的：攒一句下次见面先说） | `radius_shadow_review`（规格 9.2：机看不见影子期候选；veto / 通过 / 结束都是拥有者的） |
| | `radius_diary_write`（日记是你自己的记录，机不替你写） |

机调 `tools/list` 也只会看到它能调的那 11 个。机拿主钥匙调、或者拿机的钥匙调拥有者专属的工具，都会返回 JSON-RPC `-32003 forbidden`，调用本身没有任何副作用。

**OAuth 授权：让它先敲门**

机没有现成的钥匙时，走授权拿一把。流程和授权页上画的一样：

1. 应用发起授权：`POST /oauth/authorize`，带 `client_id`、`redirect_uri`、`scope`（空格分隔）、`state`、`code_challenge`（PKCE S256）。服务端存一条待确认请求（10 分钟有效），返回 `authorization_id` 和打开授权页要带的参数。
2. 你在授权页上贴入主钥匙证明是你本人（页面的 `GET /oauth/requests?authorization_id=...` 会拿这把钥匙验证并取回这条请求），看清它申请了什么权限。
3. 你点同意：`POST /oauth/approve`，服务端发一个一次性授权码（10 分钟有效），并给你一个跳回应用的地址（`redirect_uri?code=...&state=...`）。点拒绝：`POST /oauth/deny`，跳回地址带 `error=access_denied`。
4. 应用拿授权码换访问令牌：`POST /oauth/token`，带 `grant_type=authorization_code`、`code`、`code_verifier`、`client_id`、`redirect_uri`。服务端验 PKCE（`SHA256(code_verifier)` 的 base64url 得等于 `code_challenge`），通过就发访问令牌——这就是一把机的钥匙，只能用在批准的 scope 里。授权码只能换一次，换过、过期、PKCE 对不上、应用或跳回地址对不上，都会返回 `invalid_grant`。
5. 随时收回：`GET /oauth/grants` 看已发的授权，`POST /oauth/revoke` 撤销一个，令牌立刻失效。命令行也行：`python3 -m src.cli auth list` / `python3 -m src.cli auth revoke --grant <id>`。

| 端点 | 谁调 | 说明 |
|---|---|---|
| `POST /oauth/authorize` | 应用 | 发起授权请求，scope 只能是下面列出的名字，空 scope 和未知 scope 都拒绝；`code_challenge_method` 只认 S256 |
| `GET /oauth/requests` | 拥有者（主钥匙） | 取一条待确认请求，或列出所有待确认的 |
| `POST /oauth/approve` | 拥有者（主钥匙） | 批准，发一次性授权码 + 跳回地址 |
| `POST /oauth/deny` | 拥有者（主钥匙） | 拒绝，跳回地址带 `error=access_denied` |
| `POST /oauth/token` | 应用 | 拿授权码 + PKCE 换访问令牌 |
| `GET /oauth/grants` | 拥有者（主钥匙） | 列出已发的授权（只给授权 id / 应用 / scope / 令牌前 8 位，不给令牌本身） |
| `POST /oauth/revoke` | 拥有者（主钥匙） | 撤销一次授权 |

**scope（授权页上本来就有的五个名字，加上一个）**

| scope | 给什么 |
|---|---|
| `radius:read` | 读此刻的感觉：`radius_get`、`radius_reflect`、`radius_weak_hint` |
| `radius:recall` | 召回相似的感觉：`radius_recall` |
| `radius:diary` | 读日记：`radius_diary_read`、`radius_diary_recall` |
| `radius:write` | 写新的感觉：`radius_commit` |
| `radius:queue` | 攒话：`radius_pending_add`、`radius_pending_list`、`radius_pending_done` |
| `radius:hide` | 藏起一条记录：`radius_soft_delete`（0.4.0 新增；授权页上会按原样列为自定义权限，之后前端可以在 scope 说明里给它补一句） |

校准、恢复、导出、影子期审阅、写日记不在任何 scope 里：OAuth 再怎么批也批不出去，只有主钥匙能调。授权页上 `radius:write` 那句“记录与校准新的感觉”写得宽了——校准不在里面，前端之后把那句改一下。

**存在哪**：待确认请求、授权码、授权记录都存在 `data/auth.json`（待确认请求和授权码各 10 分钟过期，见 `config.json` 的 `auth` 一节）。访问令牌只存 SHA-256 哈希，不存原文；原文只在发出来的那一刻返回一次，不写进任何文件或日志。

**前端之后怎么接**：钥匙页上，主钥匙（`radius_token`）还是归你登录和调接口用；机的钥匙（`radius_ai_key`）是给机的客户端用的——机的客户端调 `/mcp` 时 `Authorization: Bearer` 带那把就行。授权页上，登录那步贴主钥匙、调 `GET /oauth/requests` 验证并取请求；同意调 `POST /oauth/approve`，拒绝调 `POST /oauth/deny`；拿到授权码后应用自己调 `POST /oauth/token` 换令牌。这次不重做前端，只把接口写清楚。

---

## 📓 日记：两种后端，一套接口

`radius_diary_read` / `radius_diary_write` 的接口、120 天 / 200 条上限、`truncated` / `total_found` 返回都一样，用哪个由 `config.json` 的 `diary.backend` 决定：

| 值 | 含义 |
|---|---|
| `auto`（默认） | 配了外部日记服务就走外部，没配就走内置日记 |
| `external` | 只走外部 daily_log 服务 |
| `builtin` | 只走内置日记，即使配了 token 也走内置 |

**外部服务**：日记不住在 Radius。直通外部 daily_log 日记服务（工具 `daily_log`，action=read/write，按 Asia/Shanghai 日期分区，每条 `{content, time}`）。连接用的 URL 和 token 只从服务器环境变量读（`JULIUS_MCP_URL` / `JULIUS_MCP_TOKEN`，进程环境优先，其次 `RADIUS_ENV_FILE` 指定的文件，默认 `/etc/radius.env`），只许服务端用，不进代码、不进配置、不记日志。

**内置日记**（实例拥有者批准的 v0.3 补充，只给没有外部日记服务的人用）：存在 Radius 自己的 `data/diary.json`，一个 JSON 文件，按日期分条，每条 `{date, content, time}`。没有外部服务可接的人不用另外装日记服务，读写直接就能用；`radius_diary_recall` 也一样走这条路。两个后端之间不迁移、不复制、不改动对方的条目——一旦配了外部服务，就继续走外部服务，内置文件原样留在原地，不会被读、不会被写、不会被删。

Radius 自己不存页边留言——外部日记服务没有页边留言这个字段，这里也不发明一个。

**实现细节**：`radius_diary_recall`（feeling 必填，cause / meaning 可选）把查询与最近 120 天的日记条目都变成向量，余弦相似度排序返回。日记向量缓存在 `data/diary_vectors.json`：key 是条目位置的哈希，每条只存向量、内容 sha256 与 diary_ref，不存正文；内容变了失效重算，不存在的条目剪掉，模型变了整个缓存作废。日记条目没有衰减，不写影子日志。

`radius_recall` 排序在活跃度乘数之后再乘一个弱一致性乘数 `1 − 0.15 × (1 − congruence)`（即 `0.85 + 0.15 × 一致性`，0.97–1.0），比较查询与候选的愉悦 / 能量三档：同档 1.0、差一档 0.9、差两档 0.8，两档平均；某档缺失不计入。阈值仍按加乘数前的综合相似度判。返回里每条都有 congruence、congruence_multiplier 与 ranking_detail。

---

## 🚢 部署

### systemd 常驻 + nginx 反代（生产建议）

```bash
cd /opt/radius
python3 -m src.cli status     # 当前状态 + embedding 配置 + 影子期统计
```

- systemd 服务 `radius-mcp.service`：`WorkingDirectory` 指到仓库目录，`ExecStart=/usr/bin/python3 /opt/radius/src/http_server.py`，`Restart=on-failure`，token 经 `EnvironmentFile` 读，`Environment=RADIUS_HTTP_PORT=28102`。
- nginx 在域名上加一个 `location = /radius-mcp` 代理到 127.0.0.1:28102/mcp。只对 `/radius-mcp` 开跨域，不要把服务直接暴露在 0.0.0.0。
- 本机地址：`http://127.0.0.1:28102/mcp`（只绑 127.0.0.1，不绑 0.0.0.0）；健康检查：`GET /health` → `{"status":"ok","service":"radius"}`。
- 鉴权：POST /mcp 须带 `Authorization: Bearer` token，token 只存在服务器 `/etc/radius.env`（0600），无 token 或错 token 返回 401。主钥匙 `RADIUS_API_TOKEN` 什么都能调；机的钥匙 `RADIUS_AI_TOKEN`（没有就走 OAuth 发令牌）只能调对话用的 11 个工具，调拥有者专属的工具返回 JSON-RPC `-32003 forbidden`。token 值不写进任何代码、配置、文档。

### 🐳 Docker

```bash
docker compose up --build
# 服务跑在 http://127.0.0.1:28102，健康检查：curl http://127.0.0.1:28102/health
```

默认只绑本机回环，不直接对外暴露端口：容器内绑 `0.0.0.0` 是为了接住映射进来的连接，宿主机一侧只映射到 `127.0.0.1:28102`。远程要用，自己配 HTTPS 反代（nginx 像上面那样只加一个 `/radius-mcp` location）或 Cloudflare Tunnel，不要把 28102 直接暴露到公网。数据存在 `./data`（volume 挂载），不要把 `data/` 提交进仓库。如果 `docker.io` 拉不到基础镜像（国内网络常见），给 Docker 配一个镜像源再拉，Dockerfile 本身不用改。

### ⌨️ 命令行

```bash
python3 -m src.cli status     # 当前状态 + embedding 配置 + 影子期统计
python3 -m src.cli get        # 看现在的感觉（含软删回退）
python3 -m src.cli hint       # 新对话弱提示（只给 AI 看）
python3 -m src.cli commit --feeling "..." --reason "..."
python3 -m src.cli recall --feeling "..." --cause "..." --meaning "..."
python3 -m src.cli reflect --decision unchanged|changed|uncertain
python3 -m src.cli shadow-end            # 只看影子期是否跑满 + 待确认通知
python3 -m src.cli shadow-end --confirm --by owner   # 只有实例拥有者能确认结束
python3 -m src.cli export     # 导出 JSON 到 data/export.json
python3 -m src.cli auth list   # 看已发的 OAuth 授权（不列令牌原文）
python3 -m src.cli auth revoke --grant <id>   # 撤销一次授权，令牌立刻失效
python3 -m src.cli version    # 当前版本号
python3 -m unittest discover -s tests   # 全部测试（含 18 项验收）
```

embedding 从服务器环境变量读（`SELF_STATE_FEELING_EMBEDDING_URL` / `_API_KEY`，从 `RADIUS_ENV_FILE` 指定的环境变量文件读，默认 `/etc/radius.env`），`config.json` 里只写 model / provider，绝不写 URL / Key。

---

## 🌐 网页前端

Radius 有一个现成的网页前端：五页（此刻、时间线、日记、声音、钥匙），纸墨风。
它只有一个静态文件 `frontend/index.html`，自己没有后端，打开之后在页面里
填实例地址和钥匙，现调你服务器上的 MCP 接口。数据只来自你填的那个实例，
页面里没有任何示例数据。

托管有两种走法：走公网（自己的域名加证书，像 Ombre Brain 那样），
或者走内网（只在自己的内网里打开，不用域名和证书）。
两种都可以，页面是同一个文件，部署之前先选一种。
完整的步骤见 `docs/hosting.md`：

- 把 `frontend/` 放到服务器上（例如 `/var/www/radius`）。
- nginx 配一个域名：80 转 443，443 配证书，`root` 指到放文件的目录，
  再加一个 `location = /radius-mcp` 代理到本机 28102，只对它开跨域。
- `certbot --nginx -d 你的域名` 拿证书，`nginx -t && systemctl reload nginx`。
- 打开页面，实例地址填 `https://你的域名/radius-mcp`，登录卡贴主钥匙，
  钥匙页另外一格贴机的钥匙。

钥匙只存这个浏览器，下次打开不用再贴；换浏览器或点了“退出”要重新贴。

---

## 📚 文档

| 文件 | 是什么 |
|---|---|
| `design-spec.md` | Radius 设计规格书 v0.3（唯一实现规格） |
| `机的说明书.md` | 写给机看的使用说明书（中英双语），规格改了它跟着改 |
| `机的说明书.html` | 说明书的双语网页版，顶部中 / EN 按钮一键切换，纸墨风格 |
| `HANDOVER.md` | Claude Code 交接包 |
| `ACCEPTANCE.md` | 18 项验收 |
| `CHANGELOG.md` | 改动记录 |
| `frontend/index.html` | 网页前端（此刻、时间线、日记、声音、钥匙），只有一个静态文件，自己没有后端 |
| `docs/hosting.md` | 网页前端怎么挂到自己的域名上（nginx + 证书，照 Ombre Brain 的做法） |
| `DEPLOY-0.4.0.md` | 0.4.0 升级已有实例的部署计划（只给实例拥有者看，按步骤做） |
| `VERSION` | 当前版本号（`python3 -m src.cli version` 也能看） |
| `config.json` | 全部可调数字（阈值、权重、embedding、衰减、影子期） |
| `SECURITY.md` | 安全政策（支持的版本、漏洞怎么报告） |
| `CONTRIBUTING.md` | 贡献指南 |
| `CODE_OF_CONDUCT.md` | 行为准则 |

**模块（对齐规格第十二节）**

| 文件 | 职责 |
|---|---|
| `src/schema.py` | band 枚举、commit 输入、voice、校准、Episode |
| `src/embedding.py` | 唯一 embedding 接入，向量余弦，失败关闭 |
| `src/similarity.py` | 综合相似度：判空、可比字段、归一化、feeling 封顶 |
| `src/decay.py` | 活跃度 `0.5^(天数/14)`，失活阈值 0.15 |
| `src/radius_get.py` | 读当前状态，软删回退 |
| `src/radius_commit.py` | 写新状态，防重复提示；embedding 不可用时照常写并明示防重复未做 |
| `src/radius_reflect.py` | 只读评估 |
| `src/radius_recall.py` | 检索 + 认领后带出 voice；排序 `score × (0.8+0.2×活跃度) × 一致性乘数` |
| `src/congruence.py` | PAD 一致性：三档比较、同档 1.0 / 差一档 0.9 / 差两档 0.8，乘数 1−0.15×(1−congruence) |
| `src/diary_recall.py` | 日记向量召回：查询与日记条目向量化、余弦排序、向量缓存（只存向量与引用） |
| `src/pending.py` | 攒话：add / list / mark-said，存在 `data/pending.json` |
| `src/voice.py` | voice 与校准（只挂 voice） |
| `src/injection.py` | 弱提示（入参只有 updated_at），无自动注入 |
| `src/lifecycle.py` | 软删、恢复、导出 |
| `src/shadow.py` | 影子日志、Top-1、veto、48h 自动通过；跑满后只发待确认通知，结束须实例拥有者确认 |
| `src/store.py` | JSON 持久化（支撑模块，非规格工具） |
| `src/mcp_server.py` | MCP JSON-RPC 分发（initialize / tools/list / tools/call / ping），16 个工具；按调用者的钥匙过滤 tools/list，拥有者专属工具对机的钥匙返回 `-32003 forbidden` |
| `src/auth.py` | 两把钥匙与权限矩阵：主钥匙全通，机的钥匙只调对话用的 11 个工具；scope 到工具的映射 |
| `src/oauth.py` | OAuth 授权：待确认请求、一次性授权码（PKCE S256）、访问令牌的发放与撤销，存在 `data/auth.json`，令牌只存哈希 |
| `src/diary.py` | 日记适配器选择：外部 daily_log 的读/写（按日期分区），URL 与 token 只从服务器环境变量读；`diary.backend`（`auto` / `external` / `builtin`）决定走外部还是内置 |
| `src/builtin_diary.py` | 内置日记：没有外部日记服务时用，存在 `data/diary.json`，每条 `{date, content, time}`，接口与外部适配器一致 |
| `src/http_server.py` | 本机 HTTP 包装：POST /mcp（须 Authorization Bearer token，主钥匙或机的钥匙），GET /health，127.0.0.1:28102；另有 `/oauth/*` 七个端点 |
| `src/cli.py` | 命令行入口 |

---

## ❓ 常见问题

**调接口返回 401？**

一般是 token 不对，或者没带上。可以看一下客户端的 `Authorization: Bearer` 是不是和服务端的 `RADIUS_API_TOKEN` 是同一个值；如果服务端没设 token，就不鉴权，不过只建议本机调试这么跑。

**调接口返回 forbidden（`-32003`）？**

调用本身通过了鉴权，但这把钥匙不许调这个工具：机的钥匙（`RADIUS_AI_TOKEN` 或 OAuth 令牌）调了拥有者专属的工具（校准、恢复、导出、影子期审阅、写日记）。换主钥匙调，或者检查一下是不是拿错了钥匙。不是 500，不用重启服务。

**机的钥匙漏了怎么办？**

主钥匙没漏就没事：机的钥匙本来就进不了 Radius 本身。漏的是服务器环境变量里的 `RADIUS_AI_TOKEN`，换一个值、重启服务就行；漏的是 OAuth 发出来的令牌，在授权页或命令行里撤销那次授权就行（`python3 -m src.cli auth revoke --grant <id>`），令牌立刻失效，不用重启。

**recall 报错说 embedding 不可用？**

这是故意设计好的：没配 embedding 时 `radius_recall` 会明确报错，不会悄悄退回词频；`radius_commit` 不受影响，照常写，还会在返回里明说防重复检查跳过了。把 embedding 配好（见上面的环境变量表）就恢复了。配哪家都行，上面环境变量表下面写了三条路，本地免费、免费额度、付费的都能走。

**日记读不到？**

先看一下 `config.json` 的 `diary.backend`：`auto`（默认）是配了外部服务走外部、没配走内置日记；`builtin` 只走内置，不需要任何外部配置；`external` 只走外部服务，没配就会失败关闭。

**想报告安全问题？**

请不要开公开 issue，按 `SECURITY.md` 里写的私密渠道报告就好，我们会认真看。

**跑不起来？**

先跑一遍 `python3 -m unittest discover -s tests`，测试全过说明代码没问题，再按上面“十分钟跑起来”一节逐项核对环境变量和端口。

---

## 🤝 参与和许可

- 欢迎一起把 Radius 做得更好。开始之前，可以先看一下 `CONTRIBUTING.md`，里面写了怎么做贡献；有想法也可以先开个 issue 聊聊。
- PR 不用很大，小步一点一点来就好；提交前跑一遍测试，测试全过我们就更有信心合进去。
- 有建议、有疑问，或者用不起来，发邮件到 xuns1919@gmail.com。
- Radius 用 MIT 许可证开源，详见 `LICENSE`。

*情绪是光，只有这一刻。*
