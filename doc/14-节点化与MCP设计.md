# 14 · 节点化与 MCP 设计（草案 v0.1）

> **状态：草案，等你逐条拍板。** 本分支 `feature/nodes` 上**只加了这份文档**，运行代码一行没动，
> `main` 保持随时可部署。定稿后再按第 10 节的阶段动手。
>
> 讨论方式：第 11 节列了 8 个待决策问题，每条都给了我的推荐。你可以直接回「1 选后者，2 同意……」这种。

---

## 0. 目标与非目标

### 要做的

1. **节点化**：任务链 → 区域（Region）→ 节点（Node）。节点是唯一原子单位，类型可扩展。
2. **Aris 同时是编辑器和执行器**：节点列表可编辑、可跳转、可复用，运行时可观测。
3. **AI 能力外接**：通过 `mcp` 节点调用外部 MCP Server，核心保持离线、零密钥、零 AI 依赖。

### 明确不做的

| 不做 | 理由 |
| --- | --- |
| 自由连线画布 | IR（中间表示）已经能表达有向图；画布会引入布局、撤销重做、连线校验、缩放平移。列表 + 跳转下拉够用，以后想上画布只换前端。 |
| 内置 AI / 密钥 / 聊天页 | 当初删 AI 就是因为这些和调度器绑死了。改成 MCP 节点后「要不要 AI」变成「装不装那个 Server」。 |
| 自研视觉识别（点击 / 滑动 / 模板匹配 / OCR） | 需要截图引擎 + 坐标换算 + DPI + 后台截图权限，是另一个量级的工程。交给外部视觉 MCP Server。 |
| 区域嵌套（区域里再分区域） | 两层够用，三层会让「策略继承」「跳转作用域」复杂度翻倍。 |
| 新旧结构双向兼容 | 允许改底层了就不必留兼容层；一次性迁移脚本 + Git 兜底。 |

---

## 1. 现状盘点

### 1.1 现有模型（`app/models.py`）

```
TaskChain ── Schedule        定时（daily / weekly / interval / after_finish / once）
    └── Task                 ★ 操作列表 + 进程级策略混在一起
        ├── programs[]       Program：只能「启动一个可执行文件」
        └── KeywordRule[]    外部日志关键词规则
```

`Task` 上挂着的字段，按语义分成两类：

| 类别 | 字段 | 问题 |
| --- | --- | --- |
| **操作列表** | `programs` | 只能启动 exe，一种操作 |
| **进程级策略** | `log_mode`、`external_log_*`、`keyword_rules`、`no_log_timeout_sec`、`max_restarts`、`kill_mode`、`kill_specs`、`timeout_shot_windows` | 语义全是「针对被启动的进程」。区域里一旦出现非进程操作，这些字段就开始说谎 |
| **区域级策略** | `retry_count`、`max_runtime_*`、`advanced_time`、`email_enabled`、`enabled` | 语义正确，留着 |

### 1.2 现有执行路径（`app/runner.py`）

`_execute_task_once()` 是一个 `for prun in trun.programs:` 顺序循环，160 行里揉进了 8 件事：

1. 启动程序（`_launch_program`）
2. 常驻型（`resident`）启动即完成
3. 启动器型（`wait_for`）等指定进程消失即完成，**不再等启动器自己退出**
4. 进程消失去抖（`_restart_detect_sec`，防自我更新重启被误判完成）
5. 无日志超时 + 最大运行时限（`_wait_guard`）
6. 关键词命中提前结束 / 认定失败（`_early_event`）
7. 手动停止（`stop_event`）
8. 子孙 PID 追踪（`_track_descendants`，给 `kill_mode=children` 收尾用）

这 8 件事是这一年靠实测 bug 一点点修出来的（代码注释里全是「用户实测」）。**重写时必须逐条保住**，见 6.3 的行为等价清单。

### 1.3 现有模型的五个问题

