# 快速开始（QUICKSTART）

## 1. 环境要求

| 项 | 要求 | 说明 |
| --- | --- | --- |
| Python | 3.10+ | 开发与测试环境：Python 3.13 |
| 依赖 | `pydantic>=2.5`、`pydantic-settings>=2.1` | 开发依赖：`pytest`、`ruff`、`mypy` |
| 外部服务 | 无 | 默认离线模式（`REFLEXION_LLM_PROVIDER=simulated`），不需要任何 API Key |

## 2. 安装

```bash
# 方式 A：以可编辑方式安装（推荐，获得 reflexion-loop 命令行）
pip install -e ".[dev]"

# 方式 B：只装依赖，不安装包（需要用 PYTHONPATH=src 运行模块）
pip install -r requirements.txt
```

> 不安装任何东西也能直接跑 Demo：`examples/`、`scripts/` 下的脚本会把 `src/` 自动加入 `sys.path`。

## 3. 三步跑起来

```bash
# 1) 文案迭代优化：看到 0.15 → 0.355 → 0.68 → 0.886 → 0.983 逐轮提升并达标
python -m reflexion_loop.cli --scenario copywriting

# 2) 一次跑完两个场景（文案 + SQL 自修复）
python -m reflexion_loop.cli --scenario all

# 3) 最后跑一遍测试（149 个用例，离线）
python -m pytest -q
```

预期输出（节选，数值为离线 Demo 的示例数据）：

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
answer      :
✨ 我们公司推出了全行业记账软件，……「随手记」支持自动记账，3秒完成一笔记录。
```

```text
============================= 149 passed in 0.85s =============================
```

> 若未执行 `pip install -e .`，请用 `PYTHONPATH=src python -m reflexion_loop.cli --scenario all`
> （PowerShell：`$env:PYTHONPATH="src"; python -m reflexion_loop.cli --scenario all`）。

## 4. CLI 参数

```bash
python -m reflexion_loop.cli --help
```

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--scenario {copywriting,sql_repair,all}` | `copywriting` | 选择演示场景；`all` 依次运行并输出两份报告 |
| `--threshold FLOAT` | 场景推荐值（0.90 / 0.95） | 覆盖质量达标阈值，范围 `(0, 1]` |
| `--max-iterations INT` | 场景推荐值（6 / 8） | 覆盖最大评估次数（含初始候选） |
| `--patience INT` | `2` | 连续多少轮无实质改进即提前停止 |
| `--budget INT` | `12000` | 单任务 token 预算 |
| `--timeout FLOAT` | `60` | 单任务墙钟超时（秒） |
| `--json-out PATH` | 无 | 把 `LoopResult` 列表导出为 JSON |
| `--trace-dir DIR` | 无 | 把每个场景的 Trace 事件流导出到该目录 |

试一个“强制守卫触发”的例子：

```bash
python -m reflexion_loop.cli --scenario sql_repair --threshold 0.99 --max-iterations 2
# → termination : max_iterations，只评估 2 次，返回当前历史最优（0.55）
```

## 5. 可运行示例（examples/）

```bash
python examples/demo_copywriting_loop.py                  # 文案迭代优化（可加 --export traces 导出 trace）
python examples/demo_sql_repair_loop.py                   # SQL 错误自修复
python examples/demo_memory_reuse.py                      # 长期记忆跨任务复用（第二次任务 memory_hits > 0）
```

## 6. 实用脚本（scripts/）

```bash
python scripts/export_traces.py                           # 导出 Trace JSON + Markdown 复盘到 traces/
python scripts/benchmark_guards.py                        # 9 组配置验证四类业务终止 + 循环检测守卫
python scripts/render_screenshots.py                      # 由真实运行输出重新生成 assets/screenshots/*.svg
```

## 7. 配置（环境变量 / `.env`）

所有配置项都以 `REFLEXION_` 为前缀，可写入仓库根目录的 `.env`（模板见 `.env.example`，**切勿提交真实密钥**）。

