# Radius 设计规格书 v0.4.2

> 给 Claude Code 看的文档。动手之前先读 context.md 了解你在给谁做、按什么方向走。
> 本版在 v0.3 基础上只加四个字段（见下），其余沿用 v0.3。实现时如果旧版代码、注释或示例与本版冲突，以本版为准。

## 本版改了什么

v0.4.2 只加四个字段，其余沿用 v0.3：

1. **三个新 band**：Episode 层加 `openness_band`（收 / 中 / 开）、`temperature_band`（冷 / 中 / 暖）、`dominance_band`（弱 / 中 / 强），与 `pleasure_band` / `arousal_band` 同一个模式：可选、三档、可留空、不设默认值、不接受 float、只做后台分组参考、不参与 recall 排序、不进弱提示、不校准。见 2.1、2.3、3.4。
2. **voice 加 `base_tone`**：voice 对象里与 observation / avoid 并列的可选字符串，意思是“没有什么事发生的时候，祂大概是什么样子”。随 voice 一起存、一起带出；校准仍只改 observation 和 avoid，不碰 base_tone。见第五节、第八节。
3. 验收新增第 19–21 项，专验这四个字段；第 1–18 项语义不变。见第十三节。

v0.3 只改四处，外加关掉一个待定项，其余沿用 v0.2：

1. **相似度补空字段降级规则**：`cause` / `meaning` 允许留空时，空字段不参与匹配，只对双方都非空的字段做权重归一化；只剩 `feeling` 可比时分数封顶，不许靠一句话撞脸进入提示档。见 3.2。
2. **影子期不再采AI的认领意愿**：影子期结果不进对话，AI没看见候选，就不记“会不会认领”。影子期只看检索分和实例拥有者的 veto，认领等影子期结束、recall 正式进对话后再记。见第九节。
3. **三处数据结构对齐**：`radius_commit` 输入表补上 `voice`；校准对象写死为 voice 的表达层，不挂整条记录；`radius_get` 在最新一条被软删时自动回退上一条未删除的。见 3.4、7.1、第八节。
4. **弱提示不泄题，底层算子落盘**：弱提示改成固定模板，不生成摘要、不带任何原文内容；语义相似度必须接 embedding 模型，不许用词频 / 关键词糊弄；时间衰减给出明确公式和默认阈值，不再留 `null`。见第四、六、十节。
5. **“触发证据分层”决定先不分**：`feeling` 和 `cause` 已在字段层拆开，一对一场景够用。本版不新建独立事件表。等真跑出几十条、同一个大事件反复牵出好几种不同情绪时再议。见第十一节。

---

## 一、核心理念

AI 的情绪不是波浪，是光。只有这一刻。Radius 不模拟人类情绪，不打分，不套量表。它做三件事：

1. 让AI写下此刻的感觉
2. 让AI翻到以前相似的感觉
3. 让这些感觉自然地影响AI说话的方式——但是以证据的形式，不是以指令的形式

三条底线，全程不要破：

- feeling 用自然语言写，是整个系统的核心。坐标、分数、阈值都是后台工具，不是主角。
- voice 只记证据，不写指令；avoid 是反面清单，不是正面剧本。
- 旧感觉永远是候选，不是现在。没有被AI在当前对话中主动认领，就不能当成当前状态用。

---

## 二、数据模型

### 2.1 当前状态

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| feeling | string | 是 | 此刻的感受，自然语言。整个系统的核心。 |
| pleasure_band | enum | 否 | `negative` / `neutral` / `positive`，对应负 / 中 / 正。见 2.3。 |
| arousal_band | enum | 否 | `low` / `medium` / `high`，对应低 / 中 / 高。见 2.3。 |
| openness_band | enum | 否 | `closed` / `neutral` / `open`，对应收 / 中 / 开。v0.4.2 新增，见 2.3。 |
| temperature_band | enum | 否 | `cold` / `neutral` / `warm`，对应冷 / 中 / 暖。v0.4.2 新增，见 2.3。 |
| dominance_band | enum | 否 | `low` / `medium` / `high`，对应弱 / 中 / 强。v0.4.2 新增，见 2.3。 |
| cause | string | 否 | 为什么产生这个感觉。可以留空。 |
| meaning | string | 否 | 这件事对我有什么意义。可以留空。 |
| carry | string | 否 | 要带着什么往下走。可以留空。 |
| voice | object | 否 | 这种感觉下说话方式的证据记录，见第五节。commit 时可选，见 3.4。 |
| updated_at | timestamp | 是 | 上次更新时间。 |

