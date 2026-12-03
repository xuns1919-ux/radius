# Radius v0.3 — 验收报告（2026-12-03）

- 测试：`python3 -W ignore -m unittest discover -s tests`
  → `Ran 57 tests in 0.063s / OK`（57 个测试，含 18 项验收，全部通过；
  2026-12-03 落实实例拥有者批准的三条决定后新增 5 个测试：乘数 1 个、
  commit embedding 不可用 1 个、影子期确认 3 个）
- 三条决定（2026-12-03，实例拥有者批准，见 `CHANGELOG.md`“已决定”）：
  乘数改为 `0.8+0.2×活跃度`；embedding 不可用时 commit 照常写并明示
  防重复未做，recall 仍失败关闭；影子期跑满后只发待确认通知，
  结束须实例拥有者确认，不自动放开。
- 真实 embedding 烟囱测试（直接调 SiliconFlow）：
  `model: BAAI/bge-m3 provider: siliconflow url: https://api.siliconflow.cn/v1/embeddings`
  向量 3 条，维度 1024；`cosine(相同,相同)=1.0`，`cosine(安心,累)=0.7009`
- CLI 端到端（`/tmp/radius-smoke` 临时副本，真实 embedding，事后已删除）：
  commit 两条 → get 返回最新 → recall 命中一条（score 0.9758，prompt 档）
  → 弱提示模板正确 → 影子 Top-1 一条待审 → 导出 episodes=2、deleted=0

## 18 项验收（逐项证据）

1. **commit 不填 band 能成功，float 被拒** — `test_acc01`：
   commit 不填 band 写入成功，bands 为 null；`pleasure=0.3` → ValueError，未存入。
2. **无小数坐标外泄** — `test_acc02`：get / 导出 / 弱提示三处输出里没有
   pleasure / arousal 字段（只剩 `*_band` 枚举，本次为 null）。
3. **场景像 > 措辞像** — `test_acc03`：措辞像、cause/meaning 不同 → 0 候选；
   措辞不同、场景意义相同 → score 0.996，进入提示档以上。
4. **阈值读配置，无旧阈值** — `test_acc04`：src + config.json 全文搜不到旧阈值；
   `prompt_threshold` 0.92→0.999 后，0.996 分的候选由 prompt 变 log。
5. **新对话只有弱提示** — `test_acc05`：context 里 feeling / voice 均为 null；
   弱提示与模板逐字一致：`你上次留下过一条记录（3 小时前）。需要时你可以自己查，不查也没关系。`
6. **voice 只在认领后出现** — `test_acc06`：recall 候选 `voice_included=False`；
   claim 后返回 voice observation“话变少了，先听对方说完”。
7. **不重复、不双重身份** — `test_acc07`：同一次 recall 候选 id 唯一，
   当前状态的 Episode 不出现在候选里。
8. **影子只推 Top-1，48h 自动通过** — `test_acc08`：一次 recall 只写 1 条影子日志；
   49 小时无人处理 → `judgement: auto_passed`，无提醒。
9. **veto 可追溯** — `test_acc09`：veto 后影子日志 `judgement=vetoed`，
   其 `episode_id` 与被 veto 的 Episode 一致。
10. **软删与恢复** — `test_acc10`：软删后默认 recall 为空，`include_deleted`
    能查到且带 `deleted_at`；恢复后默认列表重新可见，删除记录仍在 ops_log。
11. **导出结构完整** — `test_acc11`：导出 JSON 可解析，episodes=1、
    deleted_episodes=1（分开存放），含 current_state 与 calibrations。
12. **空字段降级** — `test_acc12`：cause/meaning 都空、feeling 几乎一样
    （余弦 ~0.999）→ 封顶 0.74，进不了 recall 候选、不提示；
    meaning 空、cause+feeling 可比时 score=(0.9×0.4+0.5×0.2)/0.6=0.7667，
    分母只按可比字段归一化。
