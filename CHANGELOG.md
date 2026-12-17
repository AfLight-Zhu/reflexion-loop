# Changelog

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 风格，版本号遵循语义化版本。
所有演示分数与 token 数均来自离线 `SimulatedActor` + 规则评估器的示例/demo 数据。

## [0.3.1] - 2026-12-17

### Changed
- `.env.example` 与 README 补充 DeepSeek 接入示例（`REFLEXION_LLM_PROVIDER=openai_compat` + `https://api.deepseek.com` + `deepseek-chat`）。

## [0.3.0] - 2026-12-15

### 新增

- `ReflexionEngine` 循环控制器：生成 → 评估 → 反思 → 改进 主循环；四类业务终止（`quality_met` / `max_iterations` /
  `no_improvement` / `budget_exhausted`）与三类守卫（`loop_detected` / `timeout` / `actor_error`），判定顺序固定；
- 预算预检（按历史单轮最大 token 预估）、可注入时钟的超时判定、候选归一化指纹循环检测、历史最优回退保护；
- `TraceRecorder` / `render_report` / `render_markdown`：逐轮事件流、JSON 导出、终端对齐报告与 Markdown 复盘表；
- 内置演示场景 `scenarios.py`：文案迭代优化（六维规则评估）、SQL 错误自修复（五项结构检查 + 危险语句判 0）；
- `factory.build_engine` 装配工厂与 `python -m reflexion_loop.cli` 命令行入口；
- 149 个 pytest 用例（`tests/`），含 `ScriptedActor`、`ScoreMapEvaluator`、`FakeClock` 等替身，全程离线；
- `examples/`：文案 Demo、SQL 修复 Demo、长期记忆复用 Demo；
- `scripts/`：`export_traces.py`、`benchmark_guards.py`（9 组配置验证守卫）、`render_screenshots.py`（生成 SVG 示意图）；
- `docs/`：`ARCHITECTURE.md`、`QUICKSTART.md`、`TROUBLESHOOTING.md`；README、CHANGELOG、GitHub Actions CI。

### 变更

- 长期记忆召回改为只保留对本轮候选行动有效的经验（`lessons_applied` 更准确，`memory_hits` 不再虚高）；
- `TraceRecorder` 作为空对象时 falsy 导致引擎误建新记录器的问题修复（改用 `is not None` 判断）；
- `OpenAICompatProvider` 对仅含空白的 `api_key` / `model` 也做拒绝；
- `pytest` 配置移除 `addopts = "-q"`，使 `python -m pytest -q` 正常输出汇总行。

## [0.2.0] - 2026-11-28

### 新增

- `evaluators.py`：`CopywritingEvaluator`、`SqlRepairEvaluator`、`ScenarioRuleEvaluator`、`LLMEvaluator`（JSON 解析 + 失败回落）、
  `ResilientEvaluator`（主评估器异常回落）；
- `actor.py`：`BaseActor`、`SimulatedActor`（文案 / SQL 动作变换，模拟“每轮只修一个最高优先级问题”）、`LLMActor` 与初始 / 改写 prompt 构造；
- `reflector.py`：`RuleReflector`（问题码 → 行动码、失败行动降级、融合长期记忆）、`LLMReflector`（失败回落规则反思）；
- `memory.py`：`ShortTermMemory`（历史最优、连续无改进计数、候选指纹）、`LongTermMemory` / `Lesson`（按 `(task_type, action)` 聚合、召回门槛、JSON 持久化）；
- `actions.py`：问题码 → 行动码映射与中文说明；`parsing.py`：从 LLM 输出中稳健提取 JSON 对象。

## [0.1.0] - 2026-11-09

### 新增

- 项目脚手架：`pyproject.toml`、`requirements.txt`、`.env.example`、`.gitignore`、MIT `LICENSE`；
- `config.py`：`Settings`（`REFLEXION_*` 环境变量 + `.env`，启动即校验）、`load_settings`、`get_settings`；
- `errors.py`：类型化异常体系（`code` + `details` + `to_dict()`）；
- `models.py`：`TaskSpec`、`Issue`、`EvaluationResult`、`Reflection`、`TerminationReason`、`IterationRecord`、`LoopResult`；
- `providers.py`：`LLMProvider`、`ChatMessage`、`LLMResponse`、`MockLLMProvider`、`OpenAICompatProvider`（标准库 `urllib`）。
