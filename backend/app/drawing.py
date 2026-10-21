from __future__ import annotations

import math
import re
import textwrap
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

import cadquery as cq
import matplotlib

matplotlib.use("Agg")

from matplotlib import pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.font_manager import FontProperties


FONT_PATHS = (
    Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
)
PATH_TOKEN = re.compile(r"[ML]|[-+]?(?:\d*\.)?\d+(?:[eE][-+]?\d+)?")


def _font():
    path = next((path for path in FONT_PATHS if path.is_file()), None)
    if path is None:
        raise ValueError("生成中文工程图 PDF 需要 Arial Unicode 或 Noto Sans CJK 字体")
    return FontProperties(fname=str(path))


def _projected_paths(shape, direction):
    from cadquery.occ_impl.exporters.svg import getSVG

    svg = getSVG(shape, {
        "width": 600, "height": 400, "marginLeft": 10, "marginTop": 10,
        "projectionDir": direction, "showAxes": False, "showHidden": False,
    })
    root = ET.fromstring(svg)
    paths = []
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] != "path":
            continue
        tokens = PATH_TOKEN.findall(element.attrib.get("d", ""))
        points, index, command = [], 0, None
        while index < len(tokens):
            if tokens[index] in ("M", "L"):
                command = tokens[index]
                index += 1
                continue
            if command is None or index + 1 >= len(tokens):
                raise ValueError("CAD 投影视图包含无效路径")
            x, y = float(tokens[index]), float(tokens[index + 1])
            if not (math.isfinite(x) and math.isfinite(y)):
                raise ValueError("CAD 投影视图包含非有限坐标")
            points.append((x, y))
            index += 2
        if len(points) >= 2:
            paths.append(points)
    if not paths:
        raise ValueError("该设计没有可用于工程图的实体边线")
    return paths


def _dimension(ax, paths, horizontal_label, vertical_label, font):
    xs = [x for path in paths for x, _ in path]
    ys = [y for path in paths for _, y in path]
    xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
    width, height = max(xmax - xmin, 0.1), max(ymax - ymin, 0.1)
    offset = max(width, height) * 0.11
    ax.annotate("", (xmin, ymin - offset), (xmax, ymin - offset),
                arrowprops={"arrowstyle": "<->", "linewidth": 0.6, "color": "#334b5b"})
    ax.text((xmin + xmax) / 2, ymin - offset * 1.1, horizontal_label,
            ha="center", va="top", fontsize=7, fontproperties=font, color="#334b5b")
    ax.annotate("", (xmax + offset, ymin), (xmax + offset, ymax),
                arrowprops={"arrowstyle": "<->", "linewidth": 0.6, "color": "#334b5b"})
    ax.text(xmax + offset * 1.1, (ymin + ymax) / 2, vertical_label,
            ha="left", va="center", rotation=90, fontsize=7,
            fontproperties=font, color="#334b5b")
    ax.set_xlim(xmin - offset * 1.5, xmax + offset * 2.2)
    ax.set_ylim(ymin - offset * 2, ymax + offset * 1.2)


def _append_wrapped(lines, label, value, width=48):
    prefix = f"{label}："
    lines.extend(textwrap.wrap(prefix + value, width=width, break_long_words=True,
                               break_on_hyphens=False) or [prefix])


def _same_version_analysis(store, project_id, version, analysis_type):
    summaries = store.list_analysis_runs(project_id, limit=20, analysis_type=analysis_type)
    item = next((run for run in summaries if run["design_version"] == version
                 and run["status"] == "completed" and not run["stale"]), None)
    if item is None:
        return None
    return (store.get_static_analysis_run(project_id, item["run_id"]) if analysis_type == "static"
            else store.get_analysis_run(project_id, item["run_id"]))


