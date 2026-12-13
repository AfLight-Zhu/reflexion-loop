"""把离线 Demo 的真实运行结果渲染为 SVG 示意图（assets/screenshots/）。

用法：
    python scripts/render_screenshots.py                      # 默认写入 assets/screenshots/
    python scripts/render_screenshots.py --out-dir some/dir

产物：
    copywriting-loop-trace.svg   # 文案场景终端输出（示意图，由真实运行输出排版生成）
    sql-repair-loop-trace.svg    # SQL 修复场景终端输出（示意图）
    score-progression.svg        # 两个场景的分数随轮次变化曲线（由真实运行数据绘制）

说明：这里没有使用真实终端截图，全部是脚本根据实际运行结果生成的 SVG 示意图（Schematic），
不是伪造的截图；图表数据即离线 Demo 的实际打分（示例/demo 数据）。
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from reflexion_loop.config import load_settings  # noqa: E402
from reflexion_loop.factory import build_engine  # noqa: E402
from reflexion_loop.models import LoopResult  # noqa: E402
from reflexion_loop.scenarios import build_copywriting_task, build_sql_repair_task  # noqa: E402
from reflexion_loop.trace import render_report  # noqa: E402

# ---- 配色（GitHub Dark 风格） ----
BG = "#0d1117"
BORDER = "#30363d"
GRID = "#21262d"
TEXT = "#c9d1d9"
MUTED = "#8b949e"
BRIGHT = "#e6edf3"
BLUE = "#58a6ff"
GREEN = "#3fb950"
PURPLE = "#bc8cff"
ORANGE = "#f0883e"
YELLOW = "#d29922"

TERMINAL_FONT = "'Cascadia Mono', Consolas, 'Courier New', 'Microsoft YaHei', 'PingFang SC', monospace"
CHART_FONT = "'Segoe UI', 'Microsoft YaHei', 'PingFang SC', Helvetica, Arial, sans-serif"


# ---------------------------------------------------------------------------
# 文本宽度估算与折行（CJK / emoji 按 2 个等宽字符计）
# ---------------------------------------------------------------------------


def _char_units(char: str) -> float:
    code = ord(char)
    if code >= 0x2E80 or 0x2600 <= code <= 0x27BF or 0x1F300 <= code <= 0x1FAFF:
        return 2.0
    return 1.0


def _text_units(text: str) -> float:
    return sum(_char_units(char) for char in text)


def _wrap_line(text: str, max_units: float) -> list[str]:
    if _text_units(text) <= max_units:
        return [text]
    chunks: list[str] = []
    current = ""
    width = 0.0
    for char in text:
        units = _char_units(char)
        if width + units > max_units and current:
            chunks.append(current)
            current = ""
            width = 0.0
        current += char
        width += units
    if current:
        chunks.append(current)
    return chunks


# ---------------------------------------------------------------------------
# 终端输出示意图
# ---------------------------------------------------------------------------

_TERMINATION_COLORS = {
    "quality_met": GREEN,
    "max_iterations": YELLOW,
    "no_improvement": YELLOW,
    "budget_exhausted": ORANGE,
    "loop_detected": ORANGE,
    "timeout": ORANGE,
    "actor_error": ORANGE,
}


def _report_rows(report: str, result: LoopResult) -> list[tuple[str, str, str | None, str]]:
    """把终端报告拆成 (前缀文本, 前缀颜色, 进度条文本或 None, 进度条颜色) 的行列表。"""
    rows: list[tuple[str, str, str | None, str]] = []
    in_answer = False
    for index, line in enumerate(report.splitlines()):
        if in_answer:
            rows.append((line, BRIGHT, None, BRIGHT))
            continue
        if index == 0:
            rows.append((line, BLUE, None, BLUE))
            continue
        if line.startswith("termination :"):
            fill = _TERMINATION_COLORS.get(result.termination_reason.value, ORANGE)
            rows.append((line, fill, None, fill))
            continue
        if line.startswith("answer"):
            in_answer = True
            rows.append((line, MUTED, None, MUTED))
            continue
        if "█" in line or "░" in line:
            bar_start = min(i for i, ch in enumerate(line) if ch in "█░")
            record = next(
                (rec for rec in result.iterations if line.lstrip().startswith(f"{rec.iteration} ")),
                None,
            )
            bar_fill = GREEN if record is not None and record.is_best else BLUE
            rows.append((line[:bar_start], TEXT, line[bar_start:], bar_fill))
            continue
        if line.strip().startswith("it "):
            rows.append((line, MUTED, None, MUTED))
            continue
        rows.append((line, MUTED, None, MUTED))
    return rows


def render_terminal_svg(*, title: str, report: str, result: LoopResult, width: int = 980) -> str:
    """渲染终端窗口风格的 SVG 示意图。"""
    padding = 28
    char_w = 7.8
    font_size = 13
    line_height = 21
    top_bar = 40
    max_units = (width - 2 * padding) / char_w - 1

    visual_rows: list[tuple[str, str, str | None, str]] = []
    for prefix, fill, bar, bar_fill in _report_rows(report, result):
        if bar is None:
            for chunk in _wrap_line(prefix, max_units):
                visual_rows.append((chunk, fill, None, bar_fill))
        else:
            visual_rows.append((prefix, fill, bar, bar_fill))

    height = top_bar + padding + len(visual_rows) * line_height + padding - 8
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">',
        f"<title>{escape(title)}</title>",
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="14" fill="{BG}"/>',
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="14" fill="none" '
        f'stroke="{BORDER}" stroke-width="1"/>',
        f'<path d="M0 40 H{width}" stroke="{BORDER}" stroke-width="1"/>',
    ]
    for index, color in enumerate(("#ff5f56", "#ffbd2e", "#27c93f")):
        parts.append(f'<circle cx="{22 + index * 20}" cy="20" r="6" fill="{color}"/>')
    parts.append(
        f'<text x="94" y="24.5" font-family="{TERMINAL_FONT}" font-size="12.5" fill="{MUTED}">'
        f"{escape(title)}</text>"
    )

    y = top_bar + padding + 12
    for row_index, (text, fill, bar, bar_fill) in enumerate(visual_rows):
        weight = ' font-weight="600"' if row_index == 0 else ""
        parts.append(
            f'<text x="{padding}" y="{y}" font-family="{TERMINAL_FONT}" font-size="{font_size}" '
            f'fill="{fill}"{weight} xml:space="preserve">{escape(text)}</text>'
        )
        if bar is not None:
            bar_x = padding + _text_units(text) * char_w
            parts.append(
                f'<text x="{bar_x:.1f}" y="{y}" font-family="{TERMINAL_FONT}" '
                f'font-size="{font_size}" fill="{bar_fill}" xml:space="preserve">{escape(bar)}</text>'
            )
        y += line_height
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


# ---------------------------------------------------------------------------
# 分数轨迹折线图
# ---------------------------------------------------------------------------


def _text_width(text: str, font_size: float) -> float:
    """按字号估算文本宽度（px），用于图例排布。"""
    total = 0.0
    for char in text:
        if ord(char) >= 0x2E80:
            total += font_size
        elif char == " ":
            total += font_size * 0.3
        else:
            total += font_size * 0.56
    return total


def _pill_label(x: float, y: float, text: str, color: str, *, anchor: str = "middle") -> list[str]:
    """带深色底衬的数值标签（底衬避免与折线 / 阈值虚线互相遮挡）。"""
    font_size = 11.5
    pad_x = 5.0
    box_w = _text_width(text, font_size) + 2 * pad_x + 2
    if anchor == "middle":
        box_x = x - box_w / 2
    elif anchor == "start":
        box_x = x - pad_x
    else:
        box_x = x - box_w + pad_x
    return [
        f'<rect x="{box_x:.1f}" y="{y - font_size:.1f}" width="{box_w:.1f}" height="{font_size + 5:.1f}" '
        f'rx="3.5" fill="{BG}" opacity="0.86"/>',
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="{CHART_FONT}" font-size="{font_size}" fill="{color}" '
        f'font-weight="600" text-anchor="{anchor}">{escape(text)}</text>',
    ]


def render_chart_svg(
    *,
    series: Sequence[tuple[str, str, LoopResult, str]],
    thresholds: dict[str, tuple[float, str, str]],
    footer: str = "",
    width: int = 980,
    height: int = 460,
) -> str:
    """绘制“轮次 → 候选得分”折线图。

    series: [(任务类型, 图例名, LoopResult, 颜色)]；
    thresholds: {任务类型: (阈值, 颜色, 图例文字)}；
    奇数序号系列的数值标签画在数据点上方，偶数序号画在下方，避免两条曲线标签互相压住。
    """
    left, right = 78.0, width - 46.0
    top, bottom = 134.0, height - 108.0
    max_iter = max(len(result.iterations) for _, _, result, _ in series) - 1
    max_iter = max(max_iter, 1)
    series_types = {item[0] for item in series}

    def x_pos(iteration: int) -> float:
        return left + (right - left) * iteration / max_iter

    def y_pos(score: float) -> float:
        return bottom - (bottom - top) * score

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="score progression chart">',
        "<title>Reflexion Loop score progression (schematic)</title>",
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="14" fill="{BG}"/>',
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="14" fill="none" '
        f'stroke="{BORDER}" stroke-width="1"/>',
        f'<text x="34" y="36" font-family="{CHART_FONT}" font-size="19" font-weight="600" fill="{BRIGHT}">'
        "分数逐轮提升：Reflexion Loop 在两个内置场景的收敛轨迹</text>",
        f'<text x="34" y="58" font-family="{CHART_FONT}" font-size="12.5" fill="{MUTED}">'
        "示意图（Schematic）：由 scripts/render_screenshots.py 运行离线 Demo 生成，"
        "数据为示例/demo 数据；横轴 iter 0 为初始候选。</text>",
    ]

    # ---- 图例 ----
    legend_x = 34.0
    legend_y = 90.0
    legend_items: list[tuple[str, str, str]] = [(name, color, "solid") for _, name, _, color in series]
    legend_items += [
        (label, color, "dashed")
        for task_type, (_, color, label) in thresholds.items()
        if task_type in series_types
    ]
    for label, color, style in legend_items:
        dash = ' stroke-dasharray="6 4"' if style == "dashed" else ""
        parts.append(
            f'<line x1="{legend_x:.1f}" y1="{legend_y}" x2="{legend_x + 26:.1f}" y2="{legend_y}" '
            f'stroke="{color}" stroke-width="3"{dash}/>'
        )
        parts.append(
            f'<text x="{legend_x + 34:.1f}" y="{legend_y + 4.5}" font-family="{CHART_FONT}" '
            f'font-size="13" fill="{TEXT}">{escape(label)}</text>'
        )
        legend_x += 34 + _text_width(label, 13) + 28

    # ---- 横向网格与 Y 轴刻度 ----
    for tick in range(0, 11):
        value = tick / 10
        y = y_pos(value)
        stroke = BORDER if tick in (0, 10) else GRID
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="{stroke}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{left - 12:.1f}" y="{y + 4:.1f}" font-family="{CHART_FONT}" font-size="12" '
            f'fill="{MUTED}" text-anchor="end">{value:.1f}</text>'
        )

    # ---- 纵向网格与 X 轴刻度 ----
    for iteration in range(max_iter + 1):
        x = x_pos(iteration)
        parts.append(
            f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{bottom}" stroke="{GRID}" stroke-width="1"/>'
        )
        label = f"iter {iteration}" + (" (initial)" if iteration == 0 else "")
        parts.append(
            f'<text x="{x:.1f}" y="{bottom + 22:.1f}" font-family="{CHART_FONT}" font-size="12" '
            f'fill="{MUTED}" text-anchor="middle">{escape(label)}</text>'
        )

    # ---- 阈值虚线：最高阈值标注在线上方，其余在线下方，避免文字互相压住 ----
    ordered_thresholds = sorted(
        [(task_type, value) for task_type, value in thresholds.items() if task_type in series_types],
        key=lambda item: item[1][0],
        reverse=True,
    )
    for rank, (_task_type, (threshold, color, label)) in enumerate(ordered_thresholds):
        y = y_pos(threshold)
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="{color}" '
            f'stroke-width="1.6" stroke-dasharray="6 5" opacity="0.85"/>'
        )
        label_y = y - 7 if rank == 0 else y + 17
        parts.extend(_pill_label(left + 12, label_y, label, color, anchor="start"))

    # ---- 折线与数据点 ----
    for index, (_task_type, _name, result, color) in enumerate(series):
        points = " ".join(
            f"{x_pos(record.iteration):.1f},{y_pos(record.score):.1f}" for record in result.iterations
        )
        parts.append(
            f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2.6" '
            'stroke-linejoin="round" stroke-linecap="round"/>'
        )
        label_above = index % 2 == 1
        for record in result.iterations:
            x = x_pos(record.iteration)
            y = y_pos(record.score)
            parts.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.6" fill="{BG}" stroke="{color}" stroke-width="2.4"/>'
            )
            anchor = "start" if record.iteration == 0 else "middle"
            label_x = x + 9 if record.iteration == 0 else x
            label_y = y - 10 if label_above else y + 19
            parts.extend(_pill_label(label_x, label_y, f"{record.score:.3f}", color, anchor=anchor))

    if footer:
        parts.append(
            f'<text x="34" y="{height - 20}" font-family="{CHART_FONT}" font-size="11.5" fill="{MUTED}">'
            f"{escape(footer)}</text>"
        )
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="渲染 assets/screenshots 下的 SVG 示意图")
    parser.add_argument(
        "--out-dir", type=Path, default=ROOT / "assets" / "screenshots", help="输出目录（默认 assets/screenshots/）"
    )
    args = parser.parse_args(argv)
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    copy_result = build_engine(load_settings(quality_threshold=0.90)).run(build_copywriting_task())
    sql_result = build_engine(load_settings(quality_threshold=0.95, max_iterations=8)).run(build_sql_repair_task())

    terminal_jobs = [
        (
            "copywriting-loop-trace.svg",
            "python examples/demo_copywriting_loop.py --threshold 0.90",
            copy_result,
        ),
        (
            "sql-repair-loop-trace.svg",
            "python examples/demo_sql_repair_loop.py --threshold 0.95",
            sql_result,
        ),
    ]
    for filename, title, result in terminal_jobs:
        svg = render_terminal_svg(title=title, report=render_report(result), result=result)
        (out_dir / filename).write_text(svg, encoding="utf-8")
        print(f"[render] {filename}  ({len(svg)} bytes)")

    footer = (
        f"两个场景均以 {copy_result.termination_reason.value} 收敛："
        f"文案 {copy_result.initial_score:.3f} → {copy_result.best_score:.3f}"
        f"（{len(copy_result.iterations)} 次评估），"
        f"SQL 修复 {sql_result.initial_score:.3f} → {sql_result.best_score:.3f}"
        f"（{len(sql_result.iterations)} 次评估）。"
    )
    chart = render_chart_svg(
        series=[
            ("copywriting", "文案 copywriting-001", copy_result, BLUE),
            ("sql_repair", "SQL 修复 sql-repair-001", sql_result, PURPLE),
        ],
        thresholds={
            "copywriting": (0.90, GREEN, "文案阈值 0.90"),
            "sql_repair": (0.95, ORANGE, "SQL 阈值 0.95"),
        },
        footer=footer,
    )
    (out_dir / "score-progression.svg").write_text(chart, encoding="utf-8")
    print(f"[render] score-progression.svg  ({len(chart)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