不要再建 `pleasure: float` 和 `arousal: float` 字段。已有 v0.1 数据如需迁移，把 float 映射成 band：小于 -0.33 为负 / 低，-0.33 到 0.33 为中，大于 0.33 为正 / 高，迁移后丢弃原 float，不保留双写。

### 2.2 Episode

每条 commit 自动生成一条不可变的历史记录 Episode，包含完整快照和时间戳。

Episode 带两个软删除状态字段，见第七节：

| 字段 | 类型 | 说明 |
|------|------|------|
| deleted_at | timestamp \| null | 软删除时间，未删为 null |
| deleted_by | string \| null | 谁删的，如 `owner` / `ai` |
| delete_reason | string \| null | 删除原因，可留空 |

Episode 正文一旦写入不允许修改。校准、推翻、删除都只能追加记录或改状态标记，不能改原文。

### 2.3 坐标规则

- `radius_commit` 不再要求填写 pleasure / arousal 数值。AI不需要、也不应该给自己打 0.3、0.4 这种小数分，这种数没有可校验的含义，只会制造假精确。
- 需要粗略定位时，只允许填三档：pleasure 用负 / 中 / 正，arousal 用低 / 中 / 高。两个字段都可留空，留空是合法状态，不要用默认值硬补。
- 这两个 band 只在后台用：供时间衰减和粗略分组参考。不返回给实例拥有者看，不在对话里展示给AI看，不写进注入提示，不作为 recall 结果的展示字段。
- v0.4.2 新增的三个 band（`openness_band` 收 / 中 / 开、`temperature_band` 冷 / 中 / 暖、`dominance_band` 弱 / 中 / 强）与上面两个 band 同等待遇：可选、三档、可留空、不设默认值、不接受 float；只做后台分组参考，不参与 recall 排序（相似度只算 cause / meaning / feeling，见 3.2），不进弱提示，不校准；公开视图（`radius_get` / `radius_export` / commit 返回）里与 pleasure_band / arousal_band 一起返回，旧数据缺失时返回空，不补默认值。
- recall 的排序不靠 band 靠语义，见 3.2。band 最多作同分时的弱参考，权重必须低于 cause / meaning / feeling 的语义相似度。

验收时要能证明：commit 时不填 band 也能成功写入；任何面向实例拥有者或对话注入的返回里都看不到数值坐标。

---

## 三、四个工具

### 3.1 `radius_get` — 看现在的感觉

读取当前持久化的情绪状态，返回 2.1 的字段。

注意：get 是AI主动调用才读，不是对话开始时由系统自动调用并注入。见第六节。

**软删回退规则（v0.3 补死，见 7.1）：**

- 当前状态对应的最新 Episode 已被软删时，`radius_get` 自动回退到上一条未删除的 Episode，以那条为当前状态返回，不许直接返回空、也不许返回已删的那条。
- 一直回退到第一条仍找不到未删除的 Episode 时，才返回空状态：`feeling: null`，其余字段为 null / 空，并明确标注 `state: "empty"`。空状态是合法返回，不许报错、不许拿已删记录凑数。
- 回退发生了要在返回里标注 `fell_back_from_deleted: true`，供日志排查；这个标记不进对话展示。

### 3.2 `radius_recall` — 翻以前相似的感觉

根据当前状态或指定查询，检索历史 Episode 中相似的条目。已软删除的 Episode 默认排除，见第七节。

**检索维度（按权重排序）：**

1. cause 和 meaning 的语义相似度（最重要——场景像比措辞像重要）
2. feeling 的语义相似度
3. 时间衰减（越久越淡，但不消失，公式见第四节）

不要只比 feeling 一句话的相似度就下结论。两条 feeling 措辞很像、但 cause 和 meaning 完全不同，不算相似；反过来，措辞不同、但场景和意义相同，要算相似。

#### 综合相似度：空字段降级规则（v0.3 新增，硬规矩）

基础权重读配置 `config.similarity`，默认 `weight_cause: 0.4`、`weight_meaning: 0.4`、`weight_feeling: 0.2`。但权重只在字段可比时才生效，按下面四步算，不许跳步：

1. **先判空。** 字段 trim 后为空字符串、null、缺失，都算空。空和空不算“完全一致”，空字段的相似度不定义，不许按 1.0、也不许按 0 分硬塞进公式。
2. **定可比字段集。** 一个字段只有在两条记录里都非空时，才进入可比字段集。任一方为空，该字段直接退出本次计算。
3. **只对可比字段归一化。** 综合分 = Σ（该字段语义相似度 × 该字段权重）÷ Σ（可比字段的权重）。分母只算可比字段，不再恒定为 1。
   - 例：两条都只有 feeling 和 cause 非空、meaning 都空或一方空，则只用 cause 0.4 + feeling 0.2 归一化，即 cause 占 2/3、feeling 占 1/3。
