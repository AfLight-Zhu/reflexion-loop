# 贡献指南（CONTRIBUTING）

感谢关注 `reflexion-loop`。这是一个用于演示「生成 → 评估 → 反思 → 改进」循环模式的开源项目，欢迎通过 issue / PR 指出问题。

## 本地开发

```bash
pip install -e ".[dev]"
python -m pytest -q
python -m ruff check src tests examples scripts
python scripts/benchmark_guards.py
```

## 提交前检查清单

1. `python -m pytest -q` 全部通过（当前基线：149 passed），新增逻辑请补充对应测试，且测试必须离线可跑（外部调用用 `tests/fakes.py` 的替身或 `monkeypatch` 打桩）；
2. `python -m ruff check src tests examples scripts` 无告警（行宽 120，启用 E/F/W/I/B/UP）；
3. 不引入未在 `pyproject.toml` 声明的依赖，不硬编码任何密钥（配置一律走 `REFLEXION_*` 环境变量）；
4. 文档里的数字与命令须与实际运行结果一致；演示数据需标注“示例/demo 数据”。

## 扩展建议

- 新场景：在 `scenarios.py` 定义 `TaskSpec`，在 `evaluators.py` 增加对应的规则评估器并在 `ScenarioRuleEvaluator` 注册；
- 真实 LLM：实现 `LLMProvider.complete()` 或在 `factory.py` 增加装配分支；
- 新反思策略：实现 `BaseReflector.reflect()`，返回带 `actions` 与 `instruction` 的 `Reflection`。

## 提交信息

使用语义化前缀：`feat:` / `fix:` / `test:` / `docs:` / `chore:` / `refactor:` / `examples:`，正文说清“改了什么、为什么”。
