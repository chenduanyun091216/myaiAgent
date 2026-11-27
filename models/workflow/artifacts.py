"""Small, deterministic helpers for workflow-generated artifacts."""

import html
import re

from models.workflow.contracts import WorkflowValidationError


def safe_filename(value, suffix=""):
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "output")).strip("._") or "output"
    return f"{name}{suffix}" if suffix and not name.lower().endswith(suffix.lower()) else name


def chart_svg(chart):
    labels = [str(item) for item in chart.get("labels", [])]
    values = [float(item) for item in chart.get("values", [])]
    if not labels or len(labels) != len(values):
        raise WorkflowValidationError("图表 labels 和 values 必须是等长非空数组")
    width, height, left, bottom, top = 900, 520, 80, 70, 50
    max_value = max(max(values), 1)
    plot_width, plot_height = width - left - 30, height - top - bottom
    bar_width = plot_width / len(values) * 0.62
    bars = []
    for index, (label, value) in enumerate(zip(labels, values)):
        x = left + (index + 0.5) * plot_width / len(values) - bar_width / 2
        bar_height = max(0, value) / max_value * plot_height
        y = top + plot_height - bar_height
        bars.append(
            f'<rect x="{x:.2f}" y="{y:.2f}" width="{bar_width:.2f}" height="{bar_height:.2f}" rx="6" fill="#178b78"/>'
            f'<text x="{x + bar_width / 2:.2f}" y="{height - 32}" text-anchor="middle" fill="#475569" font-size="14">{html.escape(label)}</text>'
            f'<text x="{x + bar_width / 2:.2f}" y="{max(y - 8, 18):.2f}" text-anchor="middle" fill="#0f766e" font-size="13">{value:g}</text>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
        '<rect width="100%" height="100%" rx="18" fill="#f8fbfc"/>'
        f'<line x1="{left}" y1="{top + plot_height}" x2="{width - 30}" y2="{top + plot_height}" stroke="#94a3b8"/>'
        f'<line x1="{left}" y1="{top}" x2="{left}" y2="{top + plot_height}" stroke="#94a3b8"/>'
        + "".join(bars) + "</svg>"
    )