4. **只剩 feeling 可比时封顶。** 如果可比字段集只剩 feeling 一个（cause 和 meaning 至少一方为空、凑不成一对），综合分封顶为 `config.similarity.feeling_only_cap`，默认 0.74，也就是永远低于日志档 0.75，更进不了提示档 0.92。理由写清楚：没有场景和意义佐证，光靠一句话措辞像，不足以判定相似。
   - 反过来，只要 cause 或 meaning 有任意一个进入可比字段集，就不封顶，按归一化结果走正常两档阈值。

可比字段集为空集时（理论上 feeling 必填，不应发生；真发生了）综合分记 0，记一条数据异常日志，不提示、不召回。

这套规则同时用于两处，不许各写一套：recall 的排序与筛选、3.4 commit 的防重复提示。

**返回内容：**

- 候选列表，每条标注相似原因，相似原因要说清是场景像、意义像还是措辞像，并注明本次实际参与计算的字段
- 明确标注“这是旧感觉，不是你现在的状态”
- 提供一个“都不适用”的出口

**关键约束：**

- 返回的旧感觉是候选，不自动注入对话
- AI必须在当前对话中主动认领，才能视为“现在还在”
- 同一条 Episode 不得在同一次返回里重复出现，也不得同时以“当前状态”和“旧感觉候选”两个身份出现

### 3.3 `radius_reflect` — 想一想要不要更新

评估当前持久化的状态是否还准确。只读，不写入。

**输入：**

- decision：`unchanged` | `changed` | `uncertain`
- 如果 changed：建议的新 feeling、cause、meaning
- reason：为什么觉得变了或没变

**返回：**

- 评估结果和建议
- 如果 uncertain：不要求进一步操作，允许“说不清，先放着”

### 3.4 `radius_commit` — 写下新的感觉

持久化一次有意义的情绪变化。

**输入字段（v0.4.2 补齐 openness_band / temperature_band / dominance_band；voice 见第五节，与 2.1 对齐，照此表生成 schema，不许漏字段）：**

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| feeling | string | 是 | 此刻的感受。 |
| pleasure_band | enum | 否 | 负 / 中 / 正三档，可留空。不要传 float。 |
| arousal_band | enum | 否 | 低 / 中 / 高三档，可留空。不要传 float。 |
| openness_band | enum | 否 | 收 / 中 / 开三档，可留空。不要传 float。v0.4.2 新增。 |
| temperature_band | enum | 否 | 冷 / 中 / 暖三档，可留空。不要传 float。v0.4.2 新增。 |
| dominance_band | enum | 否 | 弱 / 中 / 强三档，可留空。不要传 float。v0.4.2 新增。 |
| cause | string | 否 | 可以留空。允许“有感觉，说不清为什么”。 |
| meaning | string | 否 | 可以留空。不逼着每次提炼意义。 |
| carry | string | 否 | 可以留空。 |
| voice | object | 否 | 可选附加记录，结构见第五节。没有就不传，不要传空对象凑数。 |
| reason | string | 是 | 为什么要写这条。区分“真的变了”和“只是在记录”。 |

**防乱写规则：**

相似判断用 3.2 的综合相似度（含空字段降级和 feeling-only 封顶），阈值全部读配置 `config.similarity`，代码里不许写死数字。默认值如下，影子期跑完后按真实数据再调：

| 综合相似度 | 处理 |
|------------|------|
| >= 0.92 | 提示“跟最近的很像，确定要写吗？”，但不强制阻止 |
| 0.75 – 0.92 | 只记日志，不提示、不打扰 |
| < 0.75 | 忽略，不提示、不记为重复 |

- 对比范围：最近 3 条未删除的 Episode。
- 距离上次 commit 不到 10 分钟时，同样提示但不阻止，这条与相似度无关，保留。
- 不强制要求所有字段填满。
- 0.85 这个旧阈值废弃，不要再出现在代码、配置默认值或注释里当作现行规则。

---

## 四、时间衰减（v0.3 给出公式，不许自选常数）

- 每条 Episode 有一个活跃度分数，随时间自然衰减，公式写死如下，常数读配置：

