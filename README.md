# reflexion-loop

> 一个面向 AI 应用的「生成 → 评估 → 反思 → 改进」自我修正循环引擎：可插拔 LLM、多重终止守卫防死循环烧钱、历史最优回退、短长期记忆与逐轮 Trace，离线即可跑通 149 个测试。

![License](https://img.shields.io/badge/license-MIT-2ea44f.svg)
![Python](https://img.shields.io/badge/python-3.10%2B-3776ab.svg)
![Tests](https://img.shields.io/badge/tests-149%20passed-2ea44f.svg)
![Pydantic](https://img.shields.io/badge/pydantic-v2-e92063.svg)
![Lint](https://img.shields.io/badge/lint-ruff-16a34a.svg)
![Deps](https://img.shields.io/badge/runtime%20deps-2%20pydantic%20only-6e7781.svg)

**一行简介**：把 Reflexion / Self-Refine 的「先写、再评、反思、重写」闭环做成一个通用、可控、可观测的循环引擎——不是只写一段 prompt 让模型“自己改”，而是把**何时继续、何时停、改坏了怎么退、经验怎么复用**这些工程问题用代码管起来。

**关键能力**

- 🔁 **五段式闭环**：`Actor`（生成/改写）→ `Evaluator`（打分）→ `Reflector`（反思）→ `Memory`（记忆）→ `LoopEngine`（控制），组件之间只通过接口和结构化数据交互；
- 🛡️ **防死循环 / 防烧钱**：质量达标、最大轮次、连续无改进、预算耗尽四类业务终止，外加循环指纹、墙钟超时、生成失败降级三类守卫，每轮都有确定性判定顺序；
- ↩️ **回退保护**：反思与改写永远基于历史最优候选，劣于最优的尝试被标记回退，最终答案恒为历史最优；
- 🧠 **短长期记忆分层**：短期记当前任务的迭代历史/最优/指纹；长期按 `(task_type, action)` 沉淀成功率与平均增益，跨任务复用被验证有效的改法；
- 🧪 **离线可测可演示**：`SimulatedActor` + 规则评估器 + `MockLLMProvider` 让 149 个测试零网络跑通，CLI 一行命令看到分数逐轮提升。

> ⚠️ 数据说明：本文与截图中的所有分数、token 数、增益均来自离线 `SimulatedActor` + 规则评估器的**示例/demo 数据**，用于演示循环机制，不代表真实线上模型或业务指标。

---

## 📸 截图预览

**图 1 · 文案迭代优化：分数逐轮提升的终端报告**

![文案场景终端报告](assets/screenshots/copywriting-loop-trace.svg)

*示意图（Schematic，非真实终端截图）：由 `scripts/render_screenshots.py` 运行离线 Demo 后，按 `render_report()` 的真实输出排版生成。*

**图 2 · 两个内置场景的收敛轨迹**

![分数随轮次变化](assets/screenshots/score-progression.svg)

*示意图（Schematic）：同一脚本以真实运行数据绘制的折线图（示例/demo 数据）；文案 0.150 → 0.983，SQL 修复 0.100 → 1.000，均为 5 次评估内以 `quality_met` 收敛。*

**图 3 · SQL 错误自修复：一条坏 SQL 被逐轮改对**

![SQL 场景终端报告](assets/screenshots/sql-repair-loop-trace.svg)

*示意图（Schematic）：SQL 修复场景每一步只落实一个最高优先级行动：补聚合 → 改可走索引的日期范围 → 按聚合列倒序 → 补 LIMIT 5。*

---

## 🚀 快速开始

```bash
# 1) 安装（仅 2 个运行时依赖：pydantic / pydantic-settings）
pip install -e ".[dev]"            # 或只装依赖：pip install -r requirements.txt

# 2) 一行命令看完整循环：文案场景 + SQL 修复场景（离线，无需密钥）
python -m reflexion_loop.cli --scenario all

# 3) 跑测试（149 个用例，约 1 秒，零网络）
python -m pytest -q

# 4) 看长期记忆如何跨任务复用
python examples/demo_memory_reuse.py

# 5) 可选：切换真实 LLM（DeepSeek，OpenAI 兼容网关）跑完整 loop
export REFLEXION_LLM_PROVIDER=openai_compat REFLEXION_LLM_BASE_URL=https://api.deepseek.com \
  REFLEXION_LLM_MODEL=deepseek-chat REFLEXION_LLM_API_KEY=sk-你的密钥
PYTHONPATH=src python -m reflexion_loop.cli --scenario copywriting
```

> 未执行 `pip install -e .` 时，用 `PYTHONPATH=src python -m reflexion_loop.cli --scenario all`；
> `examples/` 与 `scripts/` 下的脚本会自动把 `src/` 加入 `sys.path`，直接 `python examples/xxx.py` 即可。
> 更多参数、配置项与切换到真实 LLM 的步骤见 [docs/QUICKSTART.md](docs/QUICKSTART.md)。

`--scenario copywriting` 的实际输出（节选）：

```text
Reflexion Loop Trace ─ task=copywriting-001  type=copywriting
termination : quality_met
detail      : 得分 0.9833 达到质量阈值 0.9000
  it  score      delta   tokens  action                progress
   0  0.1500   +0.1500      167  initial               ███░░░░░░░░░░░░░░░░░
   1  0.3550   +0.2050      428  add_cta               ███████░░░░░░░░░░░░░
   2  0.6800   +0.3250      450  add_keywords          ██████████████░░░░░░
   3  0.8856   +0.2056      456  remove_forbidden      ██████████████████░░
   4  0.9833   +0.0977      357  add_engagement        ████████████████████
best        : iter 4  score=0.9833  (initial 0.1500, +0.8333)
tokens      : 1858 used  (memory_hits=0, degraded=False)
elapsed     : 1.26 ms  (evaluations=5)
answer      :
✨ 我们公司推出了全行业记账软件，功能强大，能帮你轻松管理日常开销、规划每月预算、养成储蓄习惯，欢迎大家多多了解并推荐给身边的朋友们。立即下载体验，轻松管理每一笔开销！「随手记」支持自动记账，3秒完成一笔记录。
```

---

## 🏗️ 架构

```mermaid
flowchart LR
    subgraph ENTRY["入口层"]
        CLI["CLI / examples<br/>TaskSpec"]
    end
    subgraph ORCH["编排层 · engine"]
        ENG["ReflexionEngine<br/>循环控制 · 终止守卫 · 回退保护"]
    end
    subgraph COMP["组件层 · 可插拔接口"]
        ACT["Actor<br/>首稿 / 改写"]
        EV["Evaluator<br/>规则 / LLM 打分"]
        REF["Reflector<br/>诊断 → 改进指令"]
        MEM["Memory<br/>短期历史 / 长期经验"]
        TRC["Trace<br/>逐轮事件 / 报告"]
    end
    subgraph INFRA["基础层"]
        PRV["LLMProvider<br/>simulated / openai_compat"]
    end
    CLI -->|TaskSpec| ENG
    ENG -->|"① 生成候选"| ACT
    ENG -->|"② 评估打分"| EV
    ENG -->|"③ 反思（针对历史最优）"| REF
    REF <-->|"召回 / 沉淀经验"| MEM
    ENG -.->|"逐轮记录"| TRC
    ACT --> PRV
    EV --> PRV
    REF --> PRV
    ENG -->|"④ LoopResult（历史最优答案）"| OUT["answer + score_trace + termination_reason"]

    classDef request fill:#dbeafe,stroke:#2563eb,color:#1e3a8a;
    classDef model fill:#ede9fe,stroke:#7c3aed,color:#3b0764;
    classDef data fill:#dcfce7,stroke:#16a34a,color:#14532d;
    classDef output fill:#ffedd5,stroke:#ea580c,color:#7c2d12;
    class CLI request;
    class ENG,ACT,EV,REF,PRV model;
    class MEM,TRC data;
    class OUT output;
```

一次 `run(task)` 的顺序：`Actor.generate` 产出初稿 → `Evaluator` 打分 → 未达标则 `Reflector` 基于**历史最优**的评估结果生成带优先级的行动码与改进指令 → `Actor.revise` 改写 → 评估 → 更新短期记忆与长期经验 → 按固定优先级判定是否终止；任何时刻退出都把历史最优候选作为 `answer` 返回。
分层图、时序图、终止判定表与设计取舍详见 **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**。

---

## ✨ 核心特性

| 特性 | 做了什么 | 解决什么问题 |
| --- | --- | --- |
| **五段式循环闭环** | 引擎只负责调度与守卫；生成、评估、反思、记忆、轨迹各是一个接口 | 单次生成的输出质量方差大；把“再改一版”变成可控制、可回滚的流程，而不是一次赌博 |
| **三层可插拔组件** | `BaseActor` / `BaseEvaluator` / `BaseReflector` + `LLMProvider`；离线用 `SimulatedActor` + 规则评估器，真实场景换 `LLMActor` + `LLMEvaluator` + `LLMReflector` | 换模型、换评估口径、换反思策略都不改引擎；测试用替身即可完全离线 |
| **规则评估器 + LLM 评估器双模式** | 文案六维加权（关键词/CTA/篇幅/合规/互动/可读），SQL 五项结构检查（含危险语句判 0）；LLM 评估 JSON 解析失败自动回落规则评估并标 `degraded` | 评估是循环的方向盘：可解释的 rubric 让“为什么这一轮涨分”说得清，LLM 不稳定时循环不至于瞎转 |
| **四类业务终止 + 三类守卫** | `quality_met` / `max_iterations` / `no_improvement`(patience) / `budget_exhausted` + `loop_detected` / `timeout` / `actor_error`，判定顺序固定 | 防止死循环、无限烧钱、卡死与异常中断；`scripts/benchmark_guards.py` 用 9 组配置逐一验证 |
| **预算预检 + 可注入时钟** | 每轮调用前按历史单轮最大 token 预估，超预算直接停；超时用可注入 `clock` 做前后双检 | 事后记账只能“知道超了”，预检才能“不超”；可注入时钟让超时测试不需要真的 sleep |
| **历史最优回退** | `ShortTermMemory` 维护最优与连续无改进计数；劣于最优的轮次标 `reverted_to_best`，后续反思与改写始终从最优出发；`LoopResult.answer` 恒为最优 | 评估器有噪声或某轮改写走偏时，避免“越改越差”还不得不接受最后一版 |
| **短长期记忆分层** | 短期：迭代记录 / 最优指针 / streak / 候选指纹；长期：`(task_type, action)` 维度统计 `trials / successes / avg_gain`，只召回“成功过且成功率 ≥ 0.5”的经验 | 同类任务第二次不用从零试错；`demo_memory_reuse.py` 中第二个任务首轮就把历史上增益最高的行动排到最前（`memory_hits=7`） |
| **逐轮 Trace 与可读报告** | `TraceRecorder` 记录 `run_started / iteration / reflection / terminated / actor_error` 事件，支持 JSON 导出、终端对齐报告与 Markdown 复盘表 | 线上复盘时能直接回答“哪一轮没改好、当时的指令是什么、有没有降级” |
| **全链路边界校验与类型化错误** | `Settings` 启动即校验（fail fast）；`TaskSpec` 禁止未知字段；候选为空/超长抛 `ActorError`；缺规则抛 `TaskValidationError`；错误统一带 `code` 与 `details` | 配置错、数据错在入口就暴露，而不是在循环第 3 轮以奇怪的方式炸掉 |

---

## 🎯 难点与解法

### 难点 1：为什么单次生成不够，loop 到底带来什么？

- **问题**：LLM 一次生成的输出，常见缺陷是“覆盖不全、顾此失彼”——比如推广文案里忘了 CTA、漏了核心卖点、带了广告法极限词；SQL 里聚合写了、日期过滤却用了 `YEAR()`。让模型“一次写完美”的 prompt 越堆越长，收益递减。
- **朴素做法为何不行**：单次生成没有“检查—修正”的环节，缺陷只能靠人肉发现；而“让模型自己再改一遍”如果只是把原文丢回去，模型往往会重写而不是修缺口，甚至越改越差。
- **我的方案**：把迭代显式建模为 `生成 → 评估 → 反思 → 改进`，每轮有结构化产出：`EvaluationResult(score, rubric, issues)` → `Reflection(diagnosis, instruction, actions)` → 新候选。评估器把“哪里不好、值多少分”量化，反思器把问题码映射成**按权重排序的行动码**，Actor 按指令改。离线 `SimulatedActor` 刻意模拟“每轮只落实最高优先级的一条行动”的不完美 LLM，因此必须多轮才能收敛。
- **效果证据**（示例/demo 数据）：文案场景 `0.150 → 0.355 → 0.680 → 0.886 → 0.983`（`add_cta → add_keywords → remove_forbidden → add_engagement`）；SQL 场景 `0.100 → 0.550 → 0.700 → 0.850 → 1.000`（`add_aggregation → fix_date_range → fix_order_desc → add_limit`）。

### 难点 2：如何防止 loop 死循环、无限烧钱？

- **朴素做法为何不行**：只写一个 `for _ in range(N)` 不够——N 设大了遇到“原地打转”的模型会白烧钱；N 设小了复杂任务又改不完；只看分数不设 patience，会在两个坏候选之间来回震荡；不做预算限制，单次请求变长就可能超支。
- **我的方案（多重终止 + 固定优先级 + 预算预检）**：

  | 优先级 | 终止原因 | 类型 | 触发条件 |
  | --- | --- | --- | --- |
  | 1 | `quality_met` | 业务 | 分数 ≥ `quality_threshold` |
  | 2 | `budget_exhausted` | 业务 | 累计 token ≥ 预算；或预检发现「已用 + 预计单轮成本」超预算 |
  | 3 | `loop_detected` | 守卫 | 候选归一化指纹与历史某轮完全相同 |
  | 4 | `no_improvement` | 业务 | 连续 `patience` 轮未刷新历史最优 |
  | 5 | `timeout` | 守卫 | 墙钟耗时 ≥ `run_timeout_s` |
  | 6 | `max_iterations` | 业务 | 已完成 `max_iterations` 次评估 |
  | — | `actor_error` | 守卫 | 改写抛 `ActorError`，降级返回历史最优 |

- **为什么是「预检」**：事后判断 `tokens_used ≥ budget` 时钱已经花出去了；每轮发起调用前用历史单轮最大消耗估一下，装不下就不发请求。测试 `test_budget_precheck_stops_before_exceeding`：预算 250、单轮 100 tokens，只跑 2 次评估（200 tokens）即停，而不是跑到 300。
- **实测守卫行为**（`python scripts/benchmark_guards.py`，9 组配置全部符合预期，示例/demo 数据）：

  | 场景 | 配置 | 终止原因 | 评估次数 | 最优分 |
  | --- | --- | --- | ---: | ---: |
  | 文案 | 推荐（阈值 0.90） | `quality_met` | 5 | 0.9833 |
  | 文案 | 阈值 0.99 + `max_iterations=3` | `max_iterations` | 3 | 0.6800 |
  | 文案 | 阈值 0.99 + `max_iterations=8` | `quality_met` | 6 | 1.0000 |
  | 文案 | `token_budget=300` | `budget_exhausted` | 1 | 0.1500 |
  | 文案 | 固执 Actor（无视指令） | `loop_detected` | 2 | 0.1500 |
  | SQL | 推荐（阈值 0.95） | `quality_met` | 5 | 1.0000 |
  | SQL | 阈值 0.99 + `max_iterations=2` | `max_iterations` | 2 | 0.5500 |
  | SQL | `token_budget=600` | `budget_exhausted` | 2 | 0.5500 |
  | SQL | 固执 Actor（无视指令） | `loop_detected` | 2 | 0.1000 |

### 难点 3：评估器不可靠时，反思会不会“越改越差”？

- **问题**：循环系统把“评估器”当方向盘。如果评估器是另一个 LLM，它可能给出离谱分数、摇摆的结论，甚至调用失败；如果反思器照单全收，错误会被放大：越改越差，最后还把最差的一版当成结果交出去。
- **朴素做法为何不行**：① 让评估器自说自话、反思器全盘接受 → 误判直接变成错误修改；② 永远在上一轮输出上继续改 → 误差沿链条累积；③ 评估/反思抛异常就让任务失败 → 可用性差。
- **我的方案（四道防线）**：
  1. **职责分离**：Evaluator 只打分列问题（`Issue.code / weight / suggestion`），Reflector 只产出行动与指令；评估器的 `weight` 决定行动优先级，反思器不重新“主观打分”。
  2. **永远从历史最优改写 + 回退**：某轮分数低于历史最优则标记 `reverted_to_best=True`，下一轮反思与改写都回到最优候选；最终 `answer` 恒为历史最优。测试 `test_engine_always_revises_from_historical_best` 断言 3 次 `revise` 的 `previous` 依次为 `v0, v0, v2`（v1 更差被回退）。
  3. **失败行动降级**：历史中被证明没带来提升（`improvement ≤ 0`）的行动会被 `RuleReflector` 挪到候选列表末尾，优先试新方向，只有在没有别的选择时才把它留作兜底。这样“评估器说 A 有效、实际改 A 没涨分”的情况会自动切到 B。
  4. **评估/反思降级兜底**：`LLMEvaluator` 解析失败、评分越界、Provider 报错 → 回落规则评估器并标 `degraded=True`、`evaluator="fallback:rule:*"`；外层 `ResilientEvaluator` 再兜一次；`LLMReflector` 失败则回落 `RuleReflector`（`source="rule_fallback"`）；改写失败（`ActorError`）则带着当前最优答案以 `actor_error` 优雅退出。`result.degraded` 与每条 `record.degraded` 均可观测。

### 难点 4：短长期记忆怎么设计才“有用又不帮倒忙”？

- **短期记忆**（`ShortTermMemory`，单次 `run()` 生命周期）：迭代记录、**历史最优指针**、连续无改进计数（用于 patience）、**候选归一化指纹表**（用于循环检测）。它回答“本次任务现在到哪一步了”。
- **长期记忆**（`LongTermMemory`，跨任务、可 JSON 持久化）：以 `(task_type, action)` 为键聚合 `Lesson`——`issue_codes`、`trials`、`successes`、`avg_gain`、通用 `guidance`。它回答“这类任务上，哪种改法历史上真的有效”。
- **防负迁移的两个关键取舍**：
  - **只记通用经验、不记具体文本**：`guidance` 存的是行动码的中文描述（如“补齐缺失的核心卖点关键词”），不存“把「随手记」写进文案”这类任务特定片段，避免把 A 产品的经验原样搬到 B 产品；
  - **只召回被验证有效的经验**：必须 `successes > 0` 且 `success_rate ≥ 0.5` 且与当前问题码有交集，按 `(成功率, 平均增益, 试验次数)` 排序取前 2 条；失败记录只增 `trials` 降成功率，不会被当成规律复用。
- **跨任务复用效果**（`python examples/demo_memory_reuse.py`，示例/demo 数据）：跑完 `copywriting-001` 后，`copywriting-002`（另一款产品）首轮反思的行动顺序由 `add_cta → add_keywords → remove_forbidden → add_engagement` 变为 `add_keywords → remove_forbidden → add_cta → add_engagement`（按历史增益重排），全程 `memory_hits=7`。

---

## 🧪 测试

```bash
# 仓库根目录执行（完全离线，不发起任何网络请求）
python -m pytest -q
# 149 passed in 0.85s

python -m ruff check src tests examples scripts
# All checks passed!
```

> 若本机全局安装的 pytest 插件（如 langsmith 的 pytest 插件）导致自动加载报错，可用 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q` 规避（见 [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) 第 1 条）。

**覆盖分布（149 个用例）**

| 测试文件 | 用例数 | 覆盖内容 |
| --- | ---: | --- |
| `tests/test_engine.py` | 19 | 两个内置场景逐轮收敛、四类业务终止、循环检测 / 超时 / 生成失败降级、历史最优回退、评估器降级传播、长期记忆复用、Trace 事件完整性 |
| `tests/test_evaluators.py` | 27 | 文案六维评分与问题码、SQL 五项检查与危险语句判 0、规则缺失 / 空候选边界、LLM 评估 JSON 解析与 5 种不可解析输出降级、`ResilientEvaluator` |
| `tests/test_config.py` | 18 | 默认值、环境变量覆盖与优先级、9 组非法配置 fail fast、`openai_compat` 缺 Key / 非法 URL 校验 |
| `tests/test_actor.py` | 17 | `SimulatedActor` 文案 7 种动作语义与 SQL 动作链（含幂等）、未知任务类型、`LLMActor` prompt 与错误包装 |
| `tests/test_memory.py` | 15 | 短期最优 / streak / 指纹归一化；长期统计、召回过滤与排序、持久化往返、损坏文件报错 |
| `tests/test_reflector.py` | 14 | 问题→行动映射与去重、失败行动降级与兜底保留、记忆融合与不匹配经验过滤、`LLMReflector` 解析与回落 |
| `tests/test_scenarios.py` | 14 | 场景构造器、规则字典隔离、模型边界校验（空白字段 / 未知字段 / 分数越界 / 终止原因分类） |
| `tests/test_providers.py` | 12 | `MockLLMProvider` 脚本队列与耗尽报错、`OpenAICompatProvider` 请求构造 / 响应解析 / HTTP 与网络错误映射（`urlopen` 全部打桩） |
| `tests/test_cli.py` | 5 | 默认场景、`all` + JSON / Trace 导出、配置错误退出码 1、参数覆盖强制 `max_iterations`、非法场景 |
| `tests/test_trace.py` | 5 | 终端报告行内容 / 进度条 / 回退说明 / 无回退时不输出 notes、Markdown 表格、JSON 导出与失败报错 |
| `tests/test_errors.py` | 3 | 异常继承关系、`code`、`to_dict()`、`details` 实例隔离 |

**外部调用如何 mock**：`tests/fakes.py` 提供 `ScriptedActor`（按脚本返回候选）、`ScoreMapEvaluator`（查表打分，未配置候选直接报错以暴露意外调用）、`RaisingEvaluator`、`StubReflector`、`FakeClock`、`SlowReviseActor`；`MockLLMProvider` 用脚本队列模拟 LLM；`OpenAICompatProvider` 的 `urlopen` 用 `monkeypatch` 替换，断言请求 URL / Header / payload 与各类错误映射。

---

## 📁 目录结构

```text
reflexion-loop/
├── .github/workflows/ci.yml          # GitHub Actions：ruff + pytest（Python 3.10 / 3.11 / 3.12）
├── src/reflexion_loop/
│   ├── __init__.py                   # 包级导出与版本号
│   ├── config.py                     # Settings（REFLEXION_* 环境变量）+ fail-fast 校验
│   ├── errors.py                     # 类型化异常体系（code + details）
│   ├── models.py                     # TaskSpec / EvaluationResult / Issue / Reflection / IterationRecord / LoopResult / TerminationReason
│   ├── actions.py                    # 问题码 → 行动码映射与中文说明
│   ├── parsing.py                    # 从 LLM 文本中稳健提取 JSON 对象
│   ├── providers.py                  # LLMProvider：MockLLMProvider / OpenAICompatProvider（标准库 urllib）
│   ├── evaluators.py                 # 文案 / SQL 规则评估器、LLMEvaluator、ResilientEvaluator、ScenarioRuleEvaluator
│   ├── actor.py                      # BaseActor、SimulatedActor、LLMActor 与 prompt 构造
│   ├── reflector.py                  # BaseReflector、RuleReflector、LLMReflector
│   ├── memory.py                     # ShortTermMemory、LongTermMemory、Lesson（JSON 持久化）
│   ├── trace.py                      # TraceRecorder、render_report、render_markdown
│   ├── engine.py                     # ReflexionEngine：主循环、终止判定、回退保护
│   ├── scenarios.py                  # 内置演示场景：文案迭代优化、SQL 错误自修复
│   ├── factory.py                    # 按配置装配组件与引擎
│   └── cli.py                        # 命令行入口（python -m reflexion_loop.cli）
├── tests/                            # 149 个 pytest 用例 + fakes.py / conftest.py
├── examples/
│   ├── demo_copywriting_loop.py      # Demo 1：文案迭代，分数逐轮提升
│   ├── demo_sql_repair_loop.py       # Demo 2：SQL 错误自修复
│   └── demo_memory_reuse.py          # Demo 3：长期记忆跨任务复用
├── scripts/
│   ├── export_traces.py              # 导出 Trace JSON / Markdown 到 traces/
│   ├── benchmark_guards.py           # 9 组配置验证终止原因与守卫
│   └── render_screenshots.py         # 由真实运行输出生成 assets/screenshots/*.svg
├── docs/
│   ├── ARCHITECTURE.md               # 分层图、时序图、终止判定表、设计决策
│   ├── QUICKSTART.md                 # 安装、CLI、配置表、切换真实 LLM、代码内调用
│   └── TROUBLESHOOTING.md            # 12 条常见问题排查
├── assets/screenshots/               # 3 张 SVG 示意图（终端报告 ×2、分数轨迹 ×1）
├── .env.example                      # 配置模板（仅占位值，不含任何真实密钥）
├── .gitignore
├── pyproject.toml                    # 元数据、依赖、ruff / pytest / mypy 配置
├── requirements.txt
├── CHANGELOG.md
├── CONTRIBUTING.md
├── LICENSE                           # MIT
└── README.md
```

---

## 📚 技术栈

| 层 | 选型 | 版本（开发环境） | 选择理由 |
| --- | --- | --- | --- |
| 语言 | Python | 3.10+（开发与测试：3.13.14） | 类型注解 + `dataclass` / `Enum` / `match` 足够表达领域模型；AI 应用生态默认语言 |
| 数据校验 | `pydantic` | v2（2.14.4） | 领域模型边界校验（分数 0~1、非空字段、未知字段禁止）、序列化一键完成 |
| 配置 | `pydantic-settings` | v2（2.16.4） | 环境变量 / `.env` 统一读取 + 启动即校验（fail fast），密钥不落代码 |
| 测试 | `pytest` | 9.2.0 | fixture / `monkeypatch` / `parametrize`；全部外部调用用替身离线跑 |
| Lint | `ruff` | 0.17.7 | 快、单工具覆盖 E/F/W/I/B/UP 规则 |
| 类型检查 | `mypy` | dev 可选 | 配置已就绪（`pyproject.toml`），CI 不强制 |
| LLM 接入 | 标准库 `urllib.request` | — | 零第三方 SDK；`OpenAICompatProvider` 可接任意 OpenAI 兼容网关 |
| 运行时依赖总数 | **2 个**（pydantic、pydantic-settings） | — | 核心引擎不引入编排框架 / 向量库 / SDK，离线可读可测 |
| CI | GitHub Actions | Python 3.10 / 3.11 / 3.12 | `ruff check` + `pytest -q` |

---

## 🙏 参考与致谢

本项目的**代码为原创实现**，未复制任何第三方仓库代码；以下论文与开源项目提供了思想来源与工程参照，特此致谢：

| 来源 | 作者 / 维护方 | 许可 | 链接 | 借鉴了什么 | 本项目做的改进 / 差异 |
| --- | --- | --- | --- | --- | --- |
| **Reflexion: Language Agents with Verbal Reinforcement Learning**（NeurIPS 2023） | Noah Shinn, Federico Cassano, Edward Berman, Ashwin Gopinath, Karthik Narasimhan, Shunyu Yao | 论文（arXiv） | [arXiv:2303.11366](https://arxiv.org/abs/2303.11366) | “用语言化的反思替代权重更新”、把反思文本存入情节记忆缓冲区以指导下一次尝试的多轮试错范式 | 将反思落地为结构化的 `Reflection(actions + instruction)` 与“问题码 → 行动码”映射，使反思可被规则引擎与 LLM 共用；补齐论文未强调的工程约束：token 预算预检、循环指纹、超时、评估器降级、历史最优回退 |
| **Self-Refine: Iterative Refinement with Self-Feedback**（NeurIPS 2023） | Aman Madaan, Niket Tandon, Prakhar Gupta, Skyler Hallinan, Luyu Gao, Sarah Wiegreffe, Uri Alon, Nouha Dziri, Shrimai Prabhumoye, Yiming Yang, Shashank Gupta, Bodhisattwa Prasad Majumder, Katherine Hermann, Sean Welleck, Amir Yazdanbakhsh, Peter Clark | 论文（arXiv） | [arXiv:2303.17651](https://arxiv.org/abs/2303.17651) | “同一模型先给反馈再据此改写”的生成—反馈—改进循环，以及“停止条件”对迭代收益的强调 | 把反馈（Evaluator）与反思/改写（Reflector / Actor）拆成独立可替换组件；不要求同一模型自评自改；加入 patience（连续无改进即停）与历史最优回退，避免“反馈漂移”导致越改越差 |
| **ReAct: Synergizing Reasoning and Acting in Language Models**（ICLR 2023） | Shunyu Yao, Jeffrey Zhao, Dian Yu, Nan Du, Izhak Shafran, Karthik Narasimhan, Yuan Cao | 论文（arXiv） | [arXiv:2210.03629](https://arxiv.org/abs/2210.03629) | “推理—行动交替”的 agent 循环范式与把中间推理显式记录下来的做法 | 本项目聚焦“单任务自我修正”这一垂直闭环，把“思考”收敛为诊断 + 行动码，把“行动”限定为改写候选；逐轮 Trace 以事件流形式结构化记录每步的推理与行动 |
| **LangGraph** | LangChain, Inc. | MIT License | [github.com/langchain-ai/langgraph](https://github.com/langchain-ai/langgraph) | 把循环/状态/记忆/轨迹拆成可组合组件的工程化分层方式，以及“循环必须有显式终止条件”的设计意识 | 未依赖、未复制 LangGraph 代码；本项目用纯 Python 实现了更轻量的单任务反思循环（运行时仅 2 个依赖），并在“成本预算预检、评估器降级、长期经验召回门槛”上做了面向生产场景的显式设计；`BaseActor` 等接口可作为节点嵌入 LangGraph 等框架 |

**依赖库引用**：`pydantic`（MIT，[pydantic/pydantic](https://github.com/pydantic/pydantic)）、`pydantic-settings`（MIT，[pydantic/pydantic-settings](https://github.com/pydantic/pydantic-settings)）、`pytest`（MIT，[pytest-dev/pytest](https://github.com/pytest-dev/pytest)）、`ruff`（MIT，[astral-sh/ruff](https://github.com/astral-sh/ruff)）。

**数据与场景声明**：`scenarios.py` 中的文案规则、初始草稿、坏 SQL、评分权重均为本项目自行编写的演示数据（示例/demo 数据），不来自任何真实业务或第三方数据集；`SimulatedActor` 是刻意简化的确定性替身，用于离线演示“多轮反思收敛”，不代表真实 LLM 的行为分布。

---

## 📄 许可证

本项目基于 [MIT License](LICENSE) 开源，Copyright (c) 2026 Zhu Guanghui。

---

## 👤 作者

**朱光辉** — 约 6 年开发经验（数据开发起家），近 2 年专注 AI 应用落地：RAG、Agent、模型微调、Text-to-SQL 与数据治理。

> 这个项目想回答的问题：当“多轮反思”已经是常识，工程上怎样把它做成**可控（终止/预算/超时）、可回退（历史最优）、可复用（长期经验）、可复盘（Trace）**的模块？欢迎带着具体问题来聊。
