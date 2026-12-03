# CHANGELOG — Radius v0.3

## 0.4.2 — 2026-12-03 — 声音页三组分段 + 底色落到后端

声音页的“敞开 · 温度 · 主导”和“底色”以前只是占位，后端没有字段。
现在后端有了，页面可以直接存、直接读，不用再写“接口没有这个字段”。

- Episode 层新增三个 band，与 `pleasure_band` / `arousal_band` 同一个模式：
  `openness_band`（收 / 中 / 开）、`temperature_band`（冷 / 中 / 暖）、
  `dominance_band`（弱 / 中 / 强）。可选、三档、可留空、不设默认值、
  不接受 float；只做后台分组参考，不参与 recall 排序、不进弱提示、不校准。
  `radius_commit` 接受这三个可选字段；`radius_get` / `radius_export` /
  commit 返回里与 pleasure_band / arousal_band 一起返回；旧数据缺失时
  返回空，不补默认值。
- voice 对象里新增可选字符串 `base_tone`（没有什么事发生的时候，
  祂大概是什么样子），与 observation / avoid 并列；随 voice 一起存、
  recall 认领后一起带出；校准仍只改 observation 和 avoid，不碰 base_tone。
- 规格书升到 v0.4.2（2.1、2.3、3.4、第五节、第八节、第十三节），验收
  新增第 19–21 项，第 1–18 项语义不变；216 个测试全过（204 个原有 + 12 个新增）。
- 本版只改后端和规格，前端没动。

## 0.4.1 — 2026-12-03 — 网页前端进仓库

开源项目现在是个完整的东西：后端 MCP + 能挂在自己域名上的前端网站，
而不只是一堆后端代码。

- 新增 `frontend/index.html`：网页前端（此刻、时间线、日记、声音、钥匙），
  只有一个静态文件，自己没有后端；打开之后填实例地址和钥匙，现调服务器
  上的 MCP 接口。文件里没有任何个人信息：没有名字、域名、IP、邮箱、
  日记内容、真实 token、默认实例地址。
- 新增 `docs/hosting.md`：照 Ombre Brain 的做法，写清怎么把前端挂到
  自己的域名上（nginx 80 转 443、443 配证书、`root` 指到前端目录、
  `location = /radius-mcp` 代理到本机 28102 只对它开跨域、
  `certbot --nginx` 拿证书、页面里填什么地址和钥匙）。
- README 加了“网页前端”一节，文档表里也补了这两处。
- 18 项验收保持通过；204 个测试全过。

## 0.4.0 — 2026-12-03 — 两把钥匙分开 + OAuth 授权

发布之后的两件工作，一起做。新增功能、向后兼容：主 Token 什么都能调，
和以前一样；机的钥匙只能调对话用的工具。

**第一件：钥匙分开的服务端**

- 新增第二把服务端凭证 `RADIUS_AI_TOKEN`（环境变量，`.env.example`
  里有空位，生成用 `openssl rand -hex 32`）。`src/http_server.py`
  同时接受主钥匙和机的钥匙；`src/mcp_server.py` 按钥匙定角色，
  `tools/list` 也只列出该角色能调的工具。
- 权限矩阵（`src/auth.py`，每一条都有依据，写在模块注释里）：
  机能调 11 个——`radius_get` / `radius_recall` / `radius_reflect` /
  `radius_commit` / `radius_weak_hint`（对话主循环，规格 3.1–3.4、
  第六节）、`radius_soft_delete`（规格 7.1 原话：拥有者或机都能
  发起，删除人按钥匙记）、`radius_diary_read` /
  `radius_diary_recall`（只读日记）、`radius_pending_add` /
  `radius_pending_list` / `radius_pending_done`（攒话本来就是机的）。
  机不能调 5 个——`radius_calibrate_voice`（规格第八节：校准是拥有者
  的判断，机只拟改好的说法）、`radius_restore`（规格 7.1 只写了删，
  没写恢复，恢复留给拥有者）、`radius_export`（规格 7.2：拥有者的
  导出，默认含已删记录）、`radius_shadow_review`（规格 9.2：机看不
  见影子期候选）、`radius_diary_write`（日记是拥有者自己的记录，
  机不替她写）。
- 机调拥有者专属的工具返回 JSON-RPC `-32003 forbidden`，调用本身
  没有任何副作用；不是 500，不用重启。`radius_soft_delete` 的删除人
  按钥匙记，机调的时候记为机，调用方自己传的 `deleted_by` 不算数。
- 18 项验收保持通过；`tools/list` 在主钥匙下仍是 16 个工具。