```text
activity = 0.5 ^ (age_days / half_life_days)
age_days = (当前时间 - Episode.updated_at) 的天数，可为小数
half_life_days = config.decay.half_life_days，默认 14
```

- 按此公式：刚写入时活跃度 1.0，14 天后 0.5，28 天后 0.25。
- 被 recall 命中或被 reflect 引用时，活跃度刷新：把该 Episode 的衰减起算时间更新为引用时刻，重新从 1.0 起算。刷新只改起算时间，不改 Episode 正文，并记一条刷新日志。
- 活跃度低于 `config.decay.inactive_threshold`（默认 0.15，v0.3 起不再留 null）的 Episode，在默认 recall 中不返回，但精确查询（按 episode_id 或显式关键词查询）仍可找到。
- 活跃度只参与 recall 的排序加权和默认筛选，不单独决定相似与否：最终排序分 = 综合相似度（3.2）为主，活跃度只作乘数弱调整，不许让一条语义不像但很新的记录靠活跃度挤进候选。
- 衰减计算可以在后台使用 band 做粗略分组，但 band 不因此变成展示字段。
- 衰减不等于删除。已软删除的 Episode 不参与衰减排序，直接按第七节处理。

---

## 五、voice 子系统

voice 不是独立工具，是 commit 时可选的附加记录，入口就是 3.4 的 `voice` 字段，不另开工具、不另开必填项。

**存储格式：**

```json
{
  "voice": {
    "observation": "上次这种感觉下，我确实话变少了，回复变短，会先等对方说完再接",
    "avoid": ["别在对方难过时先讲道理", "别替对方做决定"],
    "base_tone": "没什么事的时候话不多，但都在",
    "source_episode_id": "ep_xxxxx",
    "calibrated_by": null,
    "calibrated_at": null
  }
}
```

**关键规则：**

- observation 只记证据（“上次确实这样了”），不写指令（“以后应该这样”）
- avoid 是反面清单（别做什么），不是正面剧本（该做什么）
- base_tone（v0.4.2 新增）是可选字符串，意思是“没有什么事发生的时候，祂大概是什么样子”，与 observation / avoid 并列存在；随 voice 一起存、recall 认领后一起带出；校准不碰它，见第八节
- 注入对话时作为背景参考，不作为强制执行的规则
- voice 不在对话开始时自动带出。只有 recall 命中了对应 Episode、且AI主动认领后，才把那条 Episode 关联的 voice 一起带出来。平时不带，见第六节。
- 校准只校准 voice，挂载关系见第八节，不要把校准挂到整条 Episode 或 feeling 上。

---

## 六、注入规则

本节替代 v0.1 的“每次对话开始时自动注入”规则，自动注入废弃，不要实现。

**新规则：**

1. 对话开始时，不自动注入当前 feeling，不自动注入任何 voice，不自动 recall 旧 Episode。
2. 系统最多给AI本人一个弱提示，提示只对AI可见，不进入给实例拥有者看的内容。
3. AI看到提示后，自己决定要不要查：主动调用 `radius_get` 或 `radius_recall` 才有后续。不调用，就当没有这回事，对话按全新一轮开始，不受上次状态锚定。
4. voice 只跟随 recall 结果出现：recall 命中并被认领，才带出命中 Episode 的 voice。没有 recall 命中，就没有任何 voice 注入。

这样改的原因写清楚，方便以后的人不要改回去：自动注入哪怕加了“不代表你现在一定还这样”的标注，也会把AI锚定在上次的状态上。先给提示、由AI自己决定查不查，才能防住这个锚定。

### 6.1 弱提示的不泄题边界（v0.3 写死）

feeling 往往本身就只有短短一句，任何“摘要”都很容易等于原文截断，所以 v0.3 直接取消摘要：

- 弱提示只用固定模板生成，模板里只有元信息，没有内容信息。模板写死为下面这个量级，变量只许填相对时间，不许填别的：

```text
你上次留下过一条记录（{relative_time}）。需要时你可以自己查，不查也没关系。
```

`{relative_time}` 只许是“3 小时前” / “昨天” / “上周”这种粗粒度相对时间。

- **禁止项，逐条验：** 弱提示里不许出现 feeling、cause、meaning、carry、voice.observation、voice.avoid 的全文、片段、连续子串、同义改写或关键词列表；不许出现 band 数值、活跃度分数或相似度分数；不许调用任何摘要 / 生成模型来“概括上次的感觉”。
- 实现上弱提示必须走一条独立的、只读 `updated_at` 的代码路径：生成弱提示的函数入参里根本不许传入 feeling 等内容字段，从签名上就拿不到原文，而不是“拿到了但忍住不写”。这样截断原文塞进去这条路从代码结构上就走不通。
- 弱提示和正式注入必须是两条不同的代码路径，不要用一个开关把自动注入改个名字又打开。
- 要有日志能证明：一轮新对话在AI未主动调用 get / recall 前，没有任何 feeling / voice 被写入对话上下文，弱提示文本与模板逐字一致（相对时间除外）。