| 环境变量 | 默认值 | 校验 | 说明 |
| --- | --- | --- | --- |
| `REFLEXION_MAX_ITERATIONS` | `6` | 1 ~ 20 | 最多评估多少个候选（含初始） |
| `REFLEXION_QUALITY_THRESHOLD` | `0.85` | `(0, 1]` | 质量达标阈值 |
| `REFLEXION_PATIENCE` | `2` | 1 ~ 10 | 连续无实质改进多少轮后停止 |
| `REFLEXION_MIN_IMPROVEMENT` | `0.01` | 0 ~ 1 | 判定“有实质改进”的最小分差 |
| `REFLEXION_TOKEN_BUDGET` | `12000` | ≥ 1 | 单任务 token 预算 |
| `REFLEXION_RUN_TIMEOUT_S` | `60` | > 0 | 单任务墙钟超时（秒） |
| `REFLEXION_MAX_OUTPUT_CHARS` | `4000` | 100 ~ 100000 | 单候选文本长度上限 |
| `REFLEXION_LLM_PROVIDER` | `simulated` | `simulated` / `openai_compat` | 组件模式 |
| `REFLEXION_LLM_BASE_URL` | `https://api.openai.com/v1` | 必须为 http(s) URL | OpenAI 兼容网关地址 |
| `REFLEXION_LLM_MODEL` | `gpt-4o-mini` | 非空 | 模型名 |
| `REFLEXION_LLM_API_KEY` | 无 | `openai_compat` 模式必填 | 仅从环境变量读取，禁止硬编码 |
| `REFLEXION_LLM_TIMEOUT_S` | `30` | > 0 | LLM 请求超时（秒） |
| `REFLEXION_MEMORY_PATH` | 无 | 路径 | 长期记忆 JSON 文件（CLI 运行结束后会写回） |
| `REFLEXION_TRACE_DIR` | 无 | 路径 | 保留字段，供上层自行导出 Trace |

非法配置会在**启动时**抛出 `ConfigError` 并退出（fail fast），例如：

```bash
REFLEXION_QUALITY_THRESHOLD=1.5 python -m reflexion_loop.cli
# 错误：[config_error] 配置校验失败: quality_threshold: Input should be less than or equal to 1
```

## 8. 切换到真实 LLM（可选）

```bash
# 1) 准备 .env（不要提交到仓库）
cp .env.example .env
# 2) 编辑 .env：取消注释并填写
#    REFLEXION_LLM_PROVIDER=openai_compat
#    REFLEXION_LLM_BASE_URL=https://your-gateway.example.com/v1
#    REFLEXION_LLM_MODEL=your-model
#    REFLEXION_LLM_API_KEY=sk-REPLACE_ME
# 3) 运行（规则评估器仍作为 LLM 评估/反思失败时的兜底）
python -m reflexion_loop.cli --scenario all
```

切换后组件自动变为：`LLMActor` + `LLMEvaluator`（外包 `ResilientEvaluator`，规则评估兜底）+ `LLMReflector`（规则反思兜底）。
缺少 `REFLEXION_LLM_API_KEY` 时启动即报 `ConfigError`，不会带着半截配置去发请求。

## 9. 在自己的代码里调用

```python
from reflexion_loop import (
    LongTermMemory,
    RuleReflector,
    ScenarioRuleEvaluator,
    SimulatedActor,
    ReflexionEngine,
    load_settings,
)
from reflexion_loop.scenarios import build_copywriting_task

memory = LongTermMemory()                       # 跨任务复用；可 LongTermMemory.load("traces/lessons.json")
settings = load_settings(quality_threshold=0.90)
engine = ReflexionEngine(
    settings, SimulatedActor(), ScenarioRuleEvaluator(), RuleReflector(), memory=memory
)
result = engine.run(build_copywriting_task())
print(result.termination_reason, result.best_score, result.answer)
```

更简单的装配方式（按配置选择模拟 / 真实 LLM 组件）：

```python
from reflexion_loop import build_engine, load_settings
engine = build_engine(load_settings())
```

## 10. 测试

```bash
python -m pytest -q                  # 149 个用例，约 1 秒，完全离线
python -m ruff check src tests examples scripts
```

若本机装有会与 pytest 自动加载冲突的第三方插件（例如全局安装的 `langsmith` pytest 插件报导入错误），可临时关闭插件自动加载：

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q
```