1. **语义污染**：区域级配置里混着进程级配置（见 1.1）。
2. **扩展性差**：加一种操作要改核心循环，不是新增文件。
3. **没有变量**：节点之间无法传数据（退出码、截图路径、MCP 返回值都无处可放）。
4. **只能顺序**：不能「识别到就点，没识别到就回去等」，没有跳转。
5. **统计键不稳定**：`data/timing/<链名>.json` 拿**链名 + 任务名**当键，改名要写迁移逻辑（`store._migrate_renames` / `_migrate_task_renames`）。节点化后应改成 UUID。

---

## 2. 目标模型

### 2.1 层次

```
Chain（任务链）            调度 + 并发 + 链级开关
  └── Region（区域）        分组 + 区域级策略（重试 / 时限 / 失败处置 / 邮件）
        └── Node（节点）    ★ 唯一原子单位：type 决定行为，params 决定参数
```

「一个区域只做一个节点」是合法的（就是现在一个任务一个程序的样子）；「一个区域做多个节点」是常态。

### 2.2 Region 字段

| 字段 | 说明 |
| --- | --- |
| `id` | UUID，稳定身份（timing / 跳转引用都用它） |
| `name` | 显示名 |
| `enabled` | 是否参与执行 |
| `email_enabled` | 失败即时 / 结束简报 / 关键词触发邮件 |
| `retry_count` | 区域级重试次数（整个区域重跑） |
| `max_runtime_min` | 区域最大运行时限 |
| `advanced_time` | 高级时限（按周期统计自动算），**留在区域**：它统计的是「这一摊活跑多久」 |
| `on_fail` | 区域失败后：`abort`（中止整条链）/ `continue`（继续下一个区域） |
| `policy` | ★ 本区域内**进程节点的默认策略**（见 2.4 与问题 1） |
| `nodes[]` | 节点列表 |
| `note` | 备注 |

### 2.3 Node 字段（所有类型公共）

| 字段 | 说明 |
| --- | --- |
| `id` | UUID，稳定身份 |
| `name` | 区域内唯一的显示名 |
| `type` | `process` / `wait` / `command` / `branch` / `mcp` |
| `enabled` | 关掉的节点在执行时被跳过（跳到它的 `next`） |
| `params` | 按 type 解释的参数字典 |
| `next` | 成功后跳到哪个节点（空 = 顺序下一个） |
| `on_error` | 失败后跳到哪个节点（空 = 按区域 `on_fail` 处理） |
| `retry_count` | 节点级重试（只重跑这一个节点） |
| `timeout_sec` | 节点级超时（0 = 不限，由区域时限兜底） |
| `max_visits` | 本节点最多被访问次数（防环死循环，默认 100） |
| `note` | 备注 |

### 2.4 策略归属（★ 待拍板，见问题 1）

进程级策略（`log_mode`、`external_log_*`、`keyword_rules`、`no_log_timeout_sec`、`kill_mode`、`kill_specs`、`timeout_shot_windows`）有两种放法：

- **A. 全下沉**：全部搬进 `process` 节点的 `params`。语义最干净，但一个区域有 3 个进程节点时，日志/关键词规则要配 3 遍，啰嗦且容易不一致。
- **B. 区域默认 + 节点覆盖（我推荐）**：`Region.policy` 存一套默认值，`process` 节点用 `policy_override` 局部覆盖。语义上明说「policy 是给本区域进程节点用的默认」，不再是含糊的任务级配置；区域里没有进程节点时 policy 惰性无害。

我推荐 B：既消除了语义污染，又不引入重复配置，而且现有 UI 的心智（一个任务配一套日志/关键词）可以平滑搬过来。

### 2.5 跳转语义

- 默认**顺序执行**：`next` 为空 = 顺序下一个节点；区域最后一个节点执行完 = 区域完成。
- `next` / `on_error` 指向**同区域内的节点 ID**（不是下标，也不是名字）。
  - 用 ID：改名不断链。代价是 JSON 可读性下降，但 UI 显示名字，导入 MAA pipeline 时做一次「名字 → ID」转换即可。