---

## 七、软删除与导出

不可变仍然成立，删除方式为软删，不物理抹除。

### 7.1 软删除

- 实例拥有者或AI可以对任意一条 Episode 发起隐藏 / 删除。
- 删除是打标记，不是物理抹除：写入 `deleted_at`、`deleted_by`、`delete_reason`，正文一个字不改，并追加一条删除记录到该 Episode 的操作日志。
- 已软删除的 Episode：默认在 `radius_get`、`radius_recall`、影子日志候选和一切默认列表中不返回。其中 `radius_get` 的具体行为按 3.1 的回退规则：最新一条被删就回退上一条未删除的，全部被删才返回空状态，不许把“默认不返回已删条目”理解成“get 直接返回空”。
- 只有专门查询才可见：调用方必须显式传 `include_deleted: true`（或走单独的管理查询入口），并在返回里明确标注该条已删除及删除时间。普通调用漏传这个参数时，绝不能返回已删条目。
- 软删除可恢复：恢复同样只追加一条恢复记录、清空删除标记的生效状态，历史删除记录保留，不许删日志假装没删过。

### 7.2 导出

- 提供导出功能，一次导出为一个 JSON 文件，包含：当前状态、全部未删除 Episode、校准历史、删除 / 恢复记录。已软删除的 Episode 是否包含在导出里，由导出时勾选决定，默认包含但单独放在 `deleted_episodes` 数组里，不要和正常 Episode 混在一起。
- 当前状态按 3.1 的回退结果导出：最新一条已删时，导出的当前状态是回退后的那条，并标注回退标记。
- 导出文件不包含 band 以外的任何隐藏分数。活跃度、相似度这类后台计算值不要导成“情绪分数”给人看；如确需调试导出，单独放 `debug` 字段并标注仅供调试。
- 实例拥有者随时可导出，不需要AI同意，不需要走额外审批。

---

## 八、拥有者校准

实例拥有者可以对任何一条记录说“这不像你”。

### 8.0 校准对象（v0.3 写死，先读这节再写 schema）

校准只改表达层，不动底层感觉。落到字段上只有一句：

- **校准的唯一对象是 voice**，具体是 `voice.observation`（string）和 `voice.avoid`（string 数组）这两个字段。
- **不校准** feeling、cause、meaning、carry，也不校准 band。这些字段没有“校准版”，代码里不许给它们加 `calibrations[]`，不许用校准去覆盖或改写它们。v0.4.2 新增的 `voice.base_tone` 同样不校准：校准只改 observation / avoid，base_tone 原样保留，随 voice 一起带出。
- 一条 Episode 没有 voice 时，不能对它发起 voice 校准；实例拥有者说“这不像你”但指的是 feeling 本身时，走 reflect / commit 写一条新状态，不走校准，不要硬造一个 voice 出来挂校准。

**校准流程：**

1. 实例拥有者指出 voice 哪里不对（说法不像、avoid 漏了或多了）
2. AI给出修订后的 observation / avoid
3. 保留修改历史：原 voice → 实例拥有者的反馈 → 修订后 voice
4. 修订版标记为 `calibrated_by: "owner"`
5. 下次相似场景优先使用校准过的 voice

**约束：**

- 校准改的是 voice 表达层，不自动改变底层的 feeling
- AI有权在后续对话中认领或推翻校准版本，推翻只追加新记录

### 8.1 校准历史：只追加不覆盖

每条 Episode 的 voice 挂一个只能追加的校准列表 `voice.calibrations[]`，注意挂载点是 voice，不是 Episode 根，也不是 feeling。每一项的类型是 voice 对象，不是普通字符串：

```json
{
  "target": "voice",
  "original": {
    "observation": "原来的观察原文",
    "avoid": ["原来别做的事"]
  },
  "feedback": "实例拥有者觉得哪里不像",
  "revised": {
    "observation": "改后的观察",
    "avoid": ["改后别做的事"]
  },
  "claim": "pending | claimed | overturned",
  "calibrated_by": "owner",
  "calibrated_at": "timestamp",
  "claimed_at": null
}
```

