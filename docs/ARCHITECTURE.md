# 架构说明（ARCHITECTURE）

> 本文解释 `reflexion-loop` 的分层、一次 `run()` 的完整数据流，以及几个关键设计决策背后的取舍。
> README 里已经给出整体定位，这里聚焦“为什么这样拆”。

## 1. 分层总览

```mermaid
flowchart TB
    subgraph ENTRY["入口层 · cli / examples / scripts"]
        CLI["cli.py<br/>python -m reflexion_loop.cli"]
        EXA["examples/*.py<br/>三个可运行 Demo"]
        SCR["scripts/*.py<br/>导出 Trace / 守卫基准 / 渲染示意图"]
    end

    subgraph ORCH["编排层 · engine.py / factory.py"]
        FAC["factory.build_engine<br/>按 Settings 装配组件"]
        ENG["ReflexionEngine<br/>循环控制 · 终止判定 · 回退保护"]
    end

    subgraph COMP["组件层 · 可替换接口"]
        ACT["actor.py<br/>BaseActor → SimulatedActor / LLMActor"]
        EVAL["evaluators.py<br/>BaseEvaluator → 规则 / LLM / Resilient"]
        REFL["reflector.py<br/>BaseReflector → RuleReflector / LLMReflector"]
        MEM["memory.py<br/>ShortTermMemory / LongTermMemory"]
        TRACE["trace.py<br/>TraceRecorder + render_report"]
    end

    subgraph INFRA["基础层 · 领域模型 / 配置 / 外部适配"]
        MODELS["models.py<br/>TaskSpec / EvaluationResult / Reflection /<br/>IterationRecord / LoopResult / TerminationReason"]
        CFG["config.py<br/>Settings（REFLEXION_* 环境变量）"]
        ERR["errors.py<br/>类型化异常"]
        PROV["providers.py<br/>LLMProvider → MockLLMProvider / OpenAICompatProvider"]
        ACTIONS["actions.py<br/>问题码 → 行动码映射"]
    end

    CLI --> FAC
    EXA --> FAC
    FAC --> ENG
    ENG --> ACT
    ENG --> EVAL
    ENG --> REFL
    ENG --> MEM
    ENG --> TRACE
    ACT --> PROV
    EVAL --> PROV
    REFL --> PROV
    REFL --> ACTIONS
    ACT --> ACTIONS
    SCR --> FAC
```

- **入口层**只做参数解析与输出排版，不含业务逻辑；
- **编排层**持有循环与守卫，是唯一知道“何时停、从哪个候选继续”的地方；
- **组件层**全部面向接口编程，Actor / Evaluator / Reflector 可各自替换（离线模拟 ↔ 真实 LLM ↔ 自研规则），Memory 与 Trace 可插拔；
- **基础层**只放领域模型、配置校验、异常、Provider 适配与行动码常量，不反向依赖上层。

## 2. 一次 `run(task)` 的数据流

```mermaid
sequenceDiagram
    autonumber
    participant E as ReflexionEngine
    participant A as Actor
    participant V as Evaluator
    participant R as Reflector
    participant M as Memory
    participant T as TraceRecorder

    E->>T: run_started（阈值 / 预算 / patience）
    E->>A: generate(task)
    A-->>E: 候选 v0（tokens）
    E->>V: evaluate(task, v0)
    V-->>E: score + rubric + issues
    E->>M: ShortTerm.append(v0) / 登记指纹
    E->>T: iteration 0

    loop 第 i = 1..N 轮，直到终止
        E->>E: 预算预检：已用 + 预计单轮成本 > 预算？→ BUDGET_EXHAUSTED
        E->>E: 超时预检：elapsed ≥ run_timeout_s？→ TIMEOUT
        E->>R: reflect(task, 历史最优的评估, history, memory)
        R->>M: recall(task_type, 问题码)
        M-->>R: 已验证有效的经验（可空）
        R-->>E: Reflection（diagnosis + instruction + actions）
        E->>T: reflection
        E->>A: revise(task, previous=历史最优候选, reflection, history)
        alt ActorError
            A-->>E: 抛错
            E->>T: actor_error
            Note over E: 降级终止 ACTOR_ERROR，返回历史最优
        else 正常返回 vi
            A-->>E: 候选 vi（tokens）
            E->>V: evaluate(task, vi)
            V-->>E: score + issues
            E->>M: ShortTerm.append(vi)（更新最优 / 无改进计数 / 指纹）
            E->>M: LongTerm.remember(task_type, 行动, 增益)
            E->>T: iteration i
            E->>E: 终止判定（见下表）
        end
    end

    E->>T: terminated
    E-->>E: LoopResult（answer = 历史最优）
```