- **允许环**（「没识别到就回去等」是刚需），靠 `max_visits` 防死循环；加载时检测环并给出提示，不报错。
- 引用不存在的 ID：加载时警告，执行时按「顺序下一个」兜底。

### 2.6 NodeResult 与 RunContext

```python
@dataclass
class NodeResult:
    status: str          # ok | fail | timeout | stopped | skipped
    next: str | None     # 显式覆盖下一步（None = 走 node.next / node.on_error）
    vars: dict           # 写回上下文的变量
    artifacts: list[Path]  # 产物（截图、日志片段等）
    message: str         # 人类可读的结论，进运行日志

@dataclass
class RunContext:
    run_id: str
    chain: TaskChain
    region: Region
    vars: dict           # 整条链共享（跨区域）
    cwd: Path            # 本次运行的工作目录（.temp/run-<id>/）
    log: RunLog          # 写运行日志
    bus: EventBus        # 发事件（截图 / 邮件 / 托盘 / UI）
    stop_event: Event    # 手动停止
    timing: TimingRecorder
```

---

## 3. 节点类型（第一版 5 种）

| type | 作用 | 主要 params | 完成判定 | 失败判定 |
| --- | --- | --- | --- | --- |
| `process` | 启动并守护一个可执行文件（= 现在的 `Program`） | `path` `args` `workdir` `interpreter` `resident` `wait_for` `interval_sec` `capture_output` + `policy_override` | 见 6.3 等价清单 | 退出码非 0 / 启动失败 / 超时 |
| `wait` | 纯等待 | `seconds` / `wait_gone`（进程名列表）/ `wait_appear` / `wait_file` | 条件满足 | 超过 `timeout_sec` |
| `command` | 跑一条命令拿退出码 | `cmd` `args` `workdir` `shell` | 退出码 0 | 退出码非 0 |
| `branch` | 条件跳转 | `cond`（条件表达式）+ `then` / `else`（节点 ID） | 恒为 ok | 条件求值失败 |
| `mcp` | 调用外部 MCP Server 的 tool | `server` `tool` `arguments` `result_var` | tool 返回且未报错 | 连接失败 / 超时 / tool 报错 |

`process` 与 `command` 的区别（★ 问题 6）：`command` **不追踪进程树、不接管控制台、不做消失去抖、不参与关键词规则**，就是「跑一下拿退出码」。脚本类的一次性动作用它更省事，也不会被进程守护逻辑误伤。

第一版不做视觉类节点（★ 问题 4）。真要做「点某个按钮」，用 `mcp` 节点调外部视觉 Server，或者等第二版加 `screenshot` / `click`。

---

## 4. 变量与模板

- `ctx.vars` 是**整条链共享**的字典（跨区域），节点执行时写入。
- 所有 `params` 在 executor 入口统一做模板替换 `{{vars.xxx}}`，替换失败（变量不存在）按空串并打警告。
- 内置变量：`{{run.id}}` `{{chain.name}}` `{{region.name}}` `{{node.name}}` `{{prev.status}}` `{{prev.exit_code}}` `{{now}}` `{{artifacts.last}}`
- 类型一律按字符串存；`branch` 里提供数值/布尔比较（`==` `!=` `>` `<` `contains` `exists`）。
- 变量不持久化：一次运行结束即丢弃（需要留存的走 `artifacts` 落盘）。

---

## 5. MCP

### 5.1 `mcp` 节点（Aris 当 Client）

- **Server 列表放设置里**（如 `mcp.servers`），节点只引用 `server` 名字。**密钥、token、命令行环境变量只存在于设置文件，绝不进任务链 JSON** —— 避免重演「密钥被提交进 Git」。
- 传输：stdio（子进程）或 HTTP，按设置里的配置决定。
- 调用失败（连不上 / 超时 / tool 报错）按节点失败处理，`on_error` 可跳到兜底节点。
- 返回值写入 `params.result_var` 指定的变量，后续节点可 `{{vars.result}}` 引用。