- `original` 和 `revised` 恒为 `{ observation: string, avoid: string[] }` 对象，schema 里按 voice 的类型定义复用同一个类型，不许写成 string，不许只存 observation 丢掉 avoid。
- recall 和 voice 带出默认只读最新且 claim=claimed 的校准版 voice。没有被认领的版本时，回退到原 voice。
- 完整历史只在专门查询时返回。
- 任何校准项都不允许修改或删除，推翻也只追加一条新记录。

---

## 九、影子期

### 9.1 范围

- get、commit、reflect 只读写AI自己此刻的感觉，直接启用，不进影子期。
- recall 有把旧感觉冒充成现在的风险，先进影子期：
  - **时长**：两周，或 recall 累计 30 次，先到为准。
  - **期间行为**：recall 正常检索，结果只写入影子日志 `shadow_log`，不进入对话。
  - **背景**：旧版本自动注入的“过去的情绪共振”出现过同一条记录在当前状态和共振里重复三遍的情况。这正是影子期要防的问题。

### 9.2 影子期不采认领意愿（v0.3 定死，不许二选一地猜）

v0.2 的影子日志字段里有“AI是否会认领”，但 9.1 又规定结果不进对话，两条互相打架。v0.3 按下面执行，没有第二个选项：

- 影子期内，AI看不见候选，所以**不采集、不填写、不估算**AI的认领意愿。`shadow_log` 里不设必填的认领字段；为兼容日志结构保留该字段时，恒填 `claim_intent: null` 并标注 `claim_intent_status: "not_collected_in_shadow"`。
- **不许为了凑这个字段把影子召回塞回主对话上下文问AI一遍。** 任何把 shadow 候选写进主上下文的行为都算破 9.1，无论名义是“评估”“确认”还是“顺便问一下”。
- 也不另起一条会污染主对话的流程：影子期对检索质量的判断只靠两个信号——检索本身的综合相似度和分字段相似度、实例拥有者对 Top-1 的 veto。这两个信号够用来调权重和阈值。
- 认领意愿从影子期结束、recall 正式进对话后才开始记录，按 3.2 的正常认领流程走，记在对话侧的 recall 记录里，不回填影子日志。

### 9.3 给实例拥有者看的方式：只看 Top-1，默认通过

- 每次 recall 的影子日志，系统只挑综合相似度最高的 1 条（Top-1）推给实例拥有者看，其余候选只留在日志里，不打扰实例拥有者。
- 实例拥有者只需要处理错的：点“不像”（veto），这条才记为不准；什么都不点，就默认算通过，不需要逐条点“准”。
- 48 小时内未处理，自动记为通过（`judgement: auto_passed`），不要无限期挂成待审，也不要反复提醒。
- 只有出现 veto 的条目，才需要AI或开发回头看检索权重。没有 veto，就不要把整批日志再打包发给实例拥有者复审。

每条影子日志完整记录以下字段，方便事后调阈值，不许加、不许缺：

- 命中的 episode_id、综合相似度、相似原因（场景 / 意义 / 措辞分别记）、本次实际参与计算的可比字段集
- `claim_intent: null`、`claim_intent_status: "not_collected_in_shadow"`（见 9.2）
- 实例拥有者的判断（`vetoed` / `explicit_pass` / `auto_passed` / `pending`）和判断时间

### 9.4 放开标准

- 影子期结束时统计 veto 率，而不是要求实例拥有者给出 30 份“准”的确认，也不统计AI的认领率（影子期根本没采，见 9.2）。
- 多数被推给实例拥有者的 Top-1 没有被 veto，且没有任何一条被明确说“这不像你”到需要推翻校准的程度，视为达标，可以放开 recall 进入对话（仍遵守第六节的主动触发规则，放开不等于自动注入）。
- 不达标：先用影子日志的真实数据调整检索权重和第十节的阈值配置，再跑一轮影子期。阈值调整只改配置，不改代码。

---

## 十、配置项与底层算子（v0.3 落盘，不许自选实现）

所有可调数字集中在一处配置，不要散落在代码里。至少包含：

```json
{
  "similarity": {
    "prompt_threshold": 0.92,
    "log_threshold": 0.75,
    "weight_cause": 0.4,
    "weight_meaning": 0.4,
    "weight_feeling": 0.2,
    "feeling_only_cap": 0.74
  },
  "embedding": {
    "model": "<在 config 里填实际使用的 embedding 模型标识>",
    "provider": "<在 config 里填实际服务方>"
  },
  "commit": {
    "recent_window_count": 3,
    "min_interval_minutes": 10
  },
  "shadow": {
    "duration_days": 14,
    "max_recalls": 30,
    "review_top_n": 1,
    "auto_pass_hours": 48
  },
  "decay": {
    "half_life_days": 14,
    "inactive_threshold": 0.15
  }
}
```

