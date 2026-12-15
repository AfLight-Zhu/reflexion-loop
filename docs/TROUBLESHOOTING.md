# 常见问题排查（TROUBLESHOOTING）

## 1. `pytest` 启动时报第三方插件导入错误

**现象**：运行 `python -m pytest` 时在收集用例前就报错，堆栈指向某个与本项目无关的全局插件（如 `langsmith` 的 pytest 插件）。

**原因**：pytest 默认自动加载本机已安装的所有 entry-point 插件；全局环境里插件版本不兼容会直接打断收集。

**处理**：关闭插件自动加载后再跑。本项目测试不依赖任何第三方 pytest 插件：

```bash
# bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q

# PowerShell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD="1"; python -m pytest -q
```

## 2. 启动即报 `[config_error] 配置校验失败`

**现象**：`python -m reflexion_loop.cli` 输出 `错误：[config_error] 配置校验失败: ...`，退出码 1。

**原因**：环境变量或 `.env` 里的某项不满足 `config.py` 的约束（例如阈值写成了 `1.5`、`MAX_ITERATIONS=0`、`PATIENCE` 超过 10）。

**处理**：

- 对照 `docs/QUICKSTART.md` 第 7 节的约束表检查 `.env` 与环境变量；
- `.env` 是相对**当前工作目录**读取的，请在仓库根目录运行，或直接 `export` 环境变量；
- 切到 `openai_compat` 却忘记配 `REFLEXION_LLM_API_KEY`，或 `REFLEXION_LLM_BASE_URL` 不是 http(s) 地址，也会触发此错误。

## 3. 每次运行都是 `budget_exhausted`，只评估了 1 次

**现象**：报告里 `termination : budget_exhausted`，`evaluations=1`。

**原因**：`REFLEXION_TOKEN_BUDGET` 太小（例如 300），引擎在下一轮预检时发现「已用 + 预计单轮成本 > 预算」，主动停手。

**处理**：调大预算（默认 12000），或查看 `IterationRecord.tokens_used` 估算真实单轮成本。预检使用历史单轮最大消耗作为估计值，属于保守策略；
如果确实只想要很少的预算，可同时调低 `max_iterations` 让语义更清晰。

## 4. 总是停在 `max_iterations`，分数没到阈值

**排查顺序**：

1. 看 `result.score_trace` 是否仍在上升——仍在上升说明只是轮次不够：调大 `max_iterations` 或适度降低 `quality_threshold`；
2. 看 `result.iterations[-1].issues`：如果问题一直是同一类且行动也是同一个，检查 Actor 是否真的执行了指令（见第 5 条）；
3. 看 `result.reverted_count`：若多轮被回退，说明改写质量在下降，可能是评估器与目标不一致（例如评估规则里的权重与业务诉求不符）。

## 5. 第 1 轮改写就触发 `loop_detected`

**现象**：`termination : loop_detected`，提示「第 1 轮候选与第 0 轮完全重复」。

**原因**：Actor 无视了反思指令，返回了与上一版相同的文本。离线模式下 `SimulatedActor` 只在认识行动码时才改动文本；
若 `actions` 落到了兜底的 `revise_general`，`SimulatedActor` 会原样返回，于是被循环检测拦下（这正是该守卫存在的意义：防止无意义地重复烧 token）。

**处理**：

- 查看 Trace 中 `reflection` 事件的 `actions` 字段，确认问题码是否有对应的行动码（`src/reflexion_loop/actions.py`）；
- 真实 LLM 场景下，检查 `LLMActor` 的 prompt 是否过长被截断、模型是否在复读，必要时提高 `max_tokens` 或换模型。

## 6. 总是 `no_improvement`

**原因**：连续 `patience` 轮没有刷新历史最优（增益 ≤ `min_improvement`）。常见于：Actor 改得很保守、评估器区分度太低、或任务已经接近局部最优。

**处理**：看 Trace 里每一轮的 `rubric` 定位卡住的分项；适度调大 `patience` 给更多尝试空间，或把 `min_improvement` 调小（例如 0.005）以免微小提升被忽略。

## 7. `TaskValidationError: 任务规则缺少 xxx`

**原因**：`TaskSpec.rules` 缺少对应评估器需要的键。两个内置规则评估器的必填键：

- 文案：`must_include`、`cta_keywords`、`min_chars`、`max_chars`、`max_avg_sentence_chars`（`forbidden_words` 可选）；
- SQL：`status_value`、`group_column`、`sum_column`、`alias`、`date_column`、`date_from`、`date_to`、`top_n`（`detail_columns` 可选）。

**处理**：用 `build_copywriting_task()` / `build_sql_repair_task()` 生成任务，或照 `src/reflexion_loop/scenarios.py` 补齐规则键。

## 8. 报告里出现 `degraded=True` 或 `fallback:rule:*`

**原因**：LLM 评估器 / LLM 反思器调用失败或输出无法解析，已自动降级为规则评估 / 规则反思。

**处理**：

- `result.degraded` 为 True 时看对应 `IterationRecord.rationale` 或 `evaluation.evaluator`，里面有降级原因；
- 常见原因：网关鉴权失败（401）、限流（429）、超时、模型返回了非 JSON 文本。检查 `.env` 与网关状态；
- 规则评估兜底只对内置场景（`copywriting` / `sql_repair`）有效；自定义 `task_type` 若没有对应规则评估器，降级会抛 `EvaluatorError`（「没有支持任务类型的规则评估器」）。

## 9. Windows 终端中文乱码

```powershell
chcp 65001
$env:PYTHONUTF8="1"
```

报告与 Trace JSON 均以 UTF-8 写入；终端乱码只会影响显示，不影响数据。

## 10. `MemoryStoreError: 长期记忆读取失败`

**原因**：`REFLEXION_MEMORY_PATH` 指向的文件内容损坏（非法 JSON、缺少 `lessons` 列表、字段校验失败）。

**处理**：删除该文件重新积累（文件不存在时会返回空记忆），或按 `LongTermMemory.to_dict()` 的结构手动修复。

## 11. 在仓库子目录里跑 `python -m reflexion_loop.cli` 报 `No module named reflexion_loop`

**原因**：未执行 `pip install -e .`，且没有把 `src/` 放进 `PYTHONPATH`。

**处理**：执行 `pip install -e ".[dev]"`，或在仓库根目录使用 `PYTHONPATH=src python -m reflexion_loop.cli ...`；`examples/` 与 `scripts/` 下的脚本已内置路径引导，可直接运行。

## 12. `mypy` 未安装 / 报告找不到

`mypy` 只是 `dev` 可选依赖（`pip install -e ".[dev]"` 会一并安装），CI 与本仓库的验收命令只依赖 `ruff` 与 `pytest`；未安装不影响运行与测试。