**第二件：OAuth 授权后端**

- 只用标准库，不加新依赖。流程和授权页上画的一样：
  `POST /oauth/authorize` 发起（带 `client_id`、`redirect_uri`、
  `scope`、`state`、`code_challenge`，只认 PKCE S256）→ 拥有者在
  授权页上贴主钥匙验证并看清申请的权限 → `POST /oauth/approve`
  批准发一次性授权码（10 分钟有效），或 `POST /oauth/deny` 拒绝 →
  应用拿授权码 + `code_verifier` 调 `POST /oauth/token` 换访问令牌。
- 访问令牌就是一把机的钥匙：调 `/mcp` 时 `Authorization: Bearer`
  带它，只能用在批准的 scope 里。授权码只能换一次；过期、换过、
  PKCE 对不上、应用或跳回地址对不上，都返回 `invalid_grant`。
- scope 沿用授权页上本来就有的五个名字（`radius:read` /
  `radius:recall` / `radius:diary` / `radius:write` /
  `radius:queue`），再加一个 `radius:hide`（藏起一条记录）。校准、
  恢复、导出、影子期审阅、写日记不在任何 scope 里，OAuth 再怎么批
  也批不出去。授权页上 `radius:write` 那句“记录与校准新的感觉”写
  得宽了——校准不在里面，前端之后把那句改一下。
- 拥有者随时能查看和撤销：`GET /oauth/grants`、
  `POST /oauth/revoke`，命令行 `python3 -m src.cli auth list` /
  `auth revoke --grant <id>`；撤销后令牌立刻失效。
- 待确认请求、授权码、授权记录存在 `data/auth.json`（请求和授权码
  各 10 分钟过期，见 `config.json` 的 `auth` 一节）。访问令牌只存
  SHA-256 哈希，不存原文；原文只在发出来的那一刻返回一次，不写进
  任何文件或日志。
- `机的说明书.md` 跟着改到 v0.4.0：校准那步改成机拟稿、拥有者执行；
  工具表加了谁能调一列；钥匙与授权写进第一、第五节。`机的说明书.html`
  是说明书的网页版，这次没重建，之后从新版 .md 重新生成一次。

**测试**：新增 `tests/test_permissions.py`（矩阵：每个工具 × 两种
角色、tools/list 按角色过滤、删除人按钥匙记、scope 限制）与
`tests/test_oauth.py`（授权全流程、PKCE 对不上、授权码过期、授权码
重用、撤销后失效、未知 scope、非拥有者批准、拒绝流程），
`tests/test_auth.py` 补了 HTTP 层面的双钥匙测试；全量测试 204 个
全过（175 原有 + 29 新增），18 项验收保持通过。


## 0.3.1 — 2026-12-03 — 向量模型不再绑死一家

之前默认写死 SiliconFlow / BAAI/bge-m3，别人想用还得先花钱配一家
付费服务。现在默认不绑任何一家：

- `config.json` 的 `embedding.model` / `provider` 默认留空，部署的
  人自己选；也可以用 `SELF_STATE_FEELING_EMBEDDING_MODEL` /
  `_PROVIDER` 环境变量填。
- Key 改成可选：本地不要 Key 的接口（比如本机 Ollama）留空就能
  用，不发 Authorization 头；需要 Key 的照常发 Bearer。
- `.env.example` 和 README 里写了三条路：本地 Ollama 免费、
  Google AI Studio 免费额度、SiliconFlow / OpenAI 这类付费的。
- 已经按老默认配好的实例，模型是写在 `config.json` 里的，同步这
  版时记得先把模型和 provider 挪到环境变量里，或者保留原来的
  `config.json`，不然 recall 会因为模型没配而失败关闭。

## Unreleased

- 仓库整理（对标同类开源仓库后补齐）：新增 GitHub Actions CI（`.github/workflows/ci.yml`，Python 3.12，每次 push 和 PR 跑全量测试）、`SECURITY.md`、`CODE_OF_CONDUCT.md`、issue / PR 模板、`.dockerignore`、`VERSION` 文件、`pyproject.toml`；`CONTRIBUTING.md` 扩写；`.gitignore` 补齐 Python 常规忽略项；README 加徽章、常见问题和文档索引；`src/cli.py` 新增 `version` 子命令。

## 2026-12-03 — 内置日记（实例拥有者批准的 v0.3 补充，只给没有外部日记服务的人用）

有人没有外部日记服务，所以 Radius 自己再带一个内置日记。这不是照抄别人，是
v0.3 的补充：接口、120 天 / 200 条上限、`truncated` /
`total_found` 返回和原来完全一样。