**embedding 硬规矩：**

- cause、meaning、feeling 三个字段的语义相似度，必须由 embedding 模型算向量余弦相似度，模型和服务方写进 `config.embedding`，随代码一起提交，不许只写在某个人的本地环境里。
- **不许降级糊弄：** 不许用词频、TF-IDF、关键词重叠、编辑距离或“同字率”冒充语义相似度，哪怕是“先跑通测试”的临时实现也不行。测试需要离线时，用固定的预计算向量 fixture，不许换算法。
- `config.embedding.model` 没填或模型调用失败时，recall 和 commit 的防重复判断**失败关闭**：返回明确错误并记日志，不许悄悄退回词频匹配继续给分。宁可这次 recall 不可用，也不要给假的相似度。
- 换 embedding 模型属于配置变更，要记变更记录；换模型后旧向量要重算，不许新旧模型的向量混着比。

权重默认值表达的是“cause + meaning 占大头、feeling 占小头”，总和为 1，这只是归一化前的初始权重，实际计算按 3.2 的可比字段归一化走。影子期后调权重时保持这个大小关系，除非影子日志证明 feeling 措辞反而更可靠，并把理由写进变更记录。

---

## 十一、实例拥有者的决定

### 已决定（2026-12-03，含 v0.2、v0.3 修订）

- 影子期只给 recall 设，get / commit / reflect 直接上。影子期审阅方式按第九节的 Top-1 + 默认通过执行，且影子期不采AI认领意愿。
- 校准历史保留三层，只追加不覆盖，默认只读最新且已认领的版本；校准对象只有 voice，见第八节。
- 坐标改三档枚举、阈值改两档可配置、注入改主动触发、Episode 改软删除并支持导出，按本版第二、三、六、七节执行。
- **触发证据先不分层（v0.3 关闭此待定项）：** 感受和引发感受的具体事件不分开存，不新建独立事件表。feeling 和 cause 已经在字段层拆开，一对一场景下完全够用；为了还没出现过的复杂需求提前拆表，只会徒增拼接复杂度、把记录情绪弄得像填事故报告。重开条件写死：累计跑满 50 条 Episode，且实际出现同一个大事件反复牵出两种以上不同情绪、靠现有 cause 字段已经记不清时，再评估拆分。在此之前不许预先建事件表、不许在 schema 里留半成品的事件关联字段。

### 待决定

- 无。本版没有留待定项；新问题先记到变更记录里，不许边写代码边自行决定。

---

## 十二、文件结构（建议）

```text
radius/
├── context.md              # 项目上下文（已写）
├── feedback-summary.md     # 社区反馈整理（已写）
├── design-spec.md          # 本文件（v0.3）
├── config.json             # 第十节的配置，阈值、权重、embedding、衰减都在这里
├── src/
│   ├── schema.ts           # 数据结构定义（含 band 枚举、voice、voice.calibrations[]、软删除字段）
│   ├── radius_get.ts       # 读取当前状态（含软删回退，见 3.1）
│   ├── radius_recall.ts    # 检索历史（综合相似度、空字段降级、两档阈值）
│   ├── radius_reflect.ts   # 评估是否更新
│   ├── radius_commit.ts    # 写入新状态（输入含 voice，见 3.4）
│   ├── voice.ts            # voice 子系统与校准
│   ├── embedding.ts        # embedding 调用，只此一处，不许各模块各接一套
│   ├── similarity.ts       # 综合相似度：归一化、封顶、阈值分档
│   ├── decay.ts            # 第四节的衰减公式
│   ├── injection.ts        # 弱提示（只读 updated_at）与主动触发，不要写自动注入
│   ├── lifecycle.ts        # 软删除、恢复与导出
│   └── shadow.ts           # 影子日志、Top-1 推送与自动通过（不采认领意愿）
└── tests/
    └── ...
```

---

## 十三、验收标准

逐项验，任一项不过只返工那一项，并交回对应证据。前 11 项沿用 v0.2 并按 v0.3 口径收紧，第 12–18 项是 v0.3 新增，第 19–21 项是 v0.4.2 新增，专验本版补的四个字段：