def create_drawing_pdf(project: dict, step_path: Path, step_sha256: str, tolerance_mm: float | None,
                       dynamics_run: dict | None, static_run: dict | None) -> bytes:
    """Build a same-revision drawing and material schedule from the saved exact STEP."""
    geometry = project.get("geometry") or {}
    bounds = geometry.get("bounding_box")
    if not geometry.get("exact", {}).get("valid") or not bounds:
        raise ValueError("当前修订没有有效的精确 CAD 边界，无法生成工程图")
    shape = cq.importers.importStep(str(step_path)).val()
    if shape.isNull() or not shape.isValid():
        raise ValueError("当前修订的 STEP 无法作为有效工程图来源")
    font = _font()
    plt.rcParams["pdf.fonttype"] = 42
    min_xyz, max_xyz = bounds["min"], bounds["max"]
    dimensions = [round(max_xyz[index] - min_xyz[index], 2) for index in range(3)]
    label = lambda axis, value: f"{axis} {value:g} mm"
    views = [
        ("俯视 / XY", (0, 0, 1), label("L", dimensions[0]), label("W", dimensions[1])),
        ("正视 / XZ", (0, -1, 0), label("L", dimensions[0]), label("H", dimensions[2])),
        ("侧视 / YZ", (1, 0, 0), label("W", dimensions[1]), label("H", dimensions[2])),
    ]

    stream = BytesIO()
    with PdfPages(stream, metadata={"Title": f"{project['name']} 工程图",
                                    "Subject": f"Project {project['id']} revision {project['current_version']}"}) as pdf:
        fig = plt.figure(figsize=(16.54, 11.69), facecolor="white")
        fig.text(0.055, 0.945, project["name"], fontsize=21, fontproperties=font,
                 weight="bold", color="#233c4c")
        fig.text(0.055, 0.915, "工程图预览  ·  正投影  ·  单位 mm", fontsize=9,
                 fontproperties=font, color="#668093")
        fig.text(0.945, 0.945, f"修订 v{project['current_version']}", ha="right",
                 fontsize=13, fontproperties=font, color="#233c4c")
        fig.text(0.945, 0.915, datetime.now(timezone.utc).strftime("签发 %Y-%m-%d %H:%M UTC"),
                 ha="right", fontsize=8, fontproperties=font, color="#668093")
        fig.add_artist(plt.Line2D([0.055, 0.945], [0.895, 0.895], color="#aec0cc", linewidth=0.8,
                                  transform=fig.transFigure))

        for index, (title, direction, horizontal, vertical) in enumerate(views):
            left = 0.055 + index * 0.302
            ax = fig.add_axes([left, 0.505, 0.285, 0.36])
            paths = _projected_paths(shape, direction)
            if index:
                paths = [[(y, x) for x, y in points] for points in paths]
            for points in paths:
                ax.plot([point[0] for point in points], [point[1] for point in points],
                        color="#263f4f", linewidth=0.52)
            _dimension(ax, paths, horizontal, vertical, font)
            ax.set_aspect("equal", adjustable="box")
            ax.axis("off")
            ax.set_title(title, loc="left", fontproperties=font, fontsize=10,
                         color="#42657b", pad=7)
            for spine in ax.spines.values():
                spine.set_visible(True)
                spine.set_color("#d5e0e7")

        left = fig.add_axes([0.055, 0.075, 0.44, 0.37])
        right = fig.add_axes([0.525, 0.075, 0.42, 0.37])
        for ax in (left, right):
            ax.set_facecolor("#f8fafb")
            ax.set_xticks([])
            ax.set_yticks([])
            for spine in ax.spines.values():
                spine.set_color("#d5e0e7")
        left.text(0.025, 0.95, "零件、材料与总体尺寸", transform=left.transAxes,
                  va="top", fontsize=10, fontproperties=font, color="#42657b", weight="bold")
        parts = geometry.get("parts", [])
        definitions = {item["definition_id"]: item for item in project.get("part_definitions", [])}
        instance_definitions = {item["instance_id"]: item["definition_id"]
                                for item in project.get("instances", [])}
        rows = []
        process_labels = {"injection_molding": "注塑", "cnc": "CNC", "sheet_metal": "钣金", "fdm": "FDM"}
        kind_labels = {"manufactured": "制造", "purchased": "采购", "envelope": "包络"}
        for part in parts:
            definition_id = instance_definitions.get(part["part_id"], part["part_id"])
            definition = definitions.get(definition_id, {})
            manufacturing = definition.get("manufacturing") or {}
            material = manufacturing.get("material") or {}
            grade = material.get("grade") or material.get("material_id") or "未指定"
            if len(grade) > 24:
                grade = " ".join(grade.split()[-2:])
                if material.get("family"):
                    grade = f"{material['family']} / {grade}"
            rows.append([part["name"][:16], process_labels.get(manufacturing.get("process"), "未指定"),
                         grade, kind_labels.get(part["kind"], part["kind"])])
        if rows:
            table = left.table(cellText=rows[:12], colLabels=["零件", "工艺", "材料标识", "类别"],
                               colWidths=[0.36, 0.16, 0.28, 0.20], bbox=[0.025, 0.29, 0.95, 0.55],
                               cellLoc="left", colLoc="left")
            table.auto_set_font_size(False)
            table.set_fontsize(7)
            for cell in table.get_celld().values():
                cell.get_text().set_fontproperties(font)
                cell.set_edgecolor("#d5e0e7")
                cell.set_linewidth(0.35)
        left.text(0.025, 0.245, f"总体包围盒：L {dimensions[0]:g} × W {dimensions[1]:g} × H {dimensions[2]:g} mm",
                  transform=left.transAxes, fontsize=8, fontproperties=font, color="#334b5b")
        left.text(0.025, 0.195, f"一般公差：{f'±{tolerance_mm:g} mm' if tolerance_mm is not None else '未指定'}",
                  transform=left.transAxes, fontsize=8, fontproperties=font, color="#334b5b")
        if len(parts) > 12:
            left.text(0.025, 0.145, f"其余 {len(parts) - 12} 项零件与材料列在后续页。",
                      transform=left.transAxes, fontsize=7, fontproperties=font, color="#875b43")
        left.text(0.025, 0.085, f"Project {project['id']}  ·  STEP SHA-256 {step_sha256}",
                  transform=left.transAxes, fontsize=6.5, fontproperties=font, color="#71899a")

        checks = project.get("checks", [])
        failures = [item for item in checks if item.get("status") == "fail"]
        unchecked = [item for item in checks if item.get("status") == "not_checked"]
        lines = [f"硬规则：{len(failures)} 项失败；未检查：{len(unchecked)} 项。"]
        if failures:
            for item in failures[:3]:
                _append_wrapped(lines, "失败", f"{item.get('rule_id')}: {item.get('message', '')}", 52)
        else:
            lines.append("当前修订的确定性硬规则没有失败项。")
        for item in unchecked[:3]:
            _append_wrapped(lines, "未检查", f"{item.get('rule_id')}: {item.get('message', '')}", 52)
        if dynamics_run:
            result = dynamics_run.get("result") or {}
            request = dynamics_run.get("request") or {}
            trajectory = result.get("trajectory") or {}
            _append_wrapped(lines, "动力学", f"{dynamics_run['status']}；时长/步长 "
                            f"{request.get('duration_s', '—')} / {request.get('time_step_s', '—')} s；"
                            f"轨迹 {trajectory.get('status', '—')}，覆盖完整={trajectory.get('coverage_complete', '—')}。", 52)
        else:
            lines.append("动力学：当前修订没有已完成且未过期的分析结果。")
        if static_run:
            result = static_run.get("result") or {}
            request = static_run.get("request") or {}
            boundaries = ", ".join(f"{item.get('kind')}@{item.get('region_id')}"
                                    for item in request.get("boundaries", [])) or "未记录"
            _append_wrapped(lines, "静力", f"{static_run['status']}；零件 {request.get('instance_id', '—')}；"
                            f"网格 {request.get('target_element_size_mm', '—')} mm；"
                            f"载荷/支承 {boundaries}；最大 von Mises "
                            f"{result.get('maximum_von_mises_mpa', '—')} MPa。", 52)
            if result.get("safety_factor") is None:
                lines.append("静力安全系数未评估：材料没有可用来源许用应力。")
        else:
            lines.append("静力：当前修订没有已完成且未过期的分析结果。")
        if tolerance_mm is None:
            lines.append("未指定一般公差；图中未定义局部尺寸公差、基准或 GD&T。")
        lines.append("工程图供方案审阅；求解器完成或规则通过不代表设计强度/生产放行。")
        right.text(0.025, 0.95, "检查、分析与待确认项", transform=right.transAxes,
                   va="top", fontsize=10, fontproperties=font, color="#42657b", weight="bold")
        right.text(0.025, 0.86, "\n".join(lines), transform=right.transAxes, va="top",
                   fontsize=7.3, fontproperties=font, color="#334b5b", linespacing=1.55)

        fig.text(0.945, 0.035, "当前 Project 修订快照  ·  请工程人员复核", ha="right",
                 fontsize=7, fontproperties=font, color="#71899a")
        pdf.savefig(fig)
        plt.close(fig)

        for start in range(12, len(rows), 32):
            continuation = plt.figure(figsize=(16.54, 11.69), facecolor="white")
            continuation.text(0.055, 0.945, project["name"], fontsize=18,
                              fontproperties=font, weight="bold", color="#233c4c")
            continuation.text(0.055, 0.91, "零件、工艺与材料明细（续）", fontsize=10,
                              fontproperties=font, color="#668093")
            continuation.text(0.945, 0.945, f"修订 v{project['current_version']}", ha="right",
                              fontsize=13, fontproperties=font, color="#233c4c")
            continuation_axis = continuation.add_axes([0.055, 0.08, 0.89, 0.79])
            continuation_axis.axis("off")
            table = continuation_axis.table(
                cellText=rows[start:start + 32], colLabels=["零件", "工艺", "材料标识", "类别"],
                colWidths=[0.36, 0.16, 0.28, 0.20], bbox=[0, 0, 1, 1],
                cellLoc="left", colLoc="left")
            table.auto_set_font_size(False)
            table.set_fontsize(8)
            for cell in table.get_celld().values():
                cell.get_text().set_fontproperties(font)
                cell.set_edgecolor("#d5e0e7")
                cell.set_linewidth(0.35)
            continuation.text(0.945, 0.035,
                              f"Project {project['id']}  ·  STEP SHA-256 {step_sha256}",
                              ha="right", fontsize=6.5, fontproperties=font, color="#71899a")
            pdf.savefig(continuation)
            plt.close(continuation)
    return stream.getvalue()