## 3. 终止判定：优先级与含义

`ReflexionEngine._check_termination` 按固定顺序判定，先命中先返回，保证「同样输入 → 同样终止原因」：

| 优先级 | 终止原因 `TerminationReason` | 类型 | 触发条件 | 返回的答案 |
| --- | --- | --- | --- | --- |
| 1 | `quality_met` | 业务 | `score ≥ quality_threshold` | 当前（即历史最优）候选 |
| 2 | `budget_exhausted` | 业务 | 累计 `tokens_used ≥ token_budget`，或预检发现下一轮会超预算 | 历史最优 |
| 3 | `loop_detected` | 守卫 | 新候选归一化后与历史某轮完全相同 | 历史最优 |
| 4 | `no_improvement` | 业务 | 连续 `patience` 轮未刷新历史最优（增益 ≤ `min_improvement`） | 历史最优 |
| 5 | `timeout` | 守卫 | 墙钟耗时 `≥ run_timeout_s`（每轮前预检 + 每轮后判定） | 历史最优 |
| 6 | `max_iterations` | 业务 | 已完成 `max_iterations` 次评估（含初始候选，任务可覆盖） | 历史最优 |
| — | `actor_error` | 守卫 | 改写阶段抛 `ActorError`（降级退出，`degraded=True`） | 历史最优 |

初始生成失败（空候选 / 超长 / ActorError）直接抛出，因为没有可返回的答案；改写阶段失败则一定带着已有最优答案优雅退出。

## 4. 关键设计决策

### 4.1 反思与改写永远基于「历史最优」，而不是「上一轮」

朴素做法是让上一轮的输出继续改。问题在于：当评估器噪声大、或者某轮改写走偏时，错误会沿链条累积，
分数可能越改越低。本项目的做法：

- `ShortTermMemory` 维护 `best`（在 `min_improvement` 粒度上比较），引擎每轮都取 `best_step` 做反思输入与改写基线；
- 劣于历史最优的记录会被标记 `reverted_to_best=True`，`LoopResult.answer` 恒为历史最优候选，`reverted_count` 可观测；
- 代价：单轮探索性改写不会被保留（更保守），因此对“需要先变差再变好”的创意型任务不占优。这是有意为之的取舍：
  实际应用场景（文案合规、SQL 修复）更需要单调收敛与可解释性。
- 测试 `test_engine_always_revises_from_historical_best` 用脚本化 Actor 断言第 1、2 次 `revise` 收到的
  `previous` 都是 v0（因为 v1 更差被回退），第 3 次才是 v2。

### 4.2 评估与反思职责分离

- **Evaluator** 只回答「现在多好、哪里不好」：输出 0~1 分数、分项 rubric、带 `code` / `weight` / `suggestion` 的 `Issue` 列表，不决定下一步；
- **Reflector** 只回答「下一步改什么」：把问题码按权重映射成行动码（`actions`，优先级有序、去重），生成自然语言 `instruction`；
- `actions` 是机器可执行的契约：`SimulatedActor` 只落实 `actions[0]`（模拟不完美 LLM 每轮只修一个点），
  `LLMActor` 则把完整 `instruction` 拼进 prompt；
- 好处：换成 LLM 评估器 / LLM 反思器时，`Issue.weight` 与 `actions` 的排序策略仍可复用；反思不再“凭感觉”。

### 4.3 评估器不可靠时的多重兜底

1. `LLMEvaluator` 解析失败 / 评分越界 / Provider 异常 → 回落规则评估器并把结果标记 `degraded=True`、`evaluator="fallback:rule:*"`；
2. `ResilientEvaluator` 包在 `LLMEvaluator` 外层：任何 `ReflexionError` 同样回落规则评估器；
3. 引擎把 `degraded` 汇总到 `LoopResult.degraded` 与每条 `IterationRecord.degraded`，Trace 中也可查；
4. 若失败的行动在历史中被证明没带来提升（`improvement ≤ 0`），`RuleReflector` 会把它降级到候选列表末尾，
   优先尝试未试过的行动，只有在没有别的选择时才把它留作兜底（见 `test_rule_reflector_keeps_failed_action_as_last_resort`）；