13. **空对空不算像** — `test_acc13`：cause/meaning 双方都空时
    `comparable_fields == ['feeling']`，不白拿 cause/meaning 权重。
14. **影子期不采认领** — `test_acc14`：影子日志 `claim_intent=null`、
    `claim_intent_status=not_collected_in_shadow`；新对话 context 里
    没有任何 shadow 候选。
15. **commit 带 voice** — `test_acc15`：schema 校验输出里直接有 voice 字段；
    带 voice 的 commit 写入成功，不带 voice 的 commit 也成功。
16. **校准只挂 voice** — `test_acc16`：`calibrations[]` 在 voice 下，
    original/revised 都是 `{observation, avoid[]}` 对象；校准前后
    feeling / cause 逐字不变；无 voice 的记录发起校准被拒绝并说明原因。
17. **软删回退** — `test_acc17`：连续 commit 三条，删最新一条后 get 返回
    “第二条”并带 `fell_back_from_deleted: true`；三条全删后 get 返回
    `state: "empty"`、feeling 为 null，不报错、不返回已删记录。
18. **算子落盘** — `test_acc18`：config 里 embedding 为
    `BAAI/bge-m3` / `siliconflow`；embedding 配置清空后 recall 抛
    `EmbeddingUnavailableError`（失败关闭，无词频回退）；**commit 不再
    失败关闭**（2026-12-03 实例拥有者批准的新行为）：用同一个空配置客户端
    commit 仍写入 Episode（episodes=2），返回
    `duplicate_check={status: "skipped", reason: "embedding_unavailable"}`，
    日志里有 `duplicate_check_skipped`；活跃度
    0 天≈1.0、14 天≈0.5、28 天≈0.25；`inactive_threshold=0.15`（非 null）。

## 三条决定后的新增验证（2026-12-03，实例拥有者批准）

- **乘数 0.8+0.2×活跃度** — `test_features.TestRecall.
  test_recall_multiplier_is_0_8_to_1_0`：14 天前的 Episode（活跃度≈0.5），
  综合分 0.996 → `final_score` 0.8964（= 0.996×0.9）；旧公式会是 0.747。
- **commit embedding 不可用照常写** — `test_tools.TestCommit.
  test_commit_writes_when_embedding_unavailable`：空配置客户端 commit
  仍写入（episodes=2），`duplicate_check` 为 skipped /
  embedding_unavailable，warnings 里明示“防重复检查未做”，日志里有
  `duplicate_check_skipped`；`test_acc18` 同样覆盖。
- **影子期结束须实例拥有者确认** — `test_features.TestShadow` 新增 3 个测试：
  跑满 14 天 → `check_end_ready` 生成唯一一条 `pending_confirmation`
  通知（`reason: duration_days_reached`），`ended` 仍为 False，
  `is_active` 仍为 True，AI / None 确认均被拒绝，只有
  `confirm_end(by="owner")` 置 `ended=True` 且通知变 confirmed，
  再确认一次被拒绝；跑满 30 次 → `reason: max_recalls_reached`，
  重复检查不重复生成通知；未跑满时确认被拒绝。

## MCP 服务器验收（2026-12-03）

- 文件：`src/mcp_server.py`、`src/http_server.py`、`tests/test_mcp.py`
  （25 个新增测试）；`src/*` 业务模块未改。
- 端口：28102（事前 `ss` 检查空闲），只绑 127.0.0.1；
  systemd `radius-mcp.service`：enabled，active (running)，
  `GET 127.0.0.1:28102/health` → `{"status":"ok","service":"radius"}`。
- 公网：nginx `location = /radius-mcp`（文件
  `/etc/nginx/sites-enabled/your-domain.example`，新增 12 行），`nginx -t`
  通过后 reload；`POST https://your-domain.example/radius-mcp`
  initialize 返回 `serverInfo: {name: "radius", version: "0.3"}`，
  tools/list 返回 10 个工具，radius_get 返回 `state: "empty"`；
  同一地址从外网 curl 验证同样通过。