### 5.2 Aris 当 MCP Server（对外）

`Aris.exe --mcp` 以 stdio 模式起一个**独立进程**（不占托盘单实例），暴露：

| tool | 作用 |
| --- | --- |
| `list_chains` | 列出任务链（名称 / ID / 是否启用 / 下次运行时间） |
| `get_chain` | 返回某条链的完整结构（区域 + 节点） |
| `run_chain` | 触发运行（等价 `--run`） |
| `stop_chain` | 停止（等价 `--stop`） |
| `get_status` | 当前运行状态（等价 `--status`） |
| `tail_log` | 取某次运行的最近 N 行日志 |

用途：让 AI 客户端编排 Aris（「昨晚哪条链失败了」「把 X 链停掉」），也是以后做「AI 帮我看日志」的入口。实现成本很低（stdio + JSON-RPC），价值直接。

### 5.3 与已删除的内置 AI 的对应关系

| 原内置 AI 功能 | 新形态 |
| --- | --- |
| AI 日志摘要（`email.llm_summary`） | `mcp` 节点：把日志喂给外部摘要 Server，结果写进变量，邮件模板引用 |
| ChatPage 问答页 | **不恢复**。Aris 是后台调度器，聊天是另一个产品的事；要用问答就通过 5.2 让 AI 客户端来查 |
| `ai_enabled` / `ai_log_mode` / `ai_log_hour` | 无。是否用 AI 由「有没有配那个 Server」决定 |
| DeepSeek Key | 不再存在于 Aris。密钥归外部 Server 自己管 |

---

## 6. 执行内核

### 6.1 分层与职责

```
Engine          队列 / 并发 / 定时 / 全局停止 / 运行历史        （现在的 Engine 保留）
  └── RegionRunner    跳转 / 区域重试 / 区域时限 / 终止策略 / 策略默认值
        └── NodeExecutor（每 type 一个，注册表分发）   节点级超时 / 节点级重试
```

`process` 之外的所有节点类型都不需要碰核心循环：**加类型 = 新增一个 executor 文件 + 注册一行**。

### 6.2 核心循环（伪代码）

```python
pc = region.entry_node_id()
while pc:
    node = region.node(pc)
    if not node.enabled:
        pc = node.next or region.next_of(pc)
        continue
    result = self.exec_node(node, ctx)        # 内部处理节点级超时与重试
    ctx.vars.update(result.vars)
    ctx.artifacts.extend(result.artifacts)
    if result.status == "stopped":
        break
    if result.next:
        pc = result.next
    elif result.status == "ok":
        pc = node.next or region.next_of(pc)
    else:
        pc = node.on_error or None            # None → 区域失败，交给 RegionRunner 处置
```

### 6.3 行为等价清单（`process` 节点移植的验收线）

重写 `process` executor 时，下面每一条都必须保持现有行为，且各有一条自测脚本守着：