5. `LLMReflector` 调用失败 / 输出非法时回落 `RuleReflector`，`source="rule_fallback"` 留痕。

### 4.4 预算与超时的工程化处理

- **预算预检优于事后记账**：每轮发起调用前用「历史单轮最大 token 消耗」估计下一轮成本，若 `已用 + 预计 > 预算` 直接终止，
  避免“先烧超了再说”。`test_budget_precheck_stops_before_exceeding` 断言 `token_budget=250`、单轮 100 tokens 时只跑 2 次评估（200 tokens）就停；
- token 计数同时覆盖 Actor 与评估器（`IterationRecord.tokens_used = output.tokens_used + evaluation.tokens_used`），
  离线模拟 Actor 用确定性公式估算，真实 Provider 优先使用响应里的 `usage`；
- 超时用可注入的 `clock`（默认 `time.perf_counter`）+ 每轮前后双检；测试用 `FakeClock` 推进 10 秒触发 `timeout`，不依赖真实等待；
- 循环检测用归一化指纹（压缩空白 + 小写），`StubbornActor`（无视指令、每轮原样返回）在第一轮改写后即被判定 `loop_detected`。

### 4.5 短长期记忆分层

| 层 | 类 | 生命周期 | 存什么 | 被谁使用 |
| --- | --- | --- | --- | --- |
| 短期 | `ShortTermMemory` | 单次 `run()` | 迭代记录、历史最优指针、连续无改进计数、候选指纹表 | 引擎（最优 / 回退 / patience / 循环检测） |
| 长期 | `LongTermMemory` | 跨任务、可 JSON 持久化 | 按 `(task_type, action)` 聚合的 `Lesson`：问题码集合、`trials / successes / avg_gain`、通用 `guidance` | `RuleReflector`（召回并提前有效行动） |

长期记忆的召回门槛：同 `task_type`、`successes > 0`、`success_rate ≥ 0.5`、与当前问题码有交集；按
`(success_rate, avg_gain, trials)` 降序取前 `max_lessons=2`。`guidance` 存的是行动码的通用描述
（如“补齐缺失的核心卖点关键词”），**不存**具体任务里的文案片段，避免把「随手记」的经验原样搬到「轻记账」上造成负迁移。

### 4.6 Trace：为复盘服务的事件流

`TraceRecorder` 记录 5 类事件：`run_started`、`iteration`（候选、分数、rubric、是否最优/回退）、`reflection`（actions、引用的经验、
完整 instruction）、`actor_error`、`terminated`。`render_report()` 输出终端对齐报告（带进度条），`render_markdown()` 输出复盘表，
`export_json()` 产出可被日志/前端消费的事件流。`scripts/render_screenshots.py` 即基于 `render_report()` 的真实输出生成 SVG 示意图。

### 4.7 为什么不用 LangGraph / 不引入 LLM SDK

- 目标是一个**可直接读、可离线测**的循环模式参考实现：核心依赖只有 `pydantic` + `pydantic-settings`；
- 真实 LLM 调用用标准库 `urllib` 实现 OpenAI 兼容 `/chat/completions`（`OpenAICompatProvider`），可接任意兼容网关；
- 如果要把本引擎嵌进更大的图式编排（多 agent、工具调用），`BaseActor / BaseEvaluator / BaseReflector` 三个接口可直接作为
  节点函数被 LangGraph 等框架调度——两者是互补关系，不是替代关系。

## 5. 扩展点速查

| 想做的事 | 实现方式 | 参考位置 |
| --- | --- | --- |
| 接入自有模型 | 实现 `LLMProvider.complete()`，或直接实现 `BaseActor` | `providers.py` / `actor.py` |
| 新业务场景 | 定义 `TaskSpec` + 新 `BaseEvaluator`（可仿照 `ScenarioRuleEvaluator` 注册） | `evaluators.py` / `scenarios.py` |
| SQL 评估升级为 AST 校验 | 替换 `SqlRepairEvaluator`，接口不变 | `evaluators.py` |
| 自定义反思策略 | 实现 `BaseReflector.reflect()`，返回带 `actions` 的 `Reflection` | `reflector.py` |
| 长期记忆换存储 | 继承或替换 `LongTermMemory`（`remember / recall / save / load`） | `memory.py` |
| 切换真实 LLM | `.env` 设置 `REFLEXION_LLM_PROVIDER=openai_compat` + Key，其余不变 | `config.py` / `factory.py` |