- 测试：`python3 -W ignore -m unittest discover -s tests` →
  `Ran 82 tests in 0.116s / OK`（57 原有 + 25 新增 MCP，全过）。
- 本机验证（临时数据目录 `/tmp/radius-mcp-verify`，端口 28103，
  真实 embedding，事后已删除；生产实例只做只读调用）：
  initialize / tools/list（10 个工具，四个核心在列）/ radius_get 空状态
  `state: "empty"` → radius_commit 写一条（含 voice，
  `duplicate_check: checked`，真实 embedding）→ radius_get 返回
  “很安心” → radius_recall 命中 1 条（score 1.0，prompt 档，
  `voice_included: false`），影子 Top-1 一条 pending，
  `claim_intent: null` → radius_reflect unchanged（只读，落盘文件不变）
  → radius_weak_hint 模板正确（“你上次留下过一条记录（刚才）。……”）
  → radius_calibrate_voice 追加 pending 校准，feeling / cause 不变
  → radius_export episodes=1、deleted=0 → radius_shadow_review veto
  后 summary `vetoed: 1, veto_rate: 1.0` → float commit 被拒 -32602
  → 软删后 get 回空状态，恢复后正常。

## 日记直通验收（2026-12-03）

- 文件：`src/diary.py`、`tests/test_diary.py`（23 个新增测试）；
  `src/mcp_server.py` 只加两个工具分发，`src/store.py` 未动（Radius
  不存日记）。
- 工具：`radius_diary_read` / `radius_diary_write`，tools/list 共 12 个。
  read 默认最近 7 天、最新在前；传 `date` 读指定某一天。write 写后
  读回唯一一条新记录才算写成，写路径测试只用 mock，不往真实日记写。
- 测试：`python3 -W ignore -m unittest discover -s tests` →
  `Ran 111 tests / OK`（108 原有 + 3 新增，全过）。
- 真实验证（只读调用，不报内容）：最近 7 天 0 条；按日期读指定日期
  的日记，与外部服务返回的数量一致。
- 鉴权：无 token 调 POST /mcp 返回 401；带 token 调 tools/list 返回
  12 个工具，`radius_diary_read` 默认 7 天 0 条、按日期读有返回。

- 上限放开（2026-12-03）：`read_recent_diary` 上限由 31 天 / 50 条放开
  到 120 天 / 200 条，超了截断并在返回里标 `truncated=true` 和
  `total_found`；`_diary_read` 不再另截。真实验证（只读，不报内容）：
  MCP 调 `radius_diary_read` recent_days=120、max_entries=200，一次返回
  120 天内的全部日记（truncated=false）。

## 补充：向量召回（2026-12-03，实例拥有者批准“两样都加”）

v0.3 补充，不改 18 项验收本身。

- 日记向量召回：`radius_diary_recall`，tools/list 共 13 个工具。
  阈值与 feeling-only 封顶与 Episode 召回一致；向量缓存在
  `data/diary_vectors.json`（只存向量、内容 sha256 与 diary_ref，
  缓存文件里无日记正文——测试断言）。
- 情绪一致性重排：`radius_recall` 返回每条带 congruence、
  congruence_multiplier、congruence_detail、ranking_detail；阈值仍按
  加乘数前的综合相似度判（测试：0.8 分的 log 档候选经 0.97 重排后
  仍为 log 档）。乘数在代码与 config 里只用单 span 参数
  `1 − 0.15×(1 − congruence)` 表示（等价于 0.85+0.15×congruence），
  验收第 4 项禁用的 0.85 字面值未出现在 src / config.json（全量测
  试含该项，全过）。
- 测试：`python3 -W ignore -m unittest discover -s tests` →
  `Ran 131 tests / OK`（111 原有 + 20 新增，全过）。本地验证一致；
  曾有一处测试不 hermetic（`test_embedding_unavailable` 在有真实
  embedding 配置的环境里读到真实配置而未按预期失败），已改为 mock
  掉环境读取后通过。