| # | 现有行为 | 守它的脚本 |
| --- | --- | --- |
| 1 | 进程消失需连续 N 秒（`general.wait_for_gone_sec`）才算结束，防自我更新重启被误判 | `bat_wait_test.py` |
| 2 | 启动器型（`wait_for`）：指定进程消失即完成，**不再等启动器自己退出** | `launcher_wait_test.py` |
| 3 | 常驻型（`resident`）：启动即视为完成，进程继续驻留 | `selftest.py` |
| 4 | 按程序控制台接管（`capture_output`）：关掉则 DEVNULL 启动 | `log_clear_and_capture_test.py` |
| 5 | 无日志超时：日志来源为「完全无」且无外部日志时，会立刻超时（要有警告） | `kill_and_timeout_test.py` |
| 6 | 关键词 `action_finish` 只提前结束**不杀进程**；`action_fail` 先杀进程再走重试；两者同勾 fail 优先 | `keyword_action_test.py` |
| 7 | `kill_mode=children`：运行期记录子孙 PID，启动器自己退了也能收干净 | `kill_targets_test.py` |
| 8 | 手动停止时终止当前进程并正确收尾 | `circular_progress_exit_test.py` |
| 9 | 高级时限开启后完全接管最大时限（不再看 `max_runtime_enabled`） | `advanced_limit_crash_test.py` |
| 10 | 外部日志按行正则解析、按文件名补日期、通配取最新文件 | `log_regex_test.py` / `log_tail_rotate_test.py` |
| 11 | 时长记录只记正常退出那次；自动时限导致的超时不记 | `timing_e2e_test.py` / `timing_history_test.py` |
| 12 | 定时（含「完成后间隔」）与暂停/恢复 | `after_finish_schedule_test.py` / `identity_schedule_test.py` |

**阶段 2 的验收标准：上表 12 条全绿，且 `tools/` 全套通过数不低于动手前的基线。**

---

## 7. 观测与统计

- **事件**：`chain_started/finished`、`region_started/finished`、`node_started/finished`（带耗时、status、产物）。现有 EventBus 扩展，不推翻。
- **运行日志**：行首带区域名 + 节点名，方便定位「哪一步慢 / 哪一步失败」。
- **timing 口径**：
  - 键从「链名 + 任务名」改为 `chain.id` + `region.id` → **改名不再需要迁移逻辑**（可以删掉 `store._migrate_renames` / `_migrate_task_renames` 的历史包袱）。
  - 新增**节点级耗时**（哪个节点慢一眼看出）。
  - 旧 timing 数据：迁移时按名字匹配一次，匹配不上的归档不删。
- **截图 / 邮件 / 托盘通知**：归属不变（关键词规则 → 截图 → 邮件联动），只是配置位置从 Task 移到 `policy`。

---

## 8. 界面

- **编辑器仍是列表**：区域卡片 → 节点行。节点行显示：类型图标 + 名称 + 一句话摘要（由 params 生成）+ 跳转目标。
- **节点参数表单按 type 分组件**（QML 按 type 动态加载），不做成 JSON 文本框。
- **跳转用下拉**：列出本区域所有节点（空 = 顺序下一个）。
- **运行看板**：区域进度条 + 当前节点高亮 + 节点耗时。
- 画布以后想加就加，IR 不用改。

---

## 9. 数据与迁移

- 链文件仍是 `data/tasks/<UUID>.json`，加 `"schema": 2` 标记。
- 迁移脚本 `tools/migrate_nodes.py`：
  - `Task.programs[]` → `Task.nodes[]`（每个 Program 变成一个 `process` 节点，`next` 留空即顺序）
  - 进程级策略 → `Region.policy`（问题 1 选 B 时）
  - `id` 全部保留（区域 id 沿用 Task.id，节点 id 沿用 Program.id）→ 运行历史、timing 尽量不断
  - 迁移后**不保留** `programs` 等旧字段（问题 8）
- **Git 兜底**：`data/tasks/` 在版本库里，迁移出错 `git checkout -- data/tasks/` 即可原样还原，不需要手动备份。
- 迁移是幂等的：已带 `schema: 2` 的文件跳过。

---

## 10. 实施阶段与验收