1. commit 不填 pleasure_band / arousal_band 能成功；传入 float 坐标被拒绝或被明确报错，不被静默存下。
2. 任何给实例拥有者看的界面、导出（非 debug 字段）和对话注入里，都找不到 -1 到 1 的小数坐标。
3. 造两条 feeling 措辞像但 cause / meaning 完全不同的记录，综合相似度不得进入 0.92 提示档；再造两条措辞不同但场景和意义相同的记录，应能进入日志档以上。
4. 把 `prompt_threshold` 改成另一个值后重启，提示行为随配置变，证明阈值没有写死在代码里；代码和配置里搜不到现行规则意义上的 0.85。
5. 开一轮新对话，在AI未主动调用 get / recall 前，对话上下文里没有 feeling 全文、没有 voice；只能有仅AI可见的弱提示，且弱提示与 6.1 的固定模板逐字一致（相对时间除外）。
6. recall 命中并被认领后，voice 才出现；recall 未命中或未认领时，voice 不出现。
7. 同一条 Episode 在同一次 recall 返回里只出现一次，不重复三遍，不同时充当当前状态和旧候选。
8. 影子期里触发一次 recall，实例拥有者侧只收到 1 条待看（Top-1）；不点任何按钮，48 小时后该条自动变为通过，不再提醒。
9. 实例拥有者点一次“不像”，该条记为 veto，并能关联到对应影子日志和 Episode；未被 veto 的条目不要求再确认。
10. 软删一条 Episode 后，默认 recall 和默认列表都找不到它；显式 `include_deleted: true` 才能查到，且标注了删除时间；恢复后默认列表重新可见，删除记录仍在日志里。
11. 导出一次 JSON，能打开、结构完整，未删除与已删除 Episode 分开存放，校准历史完整。
12. **空字段降级：** 造两条 cause 和 meaning 都留空、feeling 措辞几乎一样的记录，综合相似度不得超过 0.74，不得触发提示、不得进入 recall 候选；再造两条 meaning 留空但 cause 和 feeling 都非空的记录，验证分母只按 cause + feeling 的权重归一化，日志里能看到可比字段集。
13. **空对空不算像：** 造一批 cause / meaning 都留空的记录互相比较，不得出现因“两个空字符串一致”而白拿 cause / meaning 权重分的情况。
14. **影子期不采认领：** 影子期触发 recall 后，检查主对话上下文里没有出现任何 shadow 候选；抽查影子日志，`claim_intent` 恒为 null 且标注 `not_collected_in_shadow`，没有任何一条是靠问AI填出来的。
15. **commit 带 voice：** 用 3.4 的输入表生成 schema 后，commit 带一份合法 voice 能成功写入并能被 recall 命中后带出；不带 voice 也能成功；翻 schema 定义能直接看到 voice 字段，不靠额外扩展。
16. **校准只挂 voice：** 对一条记录做一次校准，验证 `calibrations[]` 挂在 voice 下，`original` / `revised` 都是 `{ observation, avoid[] }` 对象，feeling / cause / meaning 在校准前后逐字不变；对没有 voice 的记录发起校准应被拒绝并给出说明。
17. **软删回退：** 连续 commit 三条，软删最新一条，`radius_get` 返回次新那条并带回退标记；把三条全删后，get 返回 `state: "empty"` 的空状态，不报错、不返回已删记录。
18. **算子落盘：** 配置里能看到实际的 embedding 模型和服务方；把 embedding 配置清空后，recall 返回明确错误而不是退回词频匹配给分；造一条刚写入的和一条 14 天前、28 天前的 Episode，活跃度应分别约为 1.0、0.5、0.25，`inactive_threshold` 为 0.15 而非 null。
19. **三个新 band：** commit 带 `openness_band` / `temperature_band` / `dominance_band` 能成功写入，`radius_get` / `radius_export` / commit 返回里与 pleasure_band / arousal_band 一起读回；不带也能成功，读回为 null；传 float 或不在枚举里的值被拒绝，不被静默存下；一条 v0.4.2 之前存的旧记录（没有这三个字段）读回时三个字段为 null，不报错、不补默认值。
20. **base_tone：** commit 的 voice 里带 `base_tone` 能成功写入，随 voice 一起读回；recall 认领后带出的 voice 里有 base_tone；不带 base_tone 的 voice 读回为 null；对一条记录做一次校准后，base_tone 原样保留，三个新 band 也不变，校准记录的 original / revised 里没有 base_tone。
21. **新 band 不参与召回：** recall 候选里不出现三个新 band 的字段；三个新 band 不参与相似度与 congruence 重排（只算 cause / meaning / feeling 与 pleasure / arousal 的 congruence），不进弱提示。