- 新增 `src/builtin_diary.py`：内置日记存在 Radius 自己的
  `data/diary.json`，一个 JSON 文件，按日期分条，每条
  `{date, content, time}`（date 是 Asia/Shanghai 日期，time 是写
  入时的 UTC 时间戳）。接口与外部适配器完全一致
  （read_diary_by_date / read_recent_diary / write_diary /
  recent），`diary_ref.source` 是 `radius.builtin_diary`，与
  Julius 的 `julius.daily_log` 区分；`radius_diary_recall` 不用改
  就能翻内置日记。
- `src/diary.py` 新增后端选择：`resolve_diary_backend` /
  `external_configured` / 新版 `default_adapter(config,
  data_dir)`。`config.json` 里加 `diary.backend`：`auto`（默认，
  `JULIUS_MCP_TOKEN` 已设置走外部、没设置走内置）、`external`
  （只走外部服务，没配就失败关闭）、`builtin`（只走内置，即使有
  token 也走内置）。未知值拒绝，不悄悄 reinterpret。两个后端之间
  不迁移、不复制、不改动对方的条目；选了内置时外部服务一次也不
  会被碰，选了外部时内置文件一次也不会被读或写。
- `src/mcp_server.py` 的 `_diary()` 按 config + data_dir 建适配器
  （测试注入的适配器仍然优先）；`radius_diary_read` /
  `radius_diary_write` 的工具说明写明后端选择。工具数不变，仍
  是 16 个。
- 已部署的实例保持 `diary.backend: auto`，且 token 已配，所以继
  续走外部 daily_log 服务；`data/` 里也不会多出 `diary.json`。
- 测试：新增 `tests/test_builtin_diary.py` 25 个（内置读写、按日
  期取、120 天窗口、上限截断、文件格式、跨实例持久、损坏文件读
  空、后端选择四种组合、手动 builtin 压过 token、手动 external
  无服务时失败关闭、MCP 经内置的读写往返、auto 未配走内置、auto
  已配走外部、外部挂了只报 `diary_unavailable` 不崩其他工具、
  日记向量召回能翻内置条目、工具数仍 16）；全部测试 170 个全过
  （145 原有 + 25 新增）。

## 2026-12-03 — 攒话（实例拥有者批准的 v0.3 补充，Radius 自己的做法）

一句话攒着，下次见面先说，说完划掉。不是照抄心潮的 Wake Bridge：
不做队列系统、不做梦境、不做思念评分、不做定时推送、不主动推送。

- 新增 `src/pending.py` 与三个 MCP 工具 `radius_pending_add` /
  `radius_pending_list` / `radius_pending_done`（共 16 个工具）。
  攒话存在 `data/pending.json`，每条只有 id / text / created_at /
  said 四个字段，不评分、不打标签、不排优先级。`radius_pending_list`
  只读还没说过的，按攒的时间正序——最先攒的先说；`radius_pending_done`
  把一条标为已说过（已说过的再标一次也不报错）；空文本、不存在的
  id 拒绝。攒话不参与相似度、不参与影子期、不影响感觉本身。
- `radius_get` 的返回（state 为 current 与 empty 时都有）顺带一个
  `pending_count`，只给数字，不展开内容；内容只通过
  `radius_pending_list` 拿。
- 测试：新增 `tests/test_pending.py`（加/读/标已说、空列表、空文本拒
  绝、未知 id 拒绝、重复标已说、`radius_get` 只带数字不带内容、MCP
  工具），`tests/test_mcp.py` 与 `tests/test_diary.py` 的工具数 13 改
  为 16；全部测试 143 个全过（131 原有 + 12 新增）。

## 2026-12-03 — 向量召回补充：日记向量召回 + 情绪一致性重排（实例拥有者批准“两样都加”）

v0.3 补充，不是 v0.3 本身改动：阈值（0.92 / 0.75）、feeling-only 封顶
0.74、衰减（半衰期 14 天、失活 0.15）、活跃度乘数 0.8+0.2×活跃度，
全都不动。