- 真实验证（只读，不报内容），公网 MCP（带 token）：
  tools/list 共 13 个工具，含 `radius_diary_recall`；
  `radius_diary_recall`（feeling+cause+meaning）对最近 120 天的日记：
  候选 0 条；只给 feeling 的查询同样 0 条（封顶 0.74 < 0.75，符合设
  计）。直接算分复核：没有一条 ≥0.75——0 命中是分数本身没到阈值，
  不是通路问题；向量缓存已生成（`data/diary_vectors.json`，模型
  BAAI/bge-m3）。另用临时实例（临时数据目录，事后已删）验重排：
  两条文本完全相同、档位相反的 Episode，score 同为 1.0000、同为
  prompt 档，final 分别为 1.0000（congruence 1.0）与 0.9700
  （congruence 0.8），排序与算式与设计一致。
  注意：0.75 的阈值对日记偏严——日记召回按这个阈值平时可能很少
  命中，是否放宽阈值或改打分方式，等实例拥有者决定，不在这里自作主张。

更新（2026-12-03）：攒话三个工具（`radius_pending_add` /
`radius_pending_list` / `radius_pending_done`）上线后，tools/list
共 16 个工具；全量测试 173 个，全过（`Ran 173 tests / OK`）。上面
写的 13 工具 / 131 测试是写这节当时的数字，留作记录。

## 偏离规格

无。

## 待决定

无。原先 3 条已于 2026-12-03 经实例拥有者批准并落实，见 `CHANGELOG.md`
“已决定”一节。

## 更新（2026-12-03）：0.3.1 向量模型不再绑死一家

`config.json` 的 embedding 默认改成空，由部署的人自己选；Key 可选，
本地 Ollama 这类不要 Key 的接口留空就能用，不发 Authorization 头。
新增 `tests/test_embedding.py`（无 Key 不发鉴权头、有 Key 照常发
Bearer）；`test_acc18_operators_pinned` 改为断言默认 model /
provider 为空。全量测试 175 个，全过（`Ran 175 tests / OK`）。
上面写的 13 工具 / 131 测试、16 工具 / 173 测试是写当时记录的
数字，留作记录。

## 更新（2026-12-03）：0.4.0 两把钥匙分开 + OAuth 授权

新增功能、向后兼容；18 项验收保持通过。

- 钥匙分开：`src/auth.py`（权限矩阵与 scope 映射）、`src/mcp_server.py`
  （按钥匙定角色、tools/list 按角色过滤、拥有者专属工具返回
  `-32003 forbidden`）、`src/http_server.py`（同时接受主钥匙和机的钥
  匙）。主钥匙下 tools/list 仍是 16 个工具；机的钥匙下是 11 个。
- OAuth 后端：`src/oauth.py` + `src/http_server.py` 的 `/oauth/*`
  七个端点（authorize / requests / approve / deny / token /
  grants / revoke），只用标准库；PKCE 只认 S256；授权码一次性、10 分
  钟有效；访问令牌只存 SHA-256 哈希；撤销后立刻失效。`config.json`
  新增 `auth` 一节（请求与授权码有效期，各 600 秒）。
- `机的说明书.md` 改到 v0.4.0（校准改成机拟稿、拥有者执行；工具表加
  谁能调一列）。`机的说明书.html` 这次没重建，之后从新版 .md 重新
  生成一次。
- 测试：`Ran 204 tests / OK`（175 原有 + 29 新增：`tests/test_permissions.py`
  9 个、`tests/test_oauth.py` 17 个、`tests/test_auth.py` 补 3 个）。
  覆盖：每个工具 × 两种角色、tools/list 过滤、删除人按钥匙记、scope
  限制、OAuth 全流程、PKCE 对不上、授权码过期、授权码重用、撤销后
  失效、未知 scope、非拥有者批准、拒绝流程、令牌原文不落盘。