| 阶段 | 内容 | 验收 | 可回退 |
| --- | --- | --- | --- |
| 0 | 跑一遍 `tools/` 全套，记下通过数（基线） | 数字存档 | 无改动 |
| 1 | 新数据模型（Chain / Region / Node）+ 迁移脚本 + 读写 | 6 条链迁移后结构正确；`tools/` 不掉数 | 一个提交 |
| 2 | 执行内核重写：`process` executor **行为等价**移植 | 6.3 的 12 条全绿 + 全套不掉数 | 一个提交 |
| 3 | 加 `wait` / `command` / `branch` + `ctx.vars` + 跳转 | 新增自测脚本；旧链行为不变 | 一个提交 |
| 4 | `mcp` 节点 + Aris 作为 MCP Server | 用一个假 Server 跑通；`--mcp` 可被客户端列出 tools | 一个提交 |
| 5 | 编辑器 UI 重做（节点表单 / 跳转下拉 / 节点耗时） | 界面自测脚本 + 手动走查 | 一个提交 |
| 6 | 13 份文档同步 + `docs_check.py` 通过 | 文档自检通过 | 一个提交 |

每个阶段一个提交，`main` 全程可部署。阶段 2 是风险最高的一步，**必须先有阶段 0 的基线**。

---

## 11. 待你拍板的问题

| # | 问题 | 我的推荐 | 备选 |
| --- | --- | --- | --- |
| 1 | 进程级策略放哪？ | **B：区域默认 + 节点覆盖**（`Region.policy` + `policy_override`） | A：全下沉到 `process` 节点 |
| 2 | 跳转引用用 ID 还是名字？ | **ID**（改名不断链；导入 MAA 时做名字→ID 转换） | 名字（MAA 风格，可读性好但改名会断） |
| 3 | 允许环吗？ | **允许**，靠 `max_visits` 防死循环，加载时只提示 | 禁止，加载时报错 |
| 4 | 第一版就这 5 种节点够吗？ | **够**。视觉类交给 `mcp` | 现在就加 `screenshot` / `click` |
| 5 | MCP Server 列表放哪？ | **设置文件**（`mcp.servers`），密钥不进链 JSON | 独立的 `mcp.json` |
| 6 | `command` 和 `process` 分开吗？ | **分开**（command 不追踪进程树、不接日志、不做去抖） | 合并成一个类型加开关 |
| 7 | 区域允许嵌套吗？ | **不允许**，两层够 | 允许任意深度 |
| 8 | 迁移后保留旧字段兜底吗？ | **不保留**，干净迁移 | 保留 `programs` 只读兜底 |

另外三个想听你意见的：

- **A. 节点级重试要不要？** 区域级重试（整个区域重跑）已经有；节点级重试（只重跑失败那一步）更省时间，但会让「重试 N 次」的语义变复杂。
- **B. 区域级「失败后继续」要不要？** 现在一条链里某个任务失败，后续任务还会跑（我记得是这个行为）。节点化后要不要明确成 `on_fail = abort | continue`？
- **C. 产物（artifacts）怎么管？** 截图、日志片段、MCP 返回的大文本都算产物。放 `.temp/run-<id>/` 并在运行结束后清理，还是按需保留到 `data/`？

---

## 12. 风险

| 风险 | 影响 | 缓解 |
| --- | --- | --- |
| `runner.py`（1827 行）重写丢掉实测修出来的行为 | 挂机链莫名失败/不结束 | 6.3 的 12 条等价清单逐条守 + 阶段 0 基线 |
| 编辑器 UI 重做 | 短期内界面不好用 | UI 放最后（阶段 5）；阶段 1~4 期间新节点可先手改 JSON |
| 13 份文档同步量 | 文档与代码不一致 | 阶段 6 统一改 + `tools/docs_check.py` |
| 范围膨胀（越做越大） | 做不完 | 第 0 节的「不做」清单是硬约束；新想法一律记进本文件末尾的「待议」，不进第一版 |

---

## 待议（以后再说，第一版不做）

- 画布式编辑器
- 视觉类节点（点击 / 滑动 / 模板匹配 / OCR）
- 节点模板 / 子流程复用（把一组节点存成模板到处引用）
- 节点级并行（一个区域里两个节点同时跑）
- 跨链引用（一条链的某个区域调用另一条链）
- MCP Server 的热重载与连接复用