1. **日记向量召回**：新增 `src/diary_recall.py` 与 MCP 工具
   `radius_diary_recall`（共 13 个工具）。输入 feeling（必填）+
   cause / meaning（可选），用现有 embedding 模块（BAAI/bge-m3）把查询
   与最近 120 天的日记条目（经 `radius_diary_read` 的路子读，最多
   200 条）变成向量，余弦相似度排序返回，带 score、classification、
   diary_ref、date、time、content。阈值与 Episode 召回一致（≥0.92
   提示档、0.75–0.92 日志档，低于 0.75 不返回）；只给 feeling 的查询
   同样封顶 0.74。日记向量缓存在 `data/diary_vectors.json`，key 是
   条目位置（date | time | entry_index）的哈希，每条只存向量、内容
   sha256 和 diary_ref——缓存里绝没有日记正文；内容变了失效重算，
   不存在的条目剪掉，模型变了整个缓存作废；只在有变化时才写盘。
   日记召回是只读的：不写日记服务、不写影子日志，日记条目也没有
   衰减/活跃度乘数。
2. **情绪一致性重排（PAD congruence）**：新增 `src/congruence.py`，
   `radius_recall` 排序在活跃度乘数之后再乘一个弱一致性乘数
   1 − 0.15×(1 − congruence)，即批准的 0.85+0.15×一致性，范围
   0.97–1.0。一致性比较查询与候选 Episode 的愉悦/能量三档：同档
   1.0、差一档 0.9、差两档 0.8，两档取平均；某档任一边缺失就不计入，
   两档都缺失时一致性为 1.0（不调整）。阈值判断仍用加乘数之前的
   综合相似度，重排只排先后，绝不改变谁进提示档、谁进日志档。
   返回里每条都明示 congruence、congruence_multiplier、
   congruence_detail 与 ranking_detail（写明三项相乘的算式）。
   `radius_recall` 的输入新增可选的 pleasure_band / arousal_band
   （非法值拒绝，不悄悄存）。配置只新增 `similarity.congruence_span`
   0.15 一个数。
   - 写法说明：乘数在代码与 config 里只用单 span 参数
     `1 − span×(1 − congruence)` 表示，不写 0.85 这个字面值——v0.3
     验收第 4 项禁止 0.85 字面值出现在 src / config.json（它是被
     否掉的 v0.2 阈值），此处 0.85 只是乘数底数、不是阈值；等价关系
     写在这里备查：1 − 0.15×(1 − congruence) = 0.85 + 0.15×congruence。
- 测试：新增 `tests/test_diary_recall.py`（排序、阈值、封顶、缓存复用/
  失效、缓存文件无正文、embedding 不可用失败关闭、MCP 工具）与
  `tests/test_congruence.py`（三档组合、乘数范围、阈值不受重排影响、
  无 band 时向后兼容、MCP band 非法拒绝），`tests/test_mcp.py` 与
  `tests/test_diary.py` 的工具数 12 改为 13；全部测试 131 个全过
  （111 原有 + 20 新增）。
- 真实验证（只读，不报内容）：待服务器同步后跑，见 ACCEPTANCE.md。

## 2026-12-03 — 日记读取上限放开（九月份之后一次全读）

- `src/diary.py`：`read_recent_diary` 上限由 recent_days 最多 31 天 /
  max_entries 最多 50 条（照外部日记服务的适配器抄的），放开到 recent_days
  最多 120 天、max_entries 最多 200 条；超了仍按上限截断，返回里写明
  `truncated=true` 和截断前找到的 `total_found`。`read_recent_diary`
  返回改成 dict（entries/recent_days/max_entries/total_found/truncated），
  `src/mcp_server.py` 的 `_diary_read` 一并改成透传这些字段，不再另截。
- 真实验证（只读，不报内容）：MCP 调 `radius_diary_read`
  recent_days=120、max_entries=200，一次返回 120 天内的全部日记
  （truncated=false）。
- 测试：`tests/test_diary.py` 新增 3 个（超 31 天的记录能读到、超上限
  截断并标注、MCP 返回带 truncated），全部测试 111 个全过。

## 2026-12-03 — 日记直通外部 daily_log

- 新增 `src/diary.py`：直通外部 daily_log 日记服务的适配器
  （工具 `daily_log`，action=read/write，按 Asia/Shanghai 日期分区，
  每条 `{content, time}`），读法与外部日记服务的适配器一致
  （initialize 拿 session、tools/call、SSE/JSON 解析、按日期读、
  写后读回唯一一条新记录才算写成）。URL 与 token 只从服务器环境
  变量读（`JULIUS_MCP_URL` / `JULIUS_MCP_TOKEN`，进程环境优先，
  其次 `RADIUS_ENV_FILE` 指定的文件，默认 `/etc/radius.env`），
  不进代码、不进配置、不记日志。
- 新增两个 MCP 工具（共 12 个）：`radius_diary_read`（默认最近 7 天、
  最新在前；传 `date` 读指定某一天）、
  `radius_diary_write`（写一条到指定日期，默认当天）。
- 决定：不要另外做一套。Radius 自己不存日记、不存页边留言；
  外部日记服务没有页边留言这个字段，这里也不发明一个。`radius_diary_note`
  不做。
- 鉴权（同日另做）：POST /mcp 须带 `Authorization: Bearer` token，
  token 只存在服务器 `/etc/radius.env`（0600），systemd 经
  `EnvironmentFile` 读；无 token 或错 token 返回 401。token 值不写
  进任何代码、配置、文档。
- 测试：新增 `tests/test_diary.py` 23 个（解析、日期逻辑、写回确认、
  MCP 两工具，写路径只用 mock 测），全部测试 108 个（85 原有 + 23 新增）
  全过。
- 真实验证（只读）：最近 7 天 0 条；按日期读指定日期的日记，与外部
  服务返回的数量一致。生产数据验证前后未动。

## 2026-12-03 — MCP 服务器（v0.3，后端不变）

- 新增 `src/mcp_server.py`（JSON-RPC 分发：initialize、tools/list、
  tools/call、ping，照已有的 `handle` 形态）与 `src/http_server.py`
  （127.0.0.1:28102，POST /mcp，GET /health）。业务逻辑全部复用已有
  `src/*` 模块，未重写、未改规格默认值。
- 暴露 10 个工具：核心四个 `radius_get` / `radius_recall` /
  `radius_reflect` / `radius_commit`，加 `radius_weak_hint`、
  `radius_calibrate_voice`、`radius_soft_delete` / `radius_restore`、
  `radius_export`、`radius_shadow_review`。无自动注入，无新前端。
- systemd 服务 `radius-mcp.service`（enable + active），端口 28102
  （事前 `ss` 检查空闲），只绑 127.0.0.1，未开新公网端口。
- nginx：在已有的反代配置之外新增 `location = /radius-mcp`
  （proxy 到 127.0.0.1:28102/mcp），`nginx -t` 通过后 reload。
  公网地址 `https://your-domain.example/radius-mcp` 已验证可用。
- 测试：新增 `tests/test_mcp.py` 25 个，全部测试 82 个（57 原有 + 25 新增）
  全过。（写操作验证用临时数据目录 `/tmp/radius-mcp-verify`，事后已删除）。
- 偏离规格：无。

## 2026-12-03 — v0.3 首次实现

- 按设计规格书 v0.3 与交接包 8 步实施，18 项验收见 `ACCEPTANCE.md`。
- embedding：`siliconflow` / `BAAI/bge-m3`，URL 与 Key 只从服务器环境变量读，
  `config.json` 只填 model / provider。
- 偏离规格：无。

## 已决定（2026-12-03，实例拥有者批准）

1. **recall 排序活跃度弱乘数**：由 `final = 综合相似度 × (0.5 + 0.5 × activity)`
   改为 `final = 综合相似度 × (0.8 + 0.2 × activity)`（乘数范围 0.8–1.0）。
   理由：0.5–1.0 的跨度会让很像但稍旧的记录被不太像但很新的记录在排序上
   挤下去；0.8–1.0 只在分数接近时排先后，不决定谁像谁不像。只改这一处公式
   与对应测试，阈值、权重、衰减公式（`0.5^(天数/14)`、失活 0.15）本身没动。
2. **embedding 不可用时 commit 的处理**：commit 照常写入 Episode，不再整体
   报错不写。返回里明确写 `duplicate_check: {status: "skipped",
   reason: "embedding_unavailable"}`，同时记一条 `duplicate_check_skipped`
   日志并在 warnings 里明示；绝不退回词频 / TF-IDF / 关键词给假分，
   绝不悄悄跳过。recall 本身仍失败关闭（明确报错）。
   理由：感觉是核心，丢一条感觉比少一次防重复提示严重；防重复只是守卫。
3. **影子期结束**：跑满 14 天或 30 次 recall 后，系统自动算 veto 率并生成
   一条待确认通知（写进 `shadow_state.end_notification`，状态
   `pending_confirmation`），只有实例拥有者显式确认（`shadow.confirm_end(by="owner")`
   或 CLI `shadow-end --confirm --by owner`）才把 `shadow_state.ended` 置 true；
   不确认就一直留在影子期，不自动放开；AI和系统都不能代为确认。
   另修了一处隐患：`shadow.is_active` 原来按天数 / 次数自动返回 False，
   现在只看 `ended`，跑满只产生通知、不自动结束。

## 待决定

- 无。本轮三条已全部决定并落实。
