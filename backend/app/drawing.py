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
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Vec

matplotlib.use("Agg")

from matplotlib import pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Arc, Circle, FancyBboxPatch, Polygon, Rectangle


FONT_PATHS = (
    Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
)
PATH_TOKEN = re.compile(r"[ML]|[-+]?(?:\d*\.)?\d+(?:[eE][-+]?\d+)?")
DETAIL_SCALES = (10, 5, 2, 1, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01, 0.005)
PARAMETER_LABELS = {
    "x": "X 坐标", "y": "Y 坐标", "z": "Z 坐标", "length": "长度", "width": "宽度",
    "height": "高度", "thickness": "厚度", "wall_thickness": "壁厚", "floor_thickness": "底厚",
    "corner_radius": "圆角半径", "draft_angle": "拔模角", "angle_degrees": "旋转角",
    "axis_position": "旋转轴位置", "gap": "间隙", "hole_clearance": "孔间隙",
    "outer_diameter": "外径", "hole_diameter": "孔径", "screw_shank_diameter": "螺钉杆径",
    "screw_head_diameter": "螺钉头径", "screw_length": "螺钉长度", "depth": "深度",
    "counterbore_diameter": "沉孔直径", "counterbore_depth": "沉孔深度", "spacing": "间距",
    "count": "数量", "inside_radius": "内圆角", "position": "位置", "pin_diameter": "销直径",
    "pin_length": "销长度", "beam_width": "梁宽", "beam_thickness": "梁厚", "beam_length": "梁长",
    "hook_depth": "钩深", "hook_height": "钩高", "hook_overhang": "钩伸出量", "min_wall_thickness": "最小壁厚",
    "min_engagement_length": "最小啮合长度", "seal_groove_width": "密封槽宽", "seal_groove_depth": "密封槽深",
    "seal_groove_inset": "密封槽内缩", "tool_diameter": "刀具直径", "tool_length": "刀具长度",
    "min_edge_distance": "最小边距", "corner_relief": "转角避空",
}
SKETCH_DIMENSION_LABELS = {
    "length": "线长", "distance": "间距", "radius": "半径", "angle": "夹角",
    "orientation": "方向角", "arc_angle": "圆弧角",
}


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


def _radius_leader(ax, paths, label, font, geometry=None):
    xs = [x for path in paths for x, _ in path]
    ys = [y for path in paths for _, y in path]
    if geometry is None:
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        radius = ((max(xs) - min(xs)) + (max(ys) - min(ys))) / 4
        angle = math.radians(42)
    else:
        cx, cy, radius, angle = geometry
    direction = math.cos(angle), math.sin(angle)
    ax.annotate(label,
                (cx + radius * direction[0], cy + radius * direction[1]),
                (cx + radius * 1.55 * direction[0], cy + radius * 1.55 * direction[1]),
                ha="left", va="bottom", fontsize=8, fontproperties=font, color="#334b5b",
                arrowprops={"arrowstyle": "->", "linewidth": 0.7, "color": "#334b5b"})
    ax.set_xlim(min(min(xs), cx - 1.3 * radius), max(max(xs), cx + 2.15 * radius))
    ax.set_ylim(min(min(ys), cy - 1.3 * radius), max(max(ys), cy + 2.15 * radius))


def _distance_dimension(ax, paths, points, label, font):
    xs = [x for path in paths for x, _ in path]
    ys = [y for path in paths for _, y in path]
    (x1, y1), (x2, y2) = points
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    nx, ny = -dy / length, dx / length
    center = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2
    if nx * (mx - center[0]) + ny * (my - center[1]) < 0:
        nx, ny = -nx, -ny
    span = max(max(xs) - min(xs), max(ys) - min(ys))
    reach = (max(xs) - min(xs)) * abs(nx) / 2 + (max(ys) - min(ys)) * abs(ny) / 2
    offset = reach - ((mx - center[0]) * nx + (my - center[1]) * ny) + span * 0.1
    q1, q2 = (x1 + nx * offset, y1 + ny * offset), (x2 + nx * offset, y2 + ny * offset)
    ax.plot((x1, q1[0]), (y1, q1[1]), color="#334b5b", linewidth=0.5)
    ax.plot((x2, q2[0]), (y2, q2[1]), color="#334b5b", linewidth=0.5)
    ax.annotate("", q2, q1, arrowprops={"arrowstyle": "<->", "linewidth": 0.7, "color": "#334b5b"})
    angle = math.degrees(math.atan2(dy, dx))
    if angle > 90 or angle < -90:
        angle += 180
    ax.text((q1[0] + q2[0]) / 2 + nx * span * 0.025,
            (q1[1] + q2[1]) / 2 + ny * span * 0.025, label,
            ha="center", va="bottom", rotation=angle, rotation_mode="anchor",
            fontsize=7, fontproperties=font, color="#334b5b")
    margin = span * 0.25
    ax.set_xlim(min(min(xs), q1[0], q2[0]) - margin, max(max(xs), q1[0], q2[0]) + margin)
    ax.set_ylim(min(min(ys), q1[1], q2[1]) - margin, max(max(ys), q1[1], q2[1]) + margin)


def _angle_dimension(ax, paths, geometry, label, font):
    vertex, first, second, _ = geometry
    angles = [math.degrees(math.atan2(point[1] - vertex[1], point[0] - vertex[0]))
              for point in (first, second)]
    sweep = (angles[1] - angles[0]) % 360
    if sweep > 180:
        angles.reverse()
        sweep = 360 - sweep
    radius = min(math.dist(vertex, first), math.dist(vertex, second)) * 0.28
    ax.add_patch(Arc(vertex, 2 * radius, 2 * radius, theta1=angles[0], theta2=angles[0] + sweep,
                     linewidth=0.7, color="#334b5b"))
    for angle, direction in ((angles[0], 1), (angles[0] + sweep, -1)):
        theta = math.radians(angle)
        point = (vertex[0] + radius * math.cos(theta), vertex[1] + radius * math.sin(theta))
        tangent = (-direction * math.sin(theta), direction * math.cos(theta))
        tail = (point[0] - tangent[0] * radius * 0.12, point[1] - tangent[1] * radius * 0.12)
        ax.annotate("", point, tail,
                    arrowprops={"arrowstyle": "->", "linewidth": 0.6, "color": "#334b5b"})
    middle = math.radians(angles[0] + sweep / 2)
    text_point = (vertex[0] + radius * 1.45 * math.cos(middle),
                  vertex[1] + radius * 1.45 * math.sin(middle))
    rotation = math.degrees(middle)
    if rotation > 90 or rotation < -90:
        rotation += 180
    ax.text(*text_point, label, ha="center", va="center", rotation=rotation,
            rotation_mode="anchor", fontsize=7, fontproperties=font, color="#334b5b")
    xs = [x for path in paths for x, _ in path]
    ys = [y for path in paths for _, y in path]
    margin = max(max(xs) - min(xs), max(ys) - min(ys)) * 0.2
    ax.set_xlim(min(xs) - margin, max(xs) + margin)
    ax.set_ylim(min(ys) - margin, max(ys) + margin)


def _arc_angle_dimension(ax, paths, geometry, label, font):
    cx, cy, radius, start, sweep = geometry
    dimension_radius = radius * 0.38
    samples = [start + sweep * index / 48 for index in range(49)]
    arc_x = [cx + dimension_radius * math.cos(angle) for angle in samples]
    arc_y = [cy + dimension_radius * math.sin(angle) for angle in samples]
    ax.plot(arc_x, arc_y, color="#334b5b", linewidth=0.7)
    for angle, direction in ((start, 1), (start + sweep, -1)):
        boundary = (cx + radius * math.cos(angle), cy + radius * math.sin(angle))
        point = (cx + dimension_radius * math.cos(angle), cy + dimension_radius * math.sin(angle))
        ax.plot((boundary[0], point[0]), (boundary[1], point[1]),
                color="#334b5b", linewidth=0.5)
        tangent = (-direction * math.sin(angle), direction * math.cos(angle))
        tail = (point[0] - tangent[0] * dimension_radius * 0.12,
                point[1] - tangent[1] * dimension_radius * 0.12)
        ax.annotate("", point, tail,
                    arrowprops={"arrowstyle": "->", "linewidth": 0.6, "color": "#334b5b"})
    middle = start + sweep / 2
    text_point = (cx + dimension_radius * 1.4 * math.cos(middle),
                  cy + dimension_radius * 1.4 * math.sin(middle))
    rotation = math.degrees(middle) + (90 if sweep > 0 else -90)
    if rotation > 90 or rotation < -90:
        rotation += 180
    ax.text(*text_point, label, ha="center", va="center", rotation=rotation,
            rotation_mode="anchor", fontsize=7, fontproperties=font, color="#334b5b")
    xs = [x for path in paths for x, _ in path]
    ys = [y for path in paths for _, y in path]
    margin = radius * 0.25
    ax.set_xlim(min(cx - radius - margin, min(xs) - margin),
                max(cx + radius + margin, max(xs) + margin))
    ax.set_ylim(min(cy - radius - margin, min(ys) - margin),
                max(cy + radius + margin, max(ys) + margin))


def _orientation_dimension(ax, paths, geometry, label, font):
    if abs(geometry[4]) > 1e-8:
        _arc_angle_dimension(ax, paths, geometry, label, font)
        return
    cx, cy, radius = geometry[:3]
    xs = [x for path in paths for x, _ in path]
    ys = [y for path in paths for _, y in path]
    ax.text(cx + radius * 0.2, cy + radius * 0.45, label,
            ha="left", va="bottom", fontsize=7, fontproperties=font, color="#334b5b")
    margin = radius * 0.25
    ax.set_xlim(min(cx - radius - margin, min(xs) - margin),
                max(cx + radius + margin, max(xs) + margin))
    ax.set_ylim(min(cy - radius - margin, min(ys) - margin),
                max(cy + radius + margin, max(ys) + margin))


def _scale_label(scale):
    return f"{scale:g}:1" if scale >= 1 else f"1:{1 / scale:.2f}".rstrip("0").rstrip(".")


def _append_wrapped(lines, label, value, width=48):
    prefix = f"{label}："
    lines.extend(textwrap.wrap(prefix + value, width=width, break_long_words=True,
                               break_on_hyphens=False) or [prefix])


def _feature_part_names(project):
    names = {}
    for part in (project.get("geometry") or {}).get("parts", []):
        for feature_id in part.get("feature_ids", []):
            names.setdefault(feature_id, [])
            if part["name"] not in names[feature_id]:
                names[feature_id].append(part["name"])
    return names


def _drawing_schedules(project):
    """List only dimensions and datums explicitly stored by the selected design revision."""
    part_names = _feature_part_names(project)
    features = {feature["feature_id"]: feature for feature in project.get("features", [])}
    dimension_rows = []
    referenced_sketches = {}
    for feature in features.values():
        parameters = feature.get("parameters") or {}
        owners = part_names.get(feature["feature_id"], [])
        part_name = owners[0] if len(owners) <= 1 else f"{owners[0]} 等{len(owners)}个实例"
        if not owners:
            part_name = "项目特征"
        for key, value in parameters.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            unit = "°" if key in ("draft_angle", "angle_degrees") else "项" if key == "count" else "mm"
            dimension_rows.append([part_name[:20], feature.get("name", feature["feature_id"]),
                                   feature["feature_id"], PARAMETER_LABELS.get(key, key), f"{value:g} {unit}"])
        feature_label = feature.get("name", feature["feature_id"])
        for key in ("sketch_id", "profile_sketch_id", "path_sketch_id"):
            if parameters.get(key):
                referenced_sketches[parameters[key]] = (part_name, feature_label)
        for sketch_id in parameters.get("section_sketch_ids", []):
            referenced_sketches[sketch_id] = (part_name, feature_label)

    sketch_names = {sketch["sketch_id"]: sketch["name"] for sketch in project.get("sketches", [])}
    for sketch in project.get("sketches", []):
        owner = referenced_sketches.get(sketch["sketch_id"], ("草图", sketch["name"]))
        for constraint in sketch.get("constraints", []):
            kind = constraint.get("kind")
            value = constraint.get("value")
            if kind not in ("length", "distance", "radius", "angle", "orientation", "arc_angle") or value is None:
                continue
            unit = "°" if kind in ("angle", "orientation", "arc_angle") else "mm"
            label = f"{sketch_names[sketch['sketch_id']]} · {SKETCH_DIMENSION_LABELS[kind]} · {','.join(constraint['entity_ids'])}"
            dimension_rows.append([owner[0][:20], owner[1],
                                   f"{sketch['sketch_id']}:{constraint['constraint_id']}", label,
                                   f"{value:g} {unit}"])

    definitions = {item["definition_id"]: item for item in project.get("part_definitions", [])}
    instances = project.get("instances", [])
    datum_rows = []
    for definition in definitions.values():
        placements = [item for item in instances if item["definition_id"] == definition["definition_id"]]
        owners = [item["name"] for item in placements] or [definition["name"]]
        for owner in owners:
            for datum in definition.get("datums", []):
                pose = datum.get("pose") or {}
                position = ", ".join(f"{value:g}" for value in pose.get("translation_mm", [0, 0, 0]))
                rotation = ", ".join(f"{value:g}" for value in pose.get("rotation_xyzw", [0, 0, 0, 1]))
                datum_rows.append([owner[:20], datum["name"], datum["datum_id"],
                                   f"{datum['kind']} / {datum.get('status', 'valid')}",
                                   f"局部位置 {position} mm；局部姿态 xyzw {rotation}"])
    if len(dimension_rows) + len(datum_rows) > 5000:
        # shortcut: cap drawing schedule size at 5000 entries; revisit after production-scale PDF benchmarks.
        raise ValueError("尺寸与基准条目超过 PDF 当前上限5000项，请缩小图纸范围")
    return dimension_rows, datum_rows


def _drawing_annotation_rows(project, projection_status=None):
    features = {item["feature_id"]: item for item in project.get("features", [])}
    sketches = {item["sketch_id"]: item for item in project.get("sketches", [])}
    definitions = {item["definition_id"]: item for item in project.get("part_definitions", [])}
    owners = _feature_part_names(project)
    source_labels = {"user_instruction": "用户明确要求", "standard": "标准", "document": "来源文件"}
    symbol_labels = {"flatness": "平面度", "parallelism": "平行度",
                     "perpendicularity": "垂直度", "position": "位置度"}
    projection_status = projection_status or {}
    rows = []
    for item in project.get("drawing_annotations", []):
        if item.get("feature_id"):
            feature = features[item["feature_id"]]
            owner_names = owners.get(item["feature_id"], [])
            owner = owner_names[0] if owner_names else definitions.get(feature.get("target_definition_id"), {}).get("name", "项目特征")
            target = f"{feature['feature_id']}.{item['parameter']}"
            if len(owner_names) > 1:
                owner += f" 等{len(owner_names)}个实例"
        else:
            sketch = sketches[item["sketch_id"]]
            constraint = next(value for value in sketch["constraints"]
                              if value["constraint_id"] == item["constraint_id"])
            feature = next(value for value in features.values()
                           if value.get("type") in ("cut", "hole")
                           and value.get("parameters", {}).get("sketch_id") == sketch["sketch_id"])
            owner_names = owners.get(feature["feature_id"], [])
            owner = owner_names[0] if owner_names else definitions.get(feature.get("target_definition_id"), {}).get("name", "项目特征")
            dimension_kind = {"radius": "半径", "distance": "定位间距", "angle": "夹角",
                              "orientation": "方向角",
                              "arc_angle": "圆弧角"}.get(
                constraint["kind"], "线长")
            dimension_unit = "°" if constraint["kind"] in ("angle", "orientation", "arc_angle") else "mm"
            target = (f"{sketch['name']} · {constraint['constraint_id']} · "
                      f"{','.join(constraint['entity_ids'])} · {dimension_kind} {constraint['value']:g} {dimension_unit}")
            if len(owner_names) > 1:
                owner += f" 等{len(owner_names)}个实例"
        unit = "°" if item["kind"] == "angular" else "mm"
        if item["kind"] == "geometric":
            value = f"{symbol_labels[item['symbol']]} {item['value']:g} mm"
        else:
            value = f"±{item['value']:g} {unit}"
        datums = "、".join(item.get("datum_ids", [])) or "—"
        source = f"{source_labels[item['source_kind']]}：{item['source_reference']}"
        rows.append([textwrap.fill(f"{owner} · {target}", 40), value,
                     textwrap.fill(datums, 20), textwrap.fill(source, 30),
                     textwrap.fill(projection_status.get(item["annotation_id"], "仅参数索引"), 22)])
    return rows


_STEP_SPAN_PARAMETERS = {
    "shell": {"length", "width", "height"},
    "stock": {"length", "width", "height"},
    "sheet_blank": {"length", "width", "thickness"},
}


def _step_solid_matches_part(solid, part):
    if part.get("solid_count") != 1 or not math.isclose(
            solid.Volume(), part.get("volume_mm3", -1), rel_tol=1e-7, abs_tol=1e-4):
        return False
    box = solid.BoundingBox()
    actual = {"min": (box.xmin, box.ymin, box.zmin), "max": (box.xmax, box.ymax, box.zmax)}
    expected = part.get("bbox") or {}
    return all(len(expected.get(side, [])) == 3 and all(
        math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-4)
        for a, b in zip(actual[side], expected[side])) for side in ("min", "max"))


def _pocket_bottom_geometry(local_bbox, parameters, transform, parameter):
    radius = parameters["corner_radius"]
    x = local_bbox["min"][0] + parameters["x"]
    y = local_bbox["min"][1] + parameters["y"]
    z = local_bbox["max"][2] - parameters["depth"]
    core = ((x + radius, y + radius), (x + parameters["length"] - radius, y + radius),
            (x + radius, y + parameters["width"] - radius),
            (x + parameters["length"] - radius, y + parameters["width"] - radius))
    world_core = [_instance_point((point[0], point[1], z), transform) for point in core]
    expected = (min(point[0] for point in world_core) - radius,
                min(point[1] for point in world_core) - radius,
                z + transform[3],
                max(point[0] for point in world_core) + radius,
                max(point[1] for point in world_core) + radius)
    if parameter == "length":
        points = ((x, y + parameters["width"] / 2, z),
                  (x + parameters["length"], y + parameters["width"] / 2, z))
    else:
        points = ((x + parameters["length"] / 2, y, z),
                  (x + parameters["length"] / 2, y + parameters["width"], z))
    return expected, tuple(_instance_point(point, transform)[:2] for point in points)


def _pocket_bottom_face(solid, expected, parameters):
    radius = parameters["corner_radius"]
    expected_area = (parameters["length"] * parameters["width"]
                     - (4 - math.pi) * radius ** 2)
    matches = []
    for face in solid.Faces():
        if face.geomType() != "PLANE":
            continue
        try:
            normal = face.normalAt().toTuple()
        except Exception:
            continue
        if abs(abs(normal[2]) - 1) > 1e-7:
            continue
        box = face.BoundingBox()
        actual = (box.xmin, box.ymin, (box.zmin + box.zmax) / 2, box.xmax, box.ymax)
        if (box.zmax - box.zmin <= 1e-4
                and all(math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-4)
                        for a, b in zip(actual, expected))
                and math.isclose(face.Area(), expected_area, rel_tol=1e-7, abs_tol=1e-4)):
            matches.append(face)
    return matches[0] if len(matches) == 1 else None


def _pocket_corner_faces(solid, local_bbox, parameters, transform):
    # shortcut: only four vertical quarter-cylinder corners, extend if pocket profiles become non-rectangular.
    radius = parameters["corner_radius"]
    if radius <= 0:
        return None
    x = local_bbox["min"][0] + parameters["x"]
    y = local_bbox["min"][1] + parameters["y"]
    zmin = local_bbox["max"][2] - parameters["depth"] + transform[3]
    zmax = local_bbox["max"][2] + transform[3]
    centers = ((x + radius, y + radius), (x + parameters["length"] - radius, y + radius),
               (x + parameters["length"] - radius, y + parameters["width"] - radius),
               (x + radius, y + parameters["width"] - radius))
    radius_geometry = None
    for cx, cy in centers:
        world_x, world_y, _ = _instance_point((cx, cy, 0), transform)
        matches = []
        for face in solid.Faces():
            if face.geomType() != "CYLINDER":
                continue
            try:
                cylinder = face._geomAdaptor().Cylinder()
                axis = cylinder.Axis()
                location = axis.Location()
                if (not math.isclose(cylinder.Radius(), radius, rel_tol=1e-7, abs_tol=1e-4)
                        or abs(abs(axis.Direction().Z()) - 1) > 1e-7
                        or not math.isclose(location.X(), world_x, rel_tol=0, abs_tol=1e-4)
                        or not math.isclose(location.Y(), world_y, rel_tol=0, abs_tol=1e-4)
                        or not math.isclose(face.Area(), math.pi * radius * parameters["depth"] / 2,
                                            rel_tol=1e-7, abs_tol=1e-4)):
                    continue
            except Exception:
                continue
            box = face.BoundingBox()
            if (math.isclose(box.zmin, zmin, rel_tol=1e-7, abs_tol=1e-4)
                    and math.isclose(box.zmax, zmax, rel_tol=1e-7, abs_tol=1e-4)):
                matches.append(face)
        if len(matches) != 1:
            return None
        face = matches[0]
        arc = next((edge for edge in face.Edges() if edge.geomType() == "CIRCLE"), None)
        if arc is None:
            return None
        center = arc._geomAdaptor().Circle().Location()
        middle = arc.positionAt(0.5)
        angle = math.atan2(middle.y - center.Y(), middle.x - center.X())
        if radius_geometry is None:
            radius_geometry = (center.X(), center.Y(), radius, angle)
    expected, _ = _pocket_bottom_geometry(local_bbox, parameters, transform, "length")
    bottom_face = _pocket_bottom_face(solid, expected, parameters)
    return (bottom_face.outerWire(), radius_geometry) if bottom_face is not None else None


def _counterbore_cylinder_face(solid, local_bbox, parameters, parameter, transform):
    counterbore = parameters["counterbore_diameter"] > 0
    if parameter in ("counterbore_diameter", "counterbore_depth") and not counterbore:
        return None
    radius = (parameters["hole_diameter"] if parameter == "hole_diameter"
              else parameters["counterbore_diameter"]) / 2
    top = local_bbox["max"][2]
    x = local_bbox["min"][0] + parameters["x"]
    y = local_bbox["min"][1] + parameters["y"]
    zmin = top - parameters["depth"]
    zmax = top - parameters["counterbore_depth"] if counterbore else top
    if parameter != "hole_diameter":
        zmin = top - parameters["counterbore_depth"]
        zmax = top
    world_center = _instance_point((x, y, top), transform)
    zmin += transform[3]
    zmax += transform[3]
    height = zmax - zmin
    expected = (world_center[0] - radius, world_center[1] - radius, zmin,
                world_center[0] + radius, world_center[1] + radius, zmax)
    matches = []
    for face in solid.Faces():
        if face.geomType() != "CYLINDER":
            continue
        try:
            cylinder = face._geomAdaptor().Cylinder()
            axis = cylinder.Axis().Direction()
            if (not math.isclose(cylinder.Radius(), radius, rel_tol=1e-7, abs_tol=1e-4)
                    or abs(abs(axis.Z()) - 1) > 1e-7):
                continue
        except Exception:
            continue
        box = face.BoundingBox()
        actual = (box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax)
        if (all(math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-4)
                for a, b in zip(actual, expected))
                and math.isclose(face.Area(), 2 * math.pi * radius * height,
                                 rel_tol=1e-7, abs_tol=1e-4)):
            matches.append(face)
    return matches[0] if len(matches) == 1 else None


# shortcut: map only exact XY circles/rectangles until the solver exposes resolved entities with stable IDs.
def _sketch_hole_face(solid, feature, sketch, instance, instances):
    if sketch.get("plane") != "XY":
        return None
    profile = [item for item in sketch.get("entities", []) if not item.get("construction")]
    if len(profile) != 1 or profile[0].get("type") != "circle":
        return None
    entity = profile[0]
    constraints = sketch.get("constraints", [])
    if any(constraint.get("kind") != "radius"
           or constraint.get("entity_ids") != [entity["entity_id"]]
           or constraint.get("value") is None for constraint in constraints):
        return None
    radius = constraints[0]["value"] if constraints else entity["radius"]
    if any(not math.isclose(constraint["value"], radius, rel_tol=1e-7, abs_tol=1e-4)
           for constraint in constraints):
        return None
    transform = _instance_transform(instance, instances)
    if transform is None:
        return None
    origin = sketch.get("origin", [0, 0, 0])
    x, y, start = _instance_point((origin[0] + entity["center"][0],
                                   origin[1] + entity["center"][1], origin[2]), transform)
    end = start + (-1 if feature["parameters"].get("reverse") else 1) * feature["parameters"]["length"]
    zmin, zmax = min(start, end), max(start, end)
    expected = (x - radius, y - radius, zmin, x + radius, y + radius, zmax)
    matches = []
    for face in solid.Faces():
        if face.geomType() != "CYLINDER":
            continue
        try:
            cylinder = face._geomAdaptor().Cylinder()
            axis = cylinder.Axis().Direction()
            if (not math.isclose(cylinder.Radius(), radius, rel_tol=1e-7, abs_tol=1e-4)
                    or abs(abs(axis.Z()) - 1) > 1e-7
                    or not math.isclose(face.Area(), 2 * math.pi * radius * feature["parameters"]["length"],
                                        rel_tol=1e-7, abs_tol=1e-4)):
                continue
        except Exception:
            continue
        box = face.BoundingBox()
        actual = (box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax)
        if all(math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-4)
               for a, b in zip(actual, expected)):
            matches.append(face)
    return matches[0] if len(matches) == 1 else None


def _sketch_arc_edge_geometry(edge):
    if edge.geomType() != "CIRCLE":
        return None
    circle = edge._geomAdaptor().Circle()
    center, radius = circle.Location(), circle.Radius()
    cx, cy = center.X(), center.Y()
    first, middle, last = edge.startPoint(), edge.positionAt(0.5), edge.endPoint()
    start = math.atan2(first.y - cy, first.x - cx)
    mid = math.atan2(middle.y - cy, middle.x - cx)
    end = math.atan2(last.y - cy, last.x - cx)
    ccw_sweep = (end - start) % (2 * math.pi)
    through_ccw = (mid - start) % (2 * math.pi)
    sweep = ccw_sweep if through_ccw <= ccw_sweep + 1e-9 else ccw_sweep - 2 * math.pi
    return cx, cy, radius, start, sweep


def _sketch_arc_constraint_geometry(sketch, constraint):
    if sketch.get("plane") != "XY" or constraint.get("kind") not in ("radius", "arc_angle"):
        return None
    profile = [item for item in sketch.get("entities", []) if not item.get("construction")]
    entity_id = constraint.get("entity_ids", [None])[0]
    arc = next((item for item in profile
                if item.get("entity_id") == entity_id and item.get("type") == "arc"), None)
    if arc is None:
        return None
    chords = [item for item in profile if item.get("type") == "line" and (
        math.dist(arc["start"], item["start"]) <= 1e-7
        and math.dist(arc["end"], item["end"]) <= 1e-7
        or math.dist(arc["start"], item["end"]) <= 1e-7
        and math.dist(arc["end"], item["start"]) <= 1e-7)]
    if len(chords) != 1:
        return None
    chord = chords[0]
    constraints = sketch.get("constraints", [])
    related = [item for item in constraints
               if arc["entity_id"] in item.get("entity_ids", [])
               or chord["entity_id"] in item.get("entity_ids", [])]
    dimensions = [item for item in related if item.get("kind") in ("radius", "arc_angle")]
    joins = [item for item in related if item.get("kind") == "coincident"]
    if (constraint not in dimensions or not 1 <= len(dimensions) <= 2
            or len({item["kind"] for item in dimensions}) != len(dimensions)
            or len(joins) != 2 or len(related) != 2 + len(dimensions)
            or constraint.get("entity_ids") != [arc["entity_id"]]
            or any(item.get("entity_ids") != [arc["entity_id"]] or item.get("value") is None
                   for item in dimensions)
            or any(set(item.get("entity_ids", [])) != {arc["entity_id"], chord["entity_id"]}
                   for item in joins)):
        return None
    from .sketch_solver import solve_sketch
    report, wires, entity_edges = solve_sketch(sketch, return_entity_edges=True)
    if not wires or report["closed_wire_count"] != len(wires) or _sketch_wire_edges(profile, entity_edges, wires) is None:
        return None
    arc_edge, chord_edge = entity_edges.get(arc["entity_id"]), entity_edges.get(chord["entity_id"])
    if arc_edge is None or chord_edge is None or arc_edge.geomType() != "CIRCLE" or chord_edge.geomType() != "LINE":
        return None
    if not (math.dist((arc_edge.startPoint().x, arc_edge.startPoint().y),
                      (chord_edge.startPoint().x, chord_edge.startPoint().y)) <= 1e-6
            and math.dist((arc_edge.endPoint().x, arc_edge.endPoint().y),
                          (chord_edge.endPoint().x, chord_edge.endPoint().y)) <= 1e-6
            or math.dist((arc_edge.startPoint().x, arc_edge.startPoint().y),
                         (chord_edge.endPoint().x, chord_edge.endPoint().y)) <= 1e-6
            and math.dist((arc_edge.endPoint().x, arc_edge.endPoint().y),
                          (chord_edge.startPoint().x, chord_edge.startPoint().y)) <= 1e-6):
        return None
    geometry = _sketch_arc_edge_geometry(arc_edge)
    if geometry is None:
        return None
    cx, cy, radius, start, sweep = geometry
    if any(not math.isclose(radius, item["value"], rel_tol=1e-7, abs_tol=1e-4)
           for item in dimensions if item["kind"] == "radius"):
        return None
    if any(not math.isclose(abs(math.degrees(sweep)), abs(item["value"]), rel_tol=1e-7, abs_tol=1e-4)
           for item in dimensions if item["kind"] == "arc_angle"):
        return None
    return cx, cy, radius, start, sweep


def _arc_bounds(cx, cy, radius, start, sweep):
    angles = [start, start + sweep]
    for angle in (0, math.pi / 2, math.pi, 3 * math.pi / 2):
        distance = ((angle - start) % (2 * math.pi) if sweep > 0
                    else (start - angle) % (2 * math.pi))
        if distance <= abs(sweep) + 1e-9:
            angles.append(angle)
    points = [(cx + radius * math.cos(angle), cy + radius * math.sin(angle)) for angle in angles]
    return min(x for x, _ in points), min(y for _, y in points), max(x for x, _ in points), max(y for _, y in points)


def _sketch_arc_step_face(solid, feature, sketch, transform, geometry):
    cx, cy, radius, start, sweep = geometry
    origin = sketch.get("origin", [0, 0, 0])
    cx, cy, z_start = _instance_point((origin[0] + cx, origin[1] + cy, origin[2]), transform)
    start += transform[0]
    z_end = z_start + (-1 if feature["parameters"].get("reverse") else 1) * feature["parameters"]["length"]
    zmin, zmax = min(z_start, z_end), max(z_start, z_end)
    xmin, ymin, xmax, ymax = _arc_bounds(cx, cy, radius, start, sweep)
    expected = (xmin, ymin, zmin, xmax, ymax, zmax)
    matches = []
    for face in solid.Faces():
        if face.geomType() != "CYLINDER":
            continue
        try:
            cylinder = face._geomAdaptor().Cylinder()
            axis = cylinder.Axis()
            location = axis.Location()
            if (not math.isclose(cylinder.Radius(), radius, rel_tol=1e-7, abs_tol=1e-4)
                    or abs(abs(axis.Direction().Z()) - 1) > 1e-7
                    or not math.isclose(location.X(), cx, rel_tol=0, abs_tol=1e-4)
                    or not math.isclose(location.Y(), cy, rel_tol=0, abs_tol=1e-4)
                    or not math.isclose(face.Area(), radius * abs(sweep) * feature["parameters"]["length"],
                                        rel_tol=1e-7, abs_tol=1e-4)):
                continue
        except Exception:
            continue
        box = face.BoundingBox()
        actual = (box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax)
        if all(math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-4) for a, b in zip(actual, expected)):
            matches.append(face)
    if len(matches) != 1:
        return None
    return matches[0], (cx, cy, radius, start, sweep), (xmax - xmin, ymax - ymin)


def _sketch_arc_cylinder_face(solid, feature, sketch, instance, instances, constraint):
    geometry = _sketch_arc_constraint_geometry(sketch, constraint)
    transform = _instance_transform(instance, instances)
    if geometry is None or transform is None:
        return None
    return _sketch_arc_step_face(solid, feature, sketch, transform, geometry)


def _sketch_multiwire_circle_radius_face(solid, feature, sketch, instance, instances, constraint):
    # shortcut: only full-circle radius targets in XY CNC multiwire cuts; extend when other profiles need oblique views.
    profile = [item for item in sketch.get("entities", []) if not item.get("construction")]
    entity_id = constraint.get("entity_ids", [None])[0]
    circle = next((item for item in profile
                   if item.get("entity_id") == entity_id and item.get("type") == "circle"), None)
    if sketch.get("plane") != "XY" or len(profile) <= 1 or circle is None:
        return None
    dimensions = [item for item in sketch.get("constraints", []) if entity_id in item.get("entity_ids", [])]
    if (constraint not in dimensions or not dimensions
            or any(item.get("kind") != "radius" or item.get("entity_ids") != [entity_id]
                   or item.get("value") is None for item in dimensions)):
        return None
    from .sketch_solver import solve_sketch
    report, wires, entity_edges = solve_sketch(sketch, return_entity_edges=True)
    if not wires or report["closed_wire_count"] != len(wires) or _sketch_wire_edges(profile, entity_edges, wires) is None:
        return None
    edge = entity_edges.get(entity_id)
    geometry = _sketch_arc_edge_geometry(edge) if edge is not None else None
    if (geometry is None or not math.isclose(abs(geometry[4]), 2 * math.pi, rel_tol=0, abs_tol=1e-5)
            or any(not math.isclose(geometry[2], item["value"], rel_tol=1e-7, abs_tol=1e-4)
                   for item in dimensions)):
        return None
    transform = _instance_location(instance, instances)
    if transform is None:
        return None
    origin = sketch.get("origin", [0, 0, 0])
    center = gp_Pnt(origin[0] + geometry[0], origin[1] + geometry[1], origin[2])
    axis = gp_Vec(0, 0, 1)
    transformation = transform.wrapped.Transformation()
    center.Transform(transformation)
    axis.Transform(transformation)
    axis_tuple = (axis.X(), axis.Y(), axis.Z())
    signed_length = (-1 if feature["parameters"].get("reverse") else 1) * feature["parameters"]["length"]
    matches = []
    for face in solid.Faces():
        if face.geomType() != "CYLINDER":
            continue
        try:
            cylinder = face._geomAdaptor().Cylinder()
            cylinder_axis = cylinder.Axis()
            axis_direction = cylinder_axis.Direction().Coord()
            axis_location = cylinder_axis.Location()
            if (not math.isclose(cylinder.Radius(), geometry[2], rel_tol=1e-7, abs_tol=1e-4)
                    or abs(sum(a * b for a, b in zip(axis_tuple, axis_direction))) < 1 - 1e-7
                    or not math.isclose(face.Area(), 2 * math.pi * geometry[2] * abs(signed_length),
                                        rel_tol=1e-7, abs_tol=1e-4)):
                continue
            offset = (axis_location.X() - center.X(), axis_location.Y() - center.Y(),
                      axis_location.Z() - center.Z())
            axial_offset = sum(a * b for a, b in zip(offset, axis_tuple))
            radial_offset = math.sqrt(max(0, sum(value * value for value in offset) - axial_offset ** 2))
            if radial_offset > 1e-4:
                continue
            circle_centers = [edge._geomAdaptor().Circle().Location() for edge in face.Edges()
                              if edge.geomType() == "CIRCLE"]
            if len(circle_centers) != 2:
                continue
            end_offsets = []
            for point in circle_centers:
                delta = (point.X() - center.X(), point.Y() - center.Y(), point.Z() - center.Z())
                axial = sum(a * b for a, b in zip(delta, axis_tuple))
                radial = math.sqrt(max(0, sum(value * value for value in delta) - axial ** 2))
                if radial > 1e-4:
                    break
                end_offsets.append(axial)
            if (len(end_offsets) == 2
                    and all(math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-4)
                            for a, b in zip(sorted(end_offsets), sorted((0, signed_length))))):
                matches.append(face)
        except Exception:
            continue
    if len(matches) != 1:
        return None
    view = gp_Ax2(gp_Pnt(), gp_Dir(*axis_tuple))
    x_axis, y_axis = view.XDirection().Coord(), view.YDirection().Coord()
    center_tuple = (center.X(), center.Y(), center.Z())
    projected_center = (sum(a * b for a, b in zip(center_tuple, x_axis)),
                        sum(a * b for a, b in zip(center_tuple, y_axis)))
    return (matches[0], (2 * geometry[2], 2 * geometry[2]),
            (*projected_center, geometry[2], 0), axis_tuple)


def _sketch_arc_chord_side_faces(solid, feature, sketch, instance, instances):
    constraint = next((item for item in sketch.get("constraints", [])
                       if item.get("kind") in ("radius", "arc_angle")), None)
    geometry = _sketch_arc_constraint_geometry(sketch, constraint) if constraint else None
    transform = _instance_transform(instance, instances)
    if geometry is None or transform is None:
        return None
    mapped = _sketch_arc_cylinder_face(solid, feature, sketch, instance, instances, constraint)
    if mapped is None:
        return None
    arc_face, _, _ = mapped
    cx, cy, radius, start, sweep = geometry
    local_ends = ((cx + radius * math.cos(start), cy + radius * math.sin(start)),
                  (cx + radius * math.cos(start + sweep), cy + radius * math.sin(start + sweep)))
    origin = sketch.get("origin", [0, 0, 0])
    chord = [_instance_point((origin[0] + x, origin[1] + y, origin[2]), transform)
             for x, y in local_ends]
    z_start = origin[2] + transform[3]
    z_end = z_start + (-1 if feature["parameters"].get("reverse") else 1) * feature["parameters"]["length"]
    zmin, zmax = min(z_start, z_end), max(z_start, z_end)
    dx, dy = chord[1][0] - chord[0][0], chord[1][1] - chord[0][1]
    chord_length = math.hypot(dx, dy)
    expected = (min(chord[0][0], chord[1][0]), min(chord[0][1], chord[1][1]), zmin,
                max(chord[0][0], chord[1][0]), max(chord[0][1], chord[1][1]), zmax)
    normal = (dy / chord_length, -dx / chord_length)
    faces = []
    for face in solid.Faces():
        if face.geomType() != "PLANE":
            continue
        try:
            actual_normal = face.normalAt().toTuple()
        except Exception:
            continue
        if abs(abs(actual_normal[0] * normal[0] + actual_normal[1] * normal[1]) - 1) > 1e-7:
            continue
        box = face.BoundingBox()
        actual = (box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax)
        if (all(math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-4)
                for a, b in zip(actual, expected))
                and math.isclose(face.Area(), chord_length * feature["parameters"]["length"],
                                 rel_tol=1e-7, abs_tol=1e-4)):
            faces.append(face)
    if len(faces) != 1:
        return None
    _, ymin, _, ymax = _arc_bounds(cx, cy, radius, start, sweep)
    return cq.Compound.makeCompound([arc_face, faces[0]]), (feature["parameters"]["length"], ymax - ymin)


def _sketch_multiwire_cut_faces(solid, feature, sketch, instance, instances, solved):
    profile = [item for item in sketch.get("entities", []) if not item.get("construction")]
    report, wires, entity_edges = solved
    if (sketch.get("plane") != "XY" or len(wires) <= 1 or report["closed_wire_count"] != len(wires)
            or not profile or any(item.get("type") not in ("line", "arc", "circle") for item in profile)):
        return (len(wires), None) if len(wires) > 1 else None
    edges = _sketch_wire_edges(profile, entity_edges, wires)
    transform = _instance_transform(instance, instances)
    if edges is None or transform is None:
        return len(wires), None
    faces, y_values = [], []
    for edge in edges:
        if edge.geomType() == "LINE":
            start, end = edge.startPoint(), edge.endPoint()
            mapped = _sketch_profile_faces(
                solid, feature, sketch, transform, [((start.x, start.y), (end.x, end.y))])
            if mapped is None:
                return len(wires), None
            faces.extend(mapped)
            y_values.extend((start.y, end.y))
        elif edge.geomType() == "CIRCLE":
            geometry = _sketch_arc_edge_geometry(edge)
            mapped = (_sketch_arc_step_face(solid, feature, sketch, transform, geometry)
                      if geometry is not None else None)
            if mapped is None:
                return len(wires), None
            faces.append(mapped[0])
            _, ymin, _, ymax = _arc_bounds(*geometry)
            y_values.extend((ymin, ymax))
        else:
            return len(wires), None
    return len(wires), (cq.Compound.makeCompound(faces),
                        (feature["parameters"]["length"], max(y_values) - min(y_values)))


# shortcut: arc profiles other than a two-semicircle capsule use their own STEP face matcher.
def _sketch_capsule_cut_faces(solid, feature, sketch, instance, instances):
    profile = [item for item in sketch.get("entities", []) if not item.get("construction")]
    if (sketch.get("plane") != "XY" or len(profile) != 4
            or sum(item.get("type") == "arc" for item in profile) != 2
            or sum(item.get("type") == "line" for item in profile) != 2):
        return None
    from .sketch_solver import solve_sketch
    report, wires = solve_sketch(sketch, return_wires=True)
    if report["closed_wire_count"] != 1 or len(wires) != 1:
        return None
    edges = wires[0].Edges()
    arcs = [edge for edge in edges if edge.geomType() == "CIRCLE"]
    lines = [edge for edge in edges if edge.geomType() == "LINE"]
    if len(edges) != 4 or len(arcs) != 2 or len(lines) != 2:
        return None
    geometries = [_sketch_arc_edge_geometry(edge) for edge in arcs]
    if any(geometry is None for geometry in geometries):
        return None
    first, second = geometries
    center_delta = (second[0] - first[0], second[1] - first[1])
    center_distance = math.hypot(*center_delta)
    if (center_distance <= 1e-7
            or not math.isclose(first[2], second[2], rel_tol=1e-7, abs_tol=1e-4)
            or any(not math.isclose(abs(geometry[4]), math.pi, rel_tol=1e-7, abs_tol=1e-5)
                   for geometry in geometries)):
        return None
    arc_ends = [(edge.startPoint(), edge.endPoint()) for edge in arcs]
    matched_ends = []
    line_edges = []
    for edge in lines:
        start, end = edge.startPoint(), edge.endPoint()
        arc_ids = []
        for point in (start, end):
            matches = [(arc_index, end_index) for arc_index, ends in enumerate(arc_ends)
                       for end_index, arc_end in enumerate(ends)
                       if math.hypot(point.x - arc_end.x, point.y - arc_end.y) <= 1e-6]
            if len(matches) != 1:
                return None
            arc_ids.append(matches[0][0])
            matched_ends.append(matches[0])
        line_delta = (end.x - start.x, end.y - start.y)
        if (arc_ids[0] == arc_ids[1]
                or not math.isclose(math.hypot(*line_delta), center_distance,
                                    rel_tol=1e-7, abs_tol=1e-4)
                or abs(line_delta[0] * center_delta[1] - line_delta[1] * center_delta[0])
                > 1e-7 * center_distance * math.hypot(*line_delta)):
            return None
        line_edges.append(((start.x, start.y), (end.x, end.y)))
    if len(set(matched_ends)) != 4:
        return None
    transform = _instance_transform(instance, instances)
    if transform is None:
        return None
    arc_faces = [_sketch_arc_step_face(solid, feature, sketch, transform, geometry)
                 for geometry in geometries]
    line_faces = _sketch_profile_faces(solid, feature, sketch, transform, line_edges)
    if any(mapped is None for mapped in arc_faces) or line_faces is None:
        return None
    faces = [mapped[0] for mapped in arc_faces] + line_faces
    origin = sketch.get("origin", [0, 0, 0])
    bounds = [_arc_bounds(*geometry) for geometry in geometries]
    bounds.extend((min(start[0], end[0]), min(start[1], end[1]),
                   max(start[0], end[0]), max(start[1], end[1]))
                  for start, end in line_edges)
    width = max(bound[3] for bound in bounds) - min(bound[1] for bound in bounds)
    return cq.Compound.makeCompound(faces), (feature["parameters"]["length"], width)


def _sketch_distance_points(sketch, constraint):
    if constraint.get("kind") != "distance" or len(constraint.get("entity_ids", [])) != 2:
        return None
    lines = {item["entity_id"]: item for item in sketch.get("entities", [])
             if item.get("type") == "line" and not item.get("construction")}
    first, second = (lines.get(entity_id) for entity_id in constraint["entity_ids"])
    if first is None or second is None or constraint.get("value") is None:
        return None
    points = _sketch_distance_geometry(first["start"], first["end"], second["start"], second["end"], constraint)
    if (points is None
            or not any(math.isclose(points[0][axis], points[1][axis], rel_tol=0, abs_tol=1e-7)
                       for axis in range(2))):
        return None
    return points


def _sketch_distance_geometry(first_start, first_end, second_start, second_end, constraint):
    if constraint.get("value") is None:
        return None
    positions = constraint.get("positions") or (1, 0)
    points = tuple(tuple(start[axis] + positions[index] * (end[axis] - start[axis])
                         for axis in range(2))
                   for index, (start, end) in enumerate(((first_start, first_end),
                                                        (second_start, second_end))))
    return points if math.isclose(math.dist(*points), constraint["value"], rel_tol=1e-7, abs_tol=1e-4) else None


def _sketch_angle_geometry(sketch, constraint):
    if constraint.get("kind") != "angle" or len(constraint.get("entity_ids", [])) != 2:
        return None
    lines = {item["entity_id"]: item for item in sketch.get("entities", [])
             if item.get("type") == "line" and not item.get("construction")}
    first, second = (lines.get(entity_id) for entity_id in constraint["entity_ids"])
    if first is None or second is None or constraint.get("value") is None:
        return None
    return _sketch_angle_geometry_for_segments(
        first["start"], first["end"], second["start"], second["end"], constraint["value"])


def _sketch_angle_geometry_for_segments(first_start, first_end, second_start, second_end, value):
    shared = [(a, b) for a in (first_start, first_end) for b in (second_start, second_end)
              if math.dist(a, b) <= 1e-6]
    if len(shared) != 1:
        return None
    vertex = shared[0][0]
    rays1 = [point for point in (first_start, first_end) if math.dist(point, vertex) > 1e-6]
    rays2 = [point for point in (second_start, second_end) if math.dist(point, vertex) > 1e-6]
    if len(rays1) != 1 or len(rays2) != 1:
        return None
    ray1, ray2 = rays1[0], rays2[0]
    v1 = (first_end[0] - first_start[0], first_end[1] - first_start[1])
    v2 = (second_end[0] - second_start[0], second_end[1] - second_start[1])
    # CadQuery defines its signed angle from the second line direction back to the first.
    directed = math.degrees(math.atan2(v2[0] * v1[1] - v2[1] * v1[0], v1[0] * v2[0] + v1[1] * v2[1]))
    if abs(math.remainder(directed - value, 360)) > 1e-5:
        return None
    r1, r2 = (ray1[0] - vertex[0], ray1[1] - vertex[1]), (ray2[0] - vertex[0], ray2[1] - vertex[1])
    included = abs(math.degrees(math.atan2(r1[0] * r2[1] - r1[1] * r2[0], r1[0] * r2[0] + r1[1] * r2[1])))
    return vertex, ray1, ray2, included


def _sketch_orientation_geometry(sketch, constraint):
    if constraint.get("kind") != "orientation" or len(constraint.get("entity_ids", [])) != 1:
        return None
    lines = [item for item in sketch.get("entities", [])
             if item.get("type") == "line" and not item.get("construction")]
    line = next((item for item in lines if item["entity_id"] == constraint["entity_ids"][0]), None)
    if (len(lines) != 4 or line is None or constraint.get("value") is None
            or abs(constraint["value"]) >= 360 - 1e-8):
        return None
    degrees = math.degrees(math.atan2(line["end"][1] - line["start"][1],
                                      line["end"][0] - line["start"][0]))
    if abs(math.remainder(degrees - constraint["value"], 360)) > 1e-5:
        return None
    return line["start"], line["end"], constraint["value"]


def _sketch_profile_faces(solid, feature, sketch, transform, profile_edges):
    origin = sketch.get("origin", [0, 0, 0])
    z_start = _instance_point(tuple(origin), transform)[2]
    z_end = z_start + (-1 if feature["parameters"].get("reverse") else 1) * feature["parameters"]["length"]
    z0, z1 = min(z_start, z_end), max(z_start, z_end)
    faces = []
    for local_start, local_end in profile_edges:
        start = _instance_point((origin[0] + local_start[0], origin[1] + local_start[1], origin[2]), transform)
        end = _instance_point((origin[0] + local_end[0], origin[1] + local_end[1], origin[2]), transform)
        dx, dy = end[0] - start[0], end[1] - start[1]
        edge_length = math.hypot(dx, dy)
        if edge_length <= 1e-7:
            return None
        normal = (dy / edge_length, -dx / edge_length)
        expected = (min(start[0], end[0]), min(start[1], end[1]), z0,
                    max(start[0], end[0]), max(start[1], end[1]), z1)
        matches = []
        for face in solid.Faces():
            if face.geomType() != "PLANE":
                continue
            try:
                actual_normal = face.normalAt().toTuple()
            except Exception:
                continue
            if abs(abs(actual_normal[0] * normal[0] + actual_normal[1] * normal[1]) - 1) > 1e-7:
                continue
            box = face.BoundingBox()
            actual = (box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax)
            if (all(math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-4)
                    for a, b in zip(actual, expected))
                    and math.isclose(face.Area(), edge_length * feature["parameters"]["length"],
                                     rel_tol=1e-7, abs_tol=1e-4)):
                matches.append(face)
        if len(matches) != 1:
            return None
        faces.append(matches[0])
    return faces


def _sketch_rectangle_faces(solid, feature, sketch, instance, instances):
    if sketch.get("plane") != "XY":
        return None
    profile = [item for item in sketch.get("entities", []) if not item.get("construction")]
    if len(profile) != 4 or any(item.get("type") != "line" for item in profile):
        return None
    lines = {item["entity_id"]: item for item in profile}
    for constraint in sketch.get("constraints", []):
        line = lines.get(constraint.get("entity_ids", [None])[0])
        if constraint.get("kind") == "length":
            if (line is None or constraint.get("value") is None
                    or not math.isclose(math.hypot(line["end"][0] - line["start"][0],
                                                   line["end"][1] - line["start"][1]),
                                        constraint["value"], rel_tol=1e-7, abs_tol=1e-4)):
                return None
        elif constraint.get("kind") == "distance":
            if _sketch_distance_points(sketch, constraint) is None:
                return None
        elif constraint.get("kind") == "angle":
            if _sketch_angle_geometry(sketch, constraint) is None:
                return None
        elif constraint.get("kind") == "orientation":
            if _sketch_orientation_geometry(sketch, constraint) is None:
                return None
        else:
            return None
    x_values = sorted(point[0] for item in profile for point in (item["start"], item["end"]))
    y_values = sorted(point[1] for item in profile for point in (item["start"], item["end"]))
    xs, ys = [], []
    for value in x_values:
        if not xs or not math.isclose(value, xs[-1], rel_tol=0, abs_tol=1e-7):
            xs.append(value)
    for value in y_values:
        if not ys or not math.isclose(value, ys[-1], rel_tol=0, abs_tol=1e-7):
            ys.append(value)
    if len(xs) != 2 or len(ys) != 2:
        return None
    corners = {(x, y) for x in xs for y in ys}

    def corner(point):
        matches = [value for value in corners
                   if math.isclose(point[0], value[0], rel_tol=0, abs_tol=1e-7)
                   and math.isclose(point[1], value[1], rel_tol=0, abs_tol=1e-7)]
        return matches[0] if len(matches) == 1 else None

    actual_edges = []
    for item in profile:
        start, end = corner(item["start"]), corner(item["end"])
        if start is None or end is None or (start[0] != end[0] and start[1] != end[1]):
            return None
        actual_edges.append(frozenset((start, end)))
    expected_edges = {
        frozenset(((xs[0], ys[0]), (xs[1], ys[0]))),
        frozenset(((xs[1], ys[0]), (xs[1], ys[1]))),
        frozenset(((xs[1], ys[1]), (xs[0], ys[1]))),
        frozenset(((xs[0], ys[1]), (xs[0], ys[0]))),
    }
    if len(set(actual_edges)) != 4 or set(actual_edges) != expected_edges:
        return None
    transform = _instance_transform(instance, instances)
    if transform is None:
        return None
    return _sketch_profile_faces(
        solid, feature, sketch, transform,
        ((line["start"], line["end"]) for line in profile))


# shortcut: arc profiles keep their own face matcher until constrained curved edges are supported.
def _sketch_polygon_faces(solid, feature, sketch, instance, instances):
    profile = [item for item in sketch.get("entities", []) if not item.get("construction")]
    if (sketch.get("plane") != "XY" or not profile
            or any(item.get("type") != "line" for item in profile)):
        return None
    from .sketch_solver import solve_sketch
    report, wires, entity_edges = solve_sketch(sketch, return_entity_edges=True)
    if not wires or report["closed_wire_count"] != len(wires):
        return None
    edges = _sketch_wire_edges(profile, entity_edges, wires)
    if edges is None or any(edge.geomType() != "LINE" for edge in edges):
        return None
    transform = _instance_transform(instance, instances)
    if transform is None:
        return None
    profile_edges = [((edge.startPoint().x, edge.startPoint().y),
                      (edge.endPoint().x, edge.endPoint().y)) for edge in edges]
    faces = _sketch_profile_faces(solid, feature, sketch, transform, profile_edges)
    y_values = [point[1] for edge in profile_edges for point in edge]
    return (faces, max(y_values) - min(y_values)) if faces is not None else None


def _sketch_tilted_multiwire_line_face(solid, feature, sketch, instance, instances, edge):
    # shortcut: tilted targets need one exact four-vertex STEP wall; extend if Boolean cuts merge coplanar walls.
    transform = _instance_location(instance, instances)
    if transform is None or edge.geomType() != "LINE":
        return None
    origin = sketch.get("origin", [0, 0, 0])
    start, end = edge.startPoint(), edge.endPoint()
    signed_length = (-1 if feature["parameters"].get("reverse") else 1) * feature["parameters"]["length"]
    transformation = transform.wrapped.Transformation()

    def world_point(point):
        transformed = gp_Pnt(*point)
        transformed.Transform(transformation)
        return transformed.X(), transformed.Y(), transformed.Z()

    local_points = ((origin[0] + start.x, origin[1] + start.y, origin[2]),
                    (origin[0] + end.x, origin[1] + end.y, origin[2]))
    transformed_points = [world_point(point) for point in local_points]
    end_points = [world_point((point[0], point[1], point[2] + signed_length))
                  for point in local_points]
    expected_vertices = (*transformed_points, *end_points)
    normal = gp_Vec(end.y - start.y, start.x - end.x, 0)
    normal.Transform(transformation)
    normal_length = math.hypot(normal.X(), normal.Y(), normal.Z())
    direction = (normal.X() / normal_length, normal.Y() / normal_length, normal.Z() / normal_length)
    expected_area = edge.Length() * abs(signed_length)
    matches = []
    for face in solid.Faces():
        if face.geomType() != "PLANE" or not math.isclose(face.Area(), expected_area,
                                                            rel_tol=1e-7, abs_tol=1e-4):
            continue
        try:
            normal_actual = face.normalAt().toTuple()
            if abs(abs(sum(a * b for a, b in zip(direction, normal_actual))) - 1) > 1e-7:
                continue
        except Exception:
            continue
        vertices = [vertex.Center().toTuple() for vertex in face.Vertices()]
        if (len(vertices) == 4
                and all(sum(math.dist(point, vertex) <= 1e-4 for vertex in vertices) == 1
                        for point in expected_vertices)):
            matches.append(face)
    if len(matches) != 1:
        return None
    depth_axis = gp_Vec(0, 0, 1)
    edge_axis = gp_Vec(end.x - start.x, end.y - start.y, 0)
    depth_axis.Transform(transformation)
    edge_axis.Transform(transformation)
    depth_vector = tuple(value / depth_axis.Magnitude() for value in depth_axis.Coord())
    edge_vector = tuple(value / edge_axis.Magnitude() for value in edge_axis.Coord())
    points = [(sum(a * b for a, b in zip(vertex, depth_vector)),
               sum(a * b for a, b in zip(vertex, edge_vector)))
              for vertex in (vertex.Center().toTuple() for vertex in matches[0].Vertices())]
    center = (sum(point[0] for point in points) / len(points),
              sum(point[1] for point in points) / len(points))
    points.sort(key=lambda point: math.atan2(point[1] - center[1], point[0] - center[0]))
    return (matches[0], (abs(signed_length), edge.Length()), direction,
            [[*points, points[0]]])


def _sketch_wire_edges(profile, entity_edges, wires):
    if not wires or any(not wire.IsClosed() for wire in wires):
        return None
    wire_edges = [edge for wire in wires for edge in wire.Edges()]
    if len(wire_edges) != len(profile):
        return None
    matched = []
    for item in profile:
        edge = entity_edges.get(item["entity_id"])
        if edge is None:
            return None
        start = (edge.startPoint().x, edge.startPoint().y)
        end = (edge.endPoint().x, edge.endPoint().y)
        matches = [candidate for candidate in wire_edges
                   if candidate.geomType() == edge.geomType()
                   and (math.dist((candidate.startPoint().x, candidate.startPoint().y), start) <= 1e-6
                        and math.dist((candidate.endPoint().x, candidate.endPoint().y), end) <= 1e-6
                        or math.dist((candidate.startPoint().x, candidate.startPoint().y), end) <= 1e-6
                        and math.dist((candidate.endPoint().x, candidate.endPoint().y), start) <= 1e-6)]
        if len(matches) != 1:
            return None
        matched.append(matches[0])
    return matched


def _sketch_polygon_distance_faces(solid, feature, sketch, instance, instances, constraint):
    profile = [item for item in sketch.get("entities", []) if not item.get("construction")]
    lines = {item["entity_id"]: item for item in profile if item.get("type") == "line"}
    entity_ids = constraint.get("entity_ids", [])
    if (sketch.get("plane") != "XY" or not lines
            or constraint.get("kind") != "distance" or len(entity_ids) != 2
            or any(entity_id not in lines for entity_id in entity_ids)):
        return None
    from .sketch_solver import solve_sketch
    report, wires, entity_edges = solve_sketch(sketch, return_entity_edges=True)
    if not wires or report["closed_wire_count"] != len(wires) or _sketch_wire_edges(profile, entity_edges, wires) is None:
        return None
    first, second = (entity_edges[entity_id] for entity_id in entity_ids)
    if first.geomType() != "LINE" or second.geomType() != "LINE":
        return None
    points = _sketch_distance_geometry(
        (first.startPoint().x, first.startPoint().y), (first.endPoint().x, first.endPoint().y),
        (second.startPoint().x, second.startPoint().y), (second.endPoint().x, second.endPoint().y),
        constraint)
    if points is None:
        return None
    transform = _instance_transform(instance, instances)
    if transform is None:
        return None
    profile_edges = [((edge.startPoint().x, edge.startPoint().y),
                      (edge.endPoint().x, edge.endPoint().y)) for edge in (first, second)]
    faces = _sketch_profile_faces(solid, feature, sketch, transform, profile_edges)
    if faces is None:
        return None
    origin = sketch.get("origin", [0, 0, 0])
    constraint_points = tuple(_instance_point((origin[0] + x, origin[1] + y, origin[2]), transform)[:2]
                              for x, y in points)
    world_points = [_instance_point((origin[0] + value, origin[1] + other, origin[2]), transform)
                    for start, end in profile_edges for value, other in (start, end)]
    xs, ys = [point[0] for point in world_points], [point[1] for point in world_points]
    return cq.Compound.makeCompound(faces), constraint_points, (max(xs) - min(xs), max(ys) - min(ys))


def _sketch_polygon_orientation_faces(solid, feature, sketch, instance, instances, constraint):
    profile = [item for item in sketch.get("entities", []) if not item.get("construction")]
    lines = {item["entity_id"]: item for item in profile if item.get("type") == "line"}
    entity_ids = constraint.get("entity_ids", [])
    if (sketch.get("plane") != "XY" or not lines
            or constraint.get("kind") != "orientation" or len(entity_ids) != 1
            or entity_ids[0] not in lines or constraint.get("value") is None):
        return None
    from .sketch_solver import solve_sketch
    report, wires, entity_edges = solve_sketch(sketch, return_entity_edges=True)
    if not wires or report["closed_wire_count"] != len(wires):
        return None
    if _sketch_wire_edges(profile, entity_edges, wires) is None:
        return None
    edge = entity_edges[entity_ids[0]]
    if edge.geomType() != "LINE":
        return None
    start = (edge.startPoint().x, edge.startPoint().y)
    end = (edge.endPoint().x, edge.endPoint().y)
    degrees = math.degrees(math.atan2(end[1] - start[1], end[0] - start[0]))
    if abs(math.remainder(degrees - constraint["value"], 360)) > 1e-5:
        return None
    transform = _instance_transform(instance, instances)
    if transform is None:
        return None
    line_profiles = [item for item in profile if item.get("type") == "line"]
    if len(wires) > 1:
        mapped = _sketch_multiwire_cut_faces(
            solid, feature, sketch, instance, instances, (report, wires, entity_edges))
        if mapped is None or mapped[1] is None:
            return None
        subshape = mapped[1][0]
        origin = sketch.get("origin", [0, 0, 0])
        xs, ys = [], []
        for item in profile:
            edge = entity_edges[item["entity_id"]]
            if edge.geomType() == "LINE":
                points = [_instance_point((origin[0] + point.x, origin[1] + point.y, origin[2]), transform)
                          for point in (edge.startPoint(), edge.endPoint())]
                xs.extend(point[0] for point in points)
                ys.extend(point[1] for point in points)
            elif edge.geomType() == "CIRCLE":
                geometry = _sketch_arc_edge_geometry(edge)
                if geometry is None:
                    return None
                cx, cy, radius, arc_start, sweep = geometry
                cx, cy, _ = _instance_point((origin[0] + cx, origin[1] + cy, origin[2]), transform)
                bounds = _arc_bounds(cx, cy, radius, arc_start + transform[0], sweep)
                xs.extend((bounds[0], bounds[2]))
                ys.extend((bounds[1], bounds[3]))
        if not xs or not ys:
            return None
        model_size = (max(xs) - min(xs), max(ys) - min(ys))
    else:
        line_edges = [entity_edges[item["entity_id"]] for item in line_profiles]
        profile_edges = [((item.startPoint().x, item.startPoint().y),
                          (item.endPoint().x, item.endPoint().y)) for item in line_edges]
        faces = _sketch_profile_faces(solid, feature, sketch, transform, profile_edges)
        if faces is None:
            return None
        if (max(point[0] for edge in profile_edges for point in edge)
                - min(point[0] for edge in profile_edges for point in edge) <= 1e-7
                or max(point[1] for edge in profile_edges for point in edge)
                - min(point[1] for edge in profile_edges for point in edge) <= 1e-7):
            return None
        subshape = cq.Compound.makeCompound(faces)
        origin = sketch.get("origin", [0, 0, 0])
        world_points = [_instance_point((origin[0] + value, origin[1] + other, origin[2]), transform)
                        for first, last in profile_edges for value, other in (first, last)]
        xs, ys = [point[0] for point in world_points], [point[1] for point in world_points]
        model_size = (max(xs) - min(xs), max(ys) - min(ys))
    origin = sketch.get("origin", [0, 0, 0])
    return subshape, (start, end, constraint["value"]), model_size


def _sketch_polygon_line_face(solid, feature, sketch, instance, instances, constraint):
    profile = [item for item in sketch.get("entities", []) if not item.get("construction")]
    entity_id = constraint.get("entity_ids", [None])[0]
    target_length = constraint.get("value")
    if (sketch.get("plane") != "XY" or constraint.get("kind") != "length"
            or target_length is None or not any(item.get("entity_id") == entity_id
                                                 and item.get("type") == "line" for item in profile)):
        return None
    from .sketch_solver import solve_sketch
    report, wires, entity_edges = solve_sketch(sketch, return_entity_edges=True)
    if not wires or report["closed_wire_count"] != len(wires) or _sketch_wire_edges(profile, entity_edges, wires) is None:
        return None
    edge = entity_edges[entity_id]
    if edge.geomType() != "LINE":
        return None
    transform = _instance_transform(instance, instances)
    if transform is None:
        return (_sketch_tilted_multiwire_line_face(solid, feature, sketch, instance, instances, edge)
                if len(wires) > 1 else None)
    profile_edges = [((edge.startPoint().x, edge.startPoint().y),
                      (edge.endPoint().x, edge.endPoint().y))]
    faces = _sketch_profile_faces(solid, feature, sketch, transform, profile_edges)
    if faces is None:
        return None
    if not math.isclose(edge.Length(), target_length, rel_tol=1e-7, abs_tol=1e-4):
        return None
    face = faces[0]
    projection_edge = edge
    dx = projection_edge.endPoint().x - projection_edge.startPoint().x
    dy = projection_edge.endPoint().y - projection_edge.startPoint().y
    length = math.hypot(dx, dy)
    direction = (dy / length, -dx / length, 0)
    return face, (feature["parameters"]["length"], edge.Length()), direction, None


def _step_faces_share_sketch_vertex(first, second, point, z_start, z_end):
    def matching_z(face):
        values = []
        for vertex in face.Vertices():
            center = vertex.Center()
            if math.dist((center.x, center.y), point) <= 1e-4 and not any(
                    math.isclose(center.z, value, rel_tol=0, abs_tol=1e-4) for value in values):
                values.append(center.z)
        return sorted(values)

    first_z, second_z = matching_z(first), matching_z(second)
    expected = sorted((z_start, z_end))
    return (len(first_z) == len(second_z) == 2
            and all(math.isclose(actual, target, rel_tol=0, abs_tol=1e-4)
                    for values in (first_z, second_z) for actual, target in zip(values, expected)))


# shortcut: angle annotations cover straight polygon edges only; extend when curved sketch projections are supported.
def _sketch_polygon_angle_faces(solid, feature, sketch, instance, instances, constraint):
    profile = [item for item in sketch.get("entities", []) if not item.get("construction")]
    lines = {item["entity_id"]: item for item in profile if item.get("type") == "line"}
    entity_ids = constraint.get("entity_ids", [])
    if (sketch.get("plane") != "XY" or len(lines) < 2
            or constraint.get("kind") != "angle" or len(entity_ids) != 2
            or any(entity_id not in lines for entity_id in entity_ids) or constraint.get("value") is None):
        return None
    from .sketch_solver import solve_sketch
    report, wires, entity_edges = solve_sketch(sketch, return_entity_edges=True)
    if not wires or report["closed_wire_count"] != len(wires) or _sketch_wire_edges(profile, entity_edges, wires) is None:
        return None
    first, second = (entity_edges[entity_id] for entity_id in entity_ids)
    if first.geomType() != "LINE" or second.geomType() != "LINE":
        return None
    angle_geometry = _sketch_angle_geometry_for_segments(
        (first.startPoint().x, first.startPoint().y), (first.endPoint().x, first.endPoint().y),
        (second.startPoint().x, second.startPoint().y), (second.endPoint().x, second.endPoint().y),
        constraint["value"])
    if angle_geometry is None:
        return None
    transform = _instance_transform(instance, instances)
    if transform is None:
        return None
    profile_edges = [((edge.startPoint().x, edge.startPoint().y),
                      (edge.endPoint().x, edge.endPoint().y)) for edge in (first, second)]
    faces = _sketch_profile_faces(solid, feature, sketch, transform, profile_edges)
    if faces is None:
        return None
    origin = sketch.get("origin", [0, 0, 0])
    world_angle = tuple(_instance_point((origin[0] + point[0], origin[1] + point[1], origin[2]), transform)
                        for point in angle_geometry[:3])
    z_start = _instance_point(tuple(origin), transform)[2]
    z_end = z_start + (-1 if feature["parameters"].get("reverse") else 1) * feature["parameters"]["length"]
    face_by_id = dict(zip(entity_ids, faces))
    if not _step_faces_share_sketch_vertex(face_by_id[entity_ids[0]], face_by_id[entity_ids[1]],
                                           world_angle[0][:2], z_start, z_end):
        return None
    angle_geometry = tuple(point[:2] for point in world_angle) + (angle_geometry[3],)
    world_points = [_instance_point((origin[0] + value, origin[1] + other, origin[2]), transform)
                    for start, end in profile_edges for value, other in (start, end)]
    xs, ys = [point[0] for point in world_points], [point[1] for point in world_points]
    return cq.Compound.makeCompound(faces), angle_geometry, (max(xs) - min(xs), max(ys) - min(ys))


def _sketch_profile_signature(sketch):
    profile = [item for item in sketch.get("entities", []) if not item.get("construction")]
    if (sketch.get("plane") != "XY" or not profile
            or any(item.get("type") not in ("line", "arc", "circle") for item in profile)):
        return None
    from .sketch_solver import solve_sketch
    report, wires = solve_sketch(sketch, return_wires=True)
    if not wires or report["closed_wire_count"] != len(wires):
        return None
    origin = sketch.get("origin", [0, 0, 0])
    signatures = []
    for wire in wires:
        edges = []
        for edge in wire.Edges():
            if edge.geomType() == "LINE":
                points = (edge.startPoint(), edge.endPoint())
                endpoints = tuple(sorted(tuple(round(value, 7) for value in
                                               (origin[0] + point.x, origin[1] + point.y, origin[2]))
                                             for point in points))
                edges.append(("line", endpoints))
            elif edge.geomType() == "CIRCLE":
                geometry = _sketch_arc_edge_geometry(edge)
                if geometry is None:
                    return None
                cx, cy, radius, _, _ = geometry
                point_signature = lambda point: tuple(round(value, 7) for value in
                                                       (origin[0] + point.x, origin[1] + point.y, origin[2]))
                endpoints = tuple(sorted(point_signature(point) for point in
                                         (edge.startPoint(), edge.endPoint())))
                edges.append(("arc", endpoints, point_signature(edge.positionAt(0.5)),
                              tuple(round(value, 7) for value
                                    in (origin[0] + cx, origin[1] + cy, origin[2], radius))))
            else:
                return None
        signatures.append(tuple(sorted(edges)))
    return tuple(sorted(signatures)) if sum(map(len, signatures)) == len(profile) else None


def _duplicate_profile_feature(features, sketches, feature):
    parameters = feature.get("parameters") or {}
    sketch = sketches.get(parameters.get("sketch_id"))
    signature = _sketch_profile_signature(sketch) if sketch else None
    if signature is None:
        return False
    for item in features:
        other = item.get("parameters") or {}
        if (item["feature_id"] != feature["feature_id"] and item.get("type") in ("cut", "hole")
                and item.get("target_definition_id") == feature.get("target_definition_id")
                and other.get("length") == parameters.get("length")
                and other.get("reverse", False) == parameters.get("reverse", False)):
            other_signature = _sketch_profile_signature(sketches.get(other.get("sketch_id")))
            if other_signature is not None and set(signature) & set(other_signature):
                return True
    return False


def _duplicate_feature(features, feature, parameter_names):
    parameters = feature.get("parameters") or {}
    return any(item["feature_id"] != feature["feature_id"]
               and item.get("type") == feature.get("type")
               and item.get("target_definition_id") == feature.get("target_definition_id")
               and all((item.get("parameters") or {}).get(key) == parameters.get(key)
                       for key in parameter_names) for item in features)


def _instance_transform(instance, instances):
    chain, seen = [], set()
    while instance is not None:
        instance_id = instance.get("instance_id")
        if instance_id is not None:
            if instance_id in seen:
                return None
            seen.add(instance_id)
        pose = instance.get("pose") or {}
        quaternion = pose.get("rotation_xyzw", [0, 0, 0, 1])
        if (any(abs(quaternion[index]) > 1e-8 for index in (0, 1))
                or not math.isclose(sum(value * value for value in quaternion), 1, rel_tol=0, abs_tol=1e-8)):
            return None
        angle = 2 * math.atan2(quaternion[2], quaternion[3])
        chain.append((pose.get("translation_mm", [0, 0, 0]), angle))
        parent_id = instance.get("parent_instance_id")
        if parent_id is not None and parent_id not in instances:
            return None
        instance = instances.get(parent_id)

    angle, translation = 0, [0, 0, 0]
    for local_translation, local_angle in reversed(chain):
        cosine, sine = math.cos(angle), math.sin(angle)
        translation[0] += cosine * local_translation[0] - sine * local_translation[1]
        translation[1] += sine * local_translation[0] + cosine * local_translation[1]
        translation[2] += local_translation[2]
        angle += local_angle
    return angle, *translation


def _instance_location(instance, instances):
    chain, seen = [], set()
    while instance is not None:
        instance_id = instance.get("instance_id")
        if instance_id is not None:
            if instance_id in seen:
                return None
            seen.add(instance_id)
        pose = instance.get("pose") or {}
        quaternion = pose.get("rotation_xyzw", [0, 0, 0, 1])
        if len(quaternion) != 4 or not math.isclose(math.hypot(*quaternion), 1, rel_tol=0, abs_tol=1e-8):
            return None
        chain.append(pose)
        parent_id = instance.get("parent_instance_id")
        if parent_id is not None and parent_id not in instances:
            return None
        instance = instances.get(parent_id)

    from .cad import _pose_location
    transform = cq.Location()
    for pose in reversed(chain):
        transform = transform * _pose_location(pose)
    return transform


def _instance_point(point, transform):
    angle, tx, ty, tz = transform
    cosine, sine = math.cos(angle), math.sin(angle)
    return (cosine * point[0] - sine * point[1] + tx,
            sine * point[0] + cosine * point[1] + ty,
            point[2] + tz)


def _sketch_rectangle_world_points(sketch, transform):
    origin = sketch.get("origin", [0, 0, 0])
    return [_instance_point((origin[0] + point[0], origin[1] + point[1], origin[2]), transform)[:2]
            for item in sketch.get("entities", [])
            if item.get("type") == "line" and not item.get("construction")
            for point in (item["start"], item["end"])]


def _step_dimension_annotations(project, step_shape):
    """Map supported parameters only when they resolve to a unique same-revision STEP shape."""
    features = {item["feature_id"]: item for item in project.get("features", [])}
    instances = {item["instance_id"]: item for item in project.get("instances", [])}
    definitions = {item["definition_id"]: item for item in project.get("part_definitions", [])}
    sketches = {item["sketch_id"]: item for item in project.get("sketches", [])}
    parts = (project.get("geometry") or {}).get("parts", [])
    solids = step_shape.Solids()
    pages, statuses = [], {}
    for annotation in project.get("drawing_annotations", []):
        projection_annotation = annotation
        sketch_constraint = None
        if annotation.get("feature_id"):
            feature = features.get(annotation["feature_id"], {})
            parameter = annotation["parameter"]
            value = feature.get("parameters", {}).get(parameter)
        else:
            sketch = sketches.get(annotation.get("sketch_id"))
            sketch_constraint = next((item for item in sketch.get("constraints", [])
                                      if item["constraint_id"] == annotation.get("constraint_id")), None) if sketch else None
            consumers = [item for item in features.values() if item.get("type") in ("cut", "hole")
                         and item.get("parameters", {}).get("sketch_id") == annotation.get("sketch_id")]
            if sketch is None or sketch_constraint is None or len(consumers) != 1:
                statuses[annotation["annotation_id"]] = "仅参数索引：草图约束没有唯一的当前切削实体"
                continue
            feature = consumers[0]
            parameter = (sketch_constraint.get("kind") if sketch_constraint.get("kind")
                         in ("radius", "distance", "angle", "arc_angle", "orientation") else "length")
            value = sketch_constraint.get("value")
            projection_annotation = {**annotation, "feature_id": feature["feature_id"],
                                     "parameter": parameter, "sketch_constraint": sketch_constraint,
                                     "sketch_name": sketch["name"]}
        is_overall = (feature.get("target_definition_id") is None
                      and parameter in _STEP_SPAN_PARAMETERS.get(feature.get("type"), set()))
        is_pocket = (feature.get("type") == "pocket" and parameter in ("length", "width")
                     and (definitions.get(feature.get("target_definition_id"), {}).get("manufacturing") or {}).get("process") == "cnc")
        is_pocket_radius = (feature.get("type") == "pocket" and parameter == "corner_radius"
                            and (definitions.get(feature.get("target_definition_id"), {}).get("manufacturing") or {}).get("process") == "cnc")
        is_counterbore = (feature.get("type") == "counterbore"
                          and parameter in ("hole_diameter", "depth", "counterbore_diameter", "counterbore_depth")
                          and (definitions.get(feature.get("target_definition_id"), {}).get("manufacturing") or {}).get("process") == "cnc")
        is_sketch_cut = (feature.get("type") in ("cut", "hole")
                         and (parameter == "length" or sketch_constraint is not None
                              and parameter in ("radius", "distance", "angle", "arc_angle", "orientation"))
                         and (definitions.get(feature.get("target_definition_id"), {}).get("manufacturing") or {}).get("process") == "cnc")
        is_sketch_angle = (sketch_constraint is not None and parameter in ("angle", "arc_angle", "orientation")
                           and feature.get("type") == "cut" and is_sketch_cut)
        reason = "仅参数索引：当前没有该参数的 STEP 尺寸映射"
        candidates = []
        if ((annotation.get("kind") == "linear" and (is_overall or is_pocket or is_pocket_radius or is_counterbore or is_sketch_cut))
                or (annotation.get("kind") == "angular" and is_sketch_angle)):
            owner_parts = [part for part in parts if feature["feature_id"] in part.get("feature_ids", [])
                           and part.get("kind") in ("manufactured", "purchased")
                           and (not (is_pocket or is_pocket_radius or is_counterbore or is_sketch_cut)
                                or instances.get(part.get("part_id"), {}).get("definition_id")
                                == feature.get("target_definition_id"))]
            if owner_parts:
                staged = []
                for part in owner_parts:
                    instance = instances.get(part.get("part_id"), {})
                    transform = _instance_transform(instance, instances)
                    if transform is None:
                        sketch = sketches.get(feature.get("parameters", {}).get("sketch_id"))
                        profile = [item for item in sketch.get("entities", []) if not item.get("construction")] if sketch else []
                        target = next((item for item in profile
                                       if sketch_constraint is not None
                                       and item.get("entity_id") in sketch_constraint.get("entity_ids", [])), None)
                        tilted_circle = (sketch_constraint is not None
                                         and sketch_constraint.get("kind") == "radius"
                                         and target is not None and target.get("type") == "circle")
                        tilted_line = (sketch_constraint is not None
                                       and sketch_constraint.get("kind") == "length"
                                       and parameter == "length"
                                       and target is not None and target.get("type") == "line")
                        if not (is_sketch_cut and feature.get("type") == "cut" and sketch is not None
                                and sketch.get("plane") == "XY" and len(profile) > 1
                                and (tilted_circle or tilted_line)):
                            reason = "仅参数索引：实例姿态不是可映射的纯 Z 轴旋转"
                            break
                    if (transform is not None
                            and abs(math.remainder(transform[0], 2 * math.pi)) > 1e-8
                            and not (is_pocket or is_pocket_radius or is_counterbore or is_sketch_cut)):
                        reason = "仅参数索引：旋转实例上的该尺寸类型没有 STEP 映射"
                        break
                    matches = [(index, solid) for index, solid in enumerate(solids)
                               if _step_solid_matches_part(solid, part)]
                    if len(matches) != 1:
                        reason = "仅参数索引：STEP 子形状匹配不唯一"
                        break
                    solid_index, solid = matches[0]
                    if any(item[0] == solid_index for item in staged):
                        reason = "仅参数索引：多个实例映射到同一 STEP 子形状"
                        break
                    bbox = part["bbox"]
                    spans = [bbox["max"][axis] - bbox["min"][axis] for axis in range(3)]
                    subshape = solid
                    subshape_kind = None
                    radius_geometry = None
                    circle_projection_direction = None
                    projected_paths = None
                    local_bbox = part.get("local_bbox") if is_pocket or is_pocket_radius or is_counterbore else None
                    if (is_pocket or is_pocket_radius or is_counterbore) and local_bbox is None:
                        reason = "仅参数索引：同版 STEP 零件没有局部加工边界"
                        break
                    if is_pocket:
                        parameters = feature["parameters"]
                        if _duplicate_feature(features.values(), feature,
                                              ("x", "y", "length", "width", "depth", "corner_radius")):
                            reason = "仅参数索引：多个腔槽特征对应同一 STEP 底面"
                            break
                        expected, constraint_points = _pocket_bottom_geometry(
                            local_bbox, parameters, transform, parameter)
                        subshape = _pocket_bottom_face(solid, expected, parameters)
                        if subshape is None:
                            reason = "仅参数索引：腔槽底面不能唯一映射到 STEP 平面"
                            break
                        axis = 0 if parameter == "length" else 1
                        direction, view_name = (0, 0, 1), "俯视 / XY 腔槽底面"
                        model_size = (expected[3] - expected[0], expected[4] - expected[1])
                    elif is_pocket_radius:
                        parameters = feature["parameters"]
                        if _duplicate_feature(features.values(), feature,
                                              ("x", "y", "length", "width", "depth", "corner_radius")):
                            reason = "仅参数索引：多个腔槽特征对应同一 STEP 圆角侧壁"
                            break
                        mapped = _pocket_corner_faces(solid, local_bbox, parameters, transform)
                        if mapped is None:
                            reason = "仅参数索引：腔槽圆角不能唯一映射到 STEP 圆柱侧壁"
                            break
                        subshape, radius_geometry = mapped
                        box = subshape.BoundingBox()
                        model_size = (box.xlen, box.ylen)
                        axis, direction = 0, (0, 0, 1)
                        subshape_kind = "pocket-corner-radius"
                        view_name = "俯视 / XY 腔槽圆角"
                    elif is_counterbore:
                        parameters = feature["parameters"]
                        if _duplicate_feature(features.values(), feature, (
                                "x", "y", "hole_diameter", "depth", "counterbore_diameter", "counterbore_depth")):
                            reason = "仅参数索引：多个沉孔特征对应同一 STEP 圆柱面"
                            break
                        if parameter == "depth":
                            faces = [_counterbore_cylinder_face(
                                solid, local_bbox, parameters, "hole_diameter", transform)]
                            counterbore_face = _counterbore_cylinder_face(
                                solid, local_bbox, parameters, "counterbore_diameter", transform)
                            if counterbore_face is not None:
                                faces.append(counterbore_face)
                            faces = [face for face in faces if face is not None]
                            subshape = cq.Compound.makeCompound(faces) if faces else None
                        else:
                            subshape = _counterbore_cylinder_face(
                                solid, local_bbox, parameters, parameter, transform)
                        if subshape is None:
                            reason = "仅参数索引：沉孔圆柱面不能唯一映射到 STEP 圆柱"
                            break
                        counterbore = parameter in ("counterbore_diameter", "counterbore_depth")
                        diameter = (parameters["counterbore_diameter"] if counterbore
                                    else parameters["hole_diameter"])
                        axial_length = (parameters["depth"] if parameter == "depth" else
                                        parameters["counterbore_depth"] if counterbore else
                                        parameters["depth"] - parameters["counterbore_depth"])
                        if parameter == "depth" and parameters["counterbore_diameter"] > 0:
                            diameter = parameters["counterbore_diameter"]
                        axis = 0 if parameter in ("counterbore_depth", "depth") else 1
                        direction, view_name = (1, 0, 0), "侧视 / YZ 圆柱壁"
                        model_size = (axial_length, diameter)
                    elif is_sketch_cut:
                        sketch = sketches.get(feature["parameters"]["sketch_id"])
                        if sketch is None:
                            reason = "仅参数索引：圆孔特征引用的草图不存在"
                            break
                        if _duplicate_feature(features.values(), feature, ("sketch_id", "length", "reverse")):
                            reason = "仅参数索引：多个切削特征对应相同 STEP 局部面"
                            break
                        if sketch_constraint is not None:
                            if sketch_constraint.get("kind") == "length":
                                faces = _sketch_rectangle_faces(solid, feature, sketch,
                                                                instances.get(part.get("part_id"), {}), instances)
                                entity = next((item for item in sketch["entities"]
                                               if item["entity_id"] == sketch_constraint["entity_ids"][0]), None)
                                if faces is not None and entity is not None and entity.get("type") == "line":
                                    subshape = cq.Compound.makeCompound(faces)
                                    transform = _instance_transform(instances.get(part.get("part_id"), {}), instances)
                                    world_points = _sketch_rectangle_world_points(sketch, transform)
                                    xs_profile, ys_profile = [point[0] for point in world_points], [point[1] for point in world_points]
                                    model_size = (max(xs_profile) - min(xs_profile),
                                                  max(ys_profile) - min(ys_profile))
                                    origin = sketch.get("origin", [0, 0, 0])
                                    line_start = _instance_point((origin[0] + entity["start"][0],
                                                                  origin[1] + entity["start"][1], origin[2]), transform)
                                    line_end = _instance_point((origin[0] + entity["end"][0],
                                                                origin[1] + entity["end"][1], origin[2]), transform)
                                    if (abs(line_start[0] - line_end[0]) > 1e-7
                                            and abs(line_start[1] - line_end[1]) > 1e-7):
                                        constraint_points = (line_start[:2], line_end[:2])
                                        subshape_kind = "sketch-rect-length"
                                        axis = 0
                                    else:
                                        axis = 0 if abs(line_start[1] - line_end[1]) <= 1e-7 else 1
                                        subshape_kind = "sketch-rect-profile"
                                    direction, view_name = (0, 0, 1), "俯视 / XY 草图尺寸约束"
                                else:
                                    if _duplicate_profile_feature(features.values(), sketches, feature):
                                        reason = "仅参数索引：不同草图引用同一 STEP 多边形侧壁"
                                        break
                                    mapped = _sketch_polygon_line_face(
                                        solid, feature, sketch, instances.get(part.get("part_id"), {}),
                                        instances, sketch_constraint)
                                    if mapped is None:
                                        reason = "仅参数索引：多边形边长不能唯一映射到 STEP 直壁"
                                        break
                                    subshape, model_size, direction, projected_paths = mapped
                                    axis = 0
                                    subshape_kind = "sketch-polygon-line-length"
                                    view_name = ("倾斜侧视 / STEP 多边形直壁长度" if transform is None
                                                 else "侧视 / STEP 多边形直壁长度")
                            elif sketch_constraint.get("kind") == "radius":
                                entity = next((item for item in sketch["entities"]
                                               if item["entity_id"] == sketch_constraint["entity_ids"][0]), None)
                                if entity is not None and entity.get("type") == "circle":
                                    profile = [item for item in sketch["entities"] if not item.get("construction")]
                                    if len(profile) == 1:
                                        subshape = _sketch_hole_face(solid, feature, sketch,
                                                                     instances.get(part.get("part_id"), {}), instances)
                                    else:
                                        if _duplicate_profile_feature(features.values(), sketches, feature):
                                            reason = "仅参数索引：不同草图引用同一 STEP 多圆切削侧壁"
                                            break
                                        mapped = _sketch_multiwire_circle_radius_face(
                                            solid, feature, sketch, instances.get(part.get("part_id"), {}),
                                            instances, sketch_constraint)
                                        if mapped is None:
                                            reason = "仅参数索引：圆 entity ID 的半径与 STEP 圆柱不能唯一匹配"
                                            break
                                        (subshape, model_size, radius_geometry,
                                         circle_projection_direction) = mapped
                                    if subshape is None:
                                        reason = "仅参数索引：圆半径、位置和轴向范围不能唯一匹配 STEP 圆柱"
                                        break
                                    model_size = (2 * value, 2 * value)
                                    view_name, subshape_kind = "俯视 / XY 草图圆半径", "sketch-hole-radius"
                                elif entity is not None and entity.get("type") == "arc" and feature.get("type") == "cut":
                                    mapped = _sketch_arc_cylinder_face(
                                        solid, feature, sketch, instances.get(part.get("part_id"), {}),
                                        instances, sketch_constraint)
                                    if mapped is None:
                                        reason = "仅参数索引：圆弧中心、半径、扫角和轴向范围不能唯一匹配 STEP 圆柱面"
                                        break
                                    subshape, arc_geometry, model_size = mapped
                                    radius_geometry = (*arc_geometry[:3], arc_geometry[3] + arc_geometry[4] / 2)
                                    view_name, subshape_kind = "俯视 / XY 草图圆弧半径", "sketch-arc-radius"
                                else:
                                    reason = "仅参数索引：半径约束不是当前支持的圆或圆弧"
                                    break
                                axis, direction = 0, circle_projection_direction or (0, 0, 1)
                                if abs(direction[2]) < 1 - 1e-7:
                                    view_name = "沿切削轴 / XY 草图圆半径"
                            elif sketch_constraint.get("kind") == "arc_angle":
                                mapped = _sketch_arc_cylinder_face(
                                    solid, feature, sketch, instances.get(part.get("part_id"), {}),
                                    instances, sketch_constraint)
                                if mapped is None:
                                    reason = "仅参数索引：圆弧端点、扫角、半径和轴向范围不能唯一匹配 STEP 圆柱面"
                                    break
                                subshape, arc_geometry, model_size = mapped
                                axis, direction = 0, (0, 0, 1)
                                view_name, subshape_kind = "俯视 / XY 草图圆弧角度", "sketch-arc-angle"
                            elif sketch_constraint.get("kind") == "orientation":
                                faces = _sketch_rectangle_faces(solid, feature, sketch,
                                                                instances.get(part.get("part_id"), {}), instances)
                                orientation = _sketch_orientation_geometry(sketch, sketch_constraint)
                                transform = _instance_transform(instances.get(part.get("part_id"), {}), instances)
                                if faces is not None and orientation is not None and transform is not None:
                                    subshape = cq.Compound.makeCompound(faces)
                                    world_points = _sketch_rectangle_world_points(sketch, transform)
                                    xs_profile, ys_profile = [point[0] for point in world_points], [point[1] for point in world_points]
                                    model_size = (max(xs_profile) - min(xs_profile),
                                                  max(ys_profile) - min(ys_profile))
                                    subshape_kind = "sketch-rect-orientation"
                                else:
                                    if _duplicate_profile_feature(features.values(), sketches, feature):
                                        reason = "仅参数索引：不同草图引用同一 STEP 多边形方向轮廓"
                                        break
                                    mapped = _sketch_polygon_orientation_faces(
                                        solid, feature, sketch, instances.get(part.get("part_id"), {}),
                                        instances, sketch_constraint)
                                    if mapped is None or transform is None:
                                        reason = "仅参数索引：多边形方向线不能唯一匹配 solver 边和 STEP 侧壁"
                                        break
                                    subshape, orientation, model_size = mapped
                                    subshape_kind = "sketch-polygon-orientation"
                                line_start, line_end, degrees = orientation
                                origin = sketch.get("origin", [0, 0, 0])
                                cx, cy, _ = _instance_point((origin[0] + line_start[0],
                                                             origin[1] + line_start[1], origin[2]), transform)
                                radius = math.dist(line_start, line_end) * 0.3
                                orientation_geometry = (cx, cy, radius, transform[0], math.radians(degrees))
                                axis, direction = 0, (0, 0, 1)
                                view_name = "俯视 / XY 草图方向角"
                            elif sketch_constraint.get("kind") == "distance":
                                faces = _sketch_rectangle_faces(solid, feature, sketch,
                                                                instances.get(part.get("part_id"), {}), instances)
                                points = _sketch_distance_points(sketch, sketch_constraint)
                                transform = _instance_transform(instances.get(part.get("part_id"), {}), instances)
                                if faces is not None and points is not None and transform is not None:
                                    subshape = cq.Compound.makeCompound(faces)
                                    origin = sketch.get("origin", [0, 0, 0])
                                    constraint_points = tuple(_instance_point((origin[0] + point[0],
                                                                               origin[1] + point[1], origin[2]),
                                                                              transform)[:2]
                                                              for point in points)
                                    world_points = _sketch_rectangle_world_points(sketch, transform)
                                    xs_profile, ys_profile = [point[0] for point in world_points], [point[1] for point in world_points]
                                    model_size = (max(xs_profile) - min(xs_profile),
                                                  max(ys_profile) - min(ys_profile))
                                    axis, direction = 0, (0, 0, 1)
                                    view_name, subshape_kind = "俯视 / XY 草图定位间距", "sketch-rect-distance"
                                else:
                                    if _duplicate_profile_feature(features.values(), sketches, feature):
                                        reason = "仅参数索引：不同草图引用同一 STEP 多边形定位轮廓"
                                        break
                                    mapped = _sketch_polygon_distance_faces(
                                        solid, feature, sketch, instances.get(part.get("part_id"), {}),
                                        instances, sketch_constraint)
                                    if mapped is None:
                                        reason = "仅参数索引：多边形定位点或 STEP 侧壁不能唯一映射"
                                        break
                                    subshape, constraint_points, model_size = mapped
                                    axis, direction = 0, (0, 0, 1)
                                    view_name, subshape_kind = "俯视 / XY 多边形定位间距", "sketch-polygon-distance"
                            elif sketch_constraint.get("kind") == "angle":
                                faces = _sketch_rectangle_faces(solid, feature, sketch,
                                                                instances.get(part.get("part_id"), {}), instances)
                                angle_geometry = _sketch_angle_geometry(sketch, sketch_constraint)
                                transform = _instance_transform(instances.get(part.get("part_id"), {}), instances)
                                if faces is not None and angle_geometry is not None and transform is not None:
                                    subshape = cq.Compound.makeCompound(faces)
                                    origin = sketch.get("origin", [0, 0, 0])
                                    angle_geometry = tuple(_instance_point((origin[0] + point[0],
                                                                           origin[1] + point[1], origin[2]),
                                                                          transform)[:2]
                                                           for point in angle_geometry[:3]) + (angle_geometry[3],)
                                    world_points = _sketch_rectangle_world_points(sketch, transform)
                                    xs_profile, ys_profile = [point[0] for point in world_points], [point[1] for point in world_points]
                                    model_size = (max(xs_profile) - min(xs_profile),
                                                  max(ys_profile) - min(ys_profile))
                                    subshape_kind = "sketch-rect-angle"
                                else:
                                    if _duplicate_profile_feature(features.values(), sketches, feature):
                                        reason = "仅参数索引：不同草图引用同一 STEP 多边形角度轮廓"
                                        break
                                    mapped = _sketch_polygon_angle_faces(
                                        solid, feature, sketch, instances.get(part.get("part_id"), {}),
                                        instances, sketch_constraint)
                                    if mapped is None:
                                        reason = "仅参数索引：多边形夹角两直壁/共用顶点不能唯一映射到 STEP"
                                        break
                                    subshape, angle_geometry, model_size = mapped
                                    subshape_kind = "sketch-polygon-angle"
                                axis, direction = 0, (0, 0, 1)
                                view_name = "俯视 / XY 草图角度"
                            else:
                                reason = "仅参数索引：草图约束不能映射到当前支持的 STEP 子形状"
                                break
                        else:
                            profile_entities = [item for item in sketch["entities"] if not item.get("construction")]
                            profile_types = {item.get("type") for item in profile_entities}
                            multiwire_candidate = (feature.get("type") == "cut" and (
                                len(profile_entities) > 4 or "arc" in profile_types
                                or "circle" in profile_types and (len(profile_types) > 1
                                                                  or sum(item.get("type") == "circle"
                                                                         for item in profile_entities) > 1)))
                            mapped_multiwire = None
                            if multiwire_candidate:
                                from .sketch_solver import solve_sketch
                                solved = solve_sketch(sketch, return_entity_edges=True)
                                mapped_multiwire = _sketch_multiwire_cut_faces(
                                    solid, feature, sketch, instances.get(part.get("part_id"), {}), instances, solved)
                            if mapped_multiwire is not None:
                                if mapped_multiwire[1] is None:
                                    reason = "仅参数索引：多 wire 轮廓不能逐边唯一映射到 STEP 侧壁"
                                    break
                                if _duplicate_profile_feature(features.values(), sketches, feature):
                                    reason = "仅参数索引：不同草图引用同一 STEP 多轮廓切削侧壁"
                                    break
                                subshape, model_size = mapped_multiwire[1]
                                subshape_kind = ("sketch-polygon-cut" if profile_types == {"line"}
                                                 else "sketch-multiwire-cut")
                                view_name = "侧视 / YZ 多轮廓切削壁"
                            else:
                                subshape = _sketch_hole_face(solid, feature, sketch,
                                                             instances.get(part.get("part_id"), {}), instances)
                        if sketch_constraint is None and subshape_kind is not None:
                            pass
                        elif sketch_constraint is None and subshape is not None:
                            circle = next(item for item in sketch["entities"]
                                          if item.get("type") == "circle" and not item.get("construction"))
                            radius = next((item["value"] for item in sketch.get("constraints", [])
                                           if item.get("kind") == "radius"), circle["radius"])
                            model_size = (feature["parameters"]["length"], 2 * radius)
                            subshape_kind = "sketch-hole-wall"
                            view_name = "侧视 / YZ 圆孔壁"
                        elif (sketch_constraint is None
                              and sum(item.get("type") == "arc" and not item.get("construction")
                                      for item in sketch["entities"]) == 2):
                            if _duplicate_profile_feature(features.values(), sketches, feature):
                                reason = "仅参数索引：不同草图引用同一 STEP 胶囊槽切削侧壁"
                                break
                            mapped = _sketch_capsule_cut_faces(
                                solid, feature, sketch, instances.get(part.get("part_id"), {}), instances)
                            if mapped is None:
                                reason = "仅参数索引：胶囊槽弧壁和直壁不能唯一映射到 STEP"
                                break
                            subshape, model_size = mapped
                            subshape_kind = "sketch-capsule-cut"
                            view_name = "侧视 / YZ 胶囊槽切削壁"
                        elif (sketch_constraint is None
                              and any(item.get("type") == "arc" and not item.get("construction")
                                      for item in sketch["entities"])):
                            mapped = _sketch_arc_chord_side_faces(
                                solid, feature, sketch, instances.get(part.get("part_id"), {}), instances)
                            if mapped is None:
                                reason = "仅参数索引：圆弧和弦线不能唯一映射到 STEP 切削侧壁"
                                break
                            subshape, model_size = mapped
                            subshape_kind = "sketch-arc-cut"
                            view_name = "侧视 / YZ 圆弧切削壁"
                        elif sketch_constraint is None:
                            faces = _sketch_rectangle_faces(solid, feature, sketch,
                                                            instances.get(part.get("part_id"), {}), instances)
                            if faces is not None:
                                y_values = [point[1] for item in sketch["entities"]
                                            if item.get("type") == "line" and not item.get("construction")
                                            for point in (item["start"], item["end"])]
                                model_size = (feature["parameters"]["length"], max(y_values) - min(y_values))
                                subshape_kind = "sketch-rect-cut"
                                view_name = "侧视 / YZ 矩形切削壁"
                            else:
                                if _duplicate_profile_feature(features.values(), sketches, feature):
                                    reason = "仅参数索引：不同草图引用同一 STEP 多边形切削侧壁"
                                    break
                                mapped = _sketch_polygon_faces(
                                    solid, feature, sketch, instances.get(part.get("part_id"), {}), instances)
                                if mapped is None:
                                    reason = "仅参数索引：草图切削不能唯一映射到 STEP 圆柱或多边形直壁"
                                    break
                                faces, profile_width = mapped
                                model_size = (feature["parameters"]["length"], profile_width)
                                subshape_kind = "sketch-polygon-cut"
                                view_name = "侧视 / YZ 多边形切削壁"
                            subshape = cq.Compound.makeCompound(faces)
                        if sketch_constraint is None:
                            axis = 0
                            direction = (math.cos(transform[0]), math.sin(transform[0]), 0)
                    else:
                        matching_axes = [axis for axis, span in enumerate(spans)
                                         if math.isclose(span, value, rel_tol=1e-7, abs_tol=1e-4)]
                        if len(matching_axes) != 1:
                            reason = "仅参数索引：参数值与 STEP 外形尺寸不唯一匹配"
                            break
                        axis = matching_axes[0]
                        if axis == 2:
                            direction, view_name, model_size = (0, -1, 0), "正视 / XZ", (spans[0], spans[2])
                        else:
                            direction, view_name, model_size = (0, 0, 1), "俯视 / XY", (spans[0], spans[1])
                    if (is_sketch_cut and transform is not None and (sketch_constraint is None
                                           or subshape_kind == "sketch-polygon-line-length")
                            and abs(math.remainder(transform[0], 2 * math.pi)) > 1e-8):
                        subshape = (subshape.translate((-transform[1], -transform[2], -transform[3]))
                                    .rotate((0, 0, 0), (0, 0, 1), -math.degrees(transform[0])))
                        if sketch_constraint is None:
                            direction = (1, 0, 0)
                    try:
                        paths = projected_paths or _projected_paths(subshape, direction)
                    except ValueError:
                        reason = "仅参数索引：无法从 STEP 子形状生成投影"
                        break
                    if axis == 2:
                        paths = [[(y, x) for x, y in path] for path in paths]
                    xs = [x for path in paths for x, _ in path]
                    ys = [y for path in paths for _, y in path]
                    if not xs or not ys or max(xs) <= min(xs) or max(ys) <= min(ys):
                        reason = "仅参数索引：STEP 投影视图与外形尺寸不一致"
                        break
                    projection_ratio = (max(xs) - min(xs)) / (max(ys) - min(ys))
                    model_ratio = model_size[0] / model_size[1]
                    if (subshape_kind == "sketch-polygon-line-length"
                            and math.isclose(projection_ratio, 1 / model_ratio,
                                             rel_tol=0.03, abs_tol=0.02)):
                        paths = [[(y, x) for x, y in path] for path in paths]
                        xs = [x for path in paths for x, _ in path]
                        ys = [y for path in paths for _, y in path]
                        projection_ratio = (max(xs) - min(xs)) / (max(ys) - min(ys))
                    if not math.isclose(projection_ratio, model_ratio, rel_tol=0.03, abs_tol=0.02):
                        reason = (f"仅参数索引：STEP 投影视图与外形尺寸不一致"
                                  f"（投影宽高比 {projection_ratio:.6g}，预期 {model_ratio:.6g}）")
                        break
                    staged.append((solid_index, {
                        "annotation": projection_annotation, "feature": feature, "part": part,
                        "sketch_constraint": sketch_constraint,
                        **({"constraint_points": constraint_points} if is_pocket
                           or sketch_constraint is not None
                           and (sketch_constraint.get("kind") == "distance"
                                or subshape_kind == "sketch-rect-length") else {}),
                        **({"angle_geometry": angle_geometry} if sketch_constraint is not None
                           and sketch_constraint.get("kind") == "angle" else {}),
                        **({"radius_geometry": radius_geometry} if is_pocket_radius or
                           sketch_constraint is not None and sketch_constraint.get("kind") == "radius"
                           and subshape_kind in ("sketch-arc-radius", "sketch-hole-radius") else {}),
                        **({"arc_geometry": arc_geometry} if sketch_constraint is not None
                           and sketch_constraint.get("kind") == "arc_angle" else {}),
                        **({"orientation_geometry": orientation_geometry} if sketch_constraint is not None
                           and sketch_constraint.get("kind") == "orientation" else {}),
                        "shape": subshape, "axis": axis, "spans": spans, "paths": paths,
                        "view_name": view_name, "model_size": model_size,
                        "subshape_kind": ("pocket-corner-radius" if is_pocket_radius else
                                           "pocket-bottom" if is_pocket else
                                           "counterbore-depth" if is_counterbore and parameter == "depth" else
                                           "counterbore-cylinder" if is_counterbore else
                                           subshape_kind if is_sketch_cut else "part-solid"),
                    }))
                else:
                    candidates = [item[1] for item in staged]
                    reason = f"已唯一映射 {len(candidates)} 个同版 STEP 子形状"
            else:
                reason = "仅参数索引：制造 STEP 中没有该特征所属的实体"
        statuses[annotation["annotation_id"]] = reason
        pages.extend(candidates)
    return pages, statuses


def _feature_detail_pages(project):
    part_names = _feature_part_names(project)
    definition_names = {item["definition_id"]: item["name"]
                        for item in project.get("part_definitions", [])}
    features = project.get("features", [])
    shell = next((item.get("parameters", {}) for item in features if item.get("type") == "shell"), {})
    pages = []

    def view(title, kind, width, height, data, horizontal=None, vertical=None):
        return {"title": title, "kind": kind, "width": width, "height": height,
                "data": data, "horizontal": horizontal, "vertical": vertical}

    for feature in features:
        kind, p = feature.get("type"), feature.get("parameters") or {}
        name = feature.get("name", feature.get("feature_id", ""))
        views, location = [], ""
        if kind == "shell":
            draft = math.tan(math.radians(p["draft_angle"]))
            inner_length = p["length"] - 2 * p["wall_thickness"] - 2 * p["floor_thickness"] * draft
            inner_height = p["height"] - p["floor_thickness"]
            views = [view("纵向剖面示意", "shell-section", p["length"], p["height"], {
                "length": p["length"], "height": p["height"], "wall": p["wall_thickness"],
                "floor": p["floor_thickness"], "inner_length": inner_length,
                "inner_height": inner_height, "draft": p["draft_angle"],
            }, f"L {p['length']:g} mm", f"H {p['height']:g} mm")]
            location = (f"壁厚 {p['wall_thickness']:g} mm；底厚 {p['floor_thickness']:g} mm；"
                        f"圆角 R{p['corner_radius']:g} mm；拔模 {p['draft_angle']:g}°。")
        elif kind in ("component", "stock", "sheet_blank"):
            views = [
                view("俯视", "rect", p["length"], p["width"], {},
                     f"L {p['length']:g} mm", f"W {p['width']:g} mm"),
                view("正视", "rect", p["length"], p.get("height", p.get("thickness")), {},
                     f"L {p['length']:g} mm", f"H {p.get('height', p.get('thickness')):g} mm"),
            ]
            if kind == "component":
                location = f"项目坐标位置：X {p['x']:g}，Y {p['y']:g}，Z {p['z']:g} mm。"
        elif kind == "boss":
            draft = math.tan(math.radians(shell.get("draft_angle", 0)))
            top_diameter = p["outer_diameter"] - 2 * p["height"] * draft
            top_hole = p["hole_diameter"] + 2 * p["height"] * draft
            views = [
                view("俯视", "circles", p["outer_diameter"], p["outer_diameter"], {
                    "circles": [(p["outer_diameter"], f"外径 Ø{p['outer_diameter']:g} mm"),
                                (p["hole_diameter"], f"孔径 Ø{p['hole_diameter']:g} mm")],
                }),
                view("径向剖面示意", "boss-section", p["outer_diameter"], p["height"], {
                    "bottom_diameter": p["outer_diameter"], "top_diameter": top_diameter,
                    "bottom_hole": p["hole_diameter"], "top_hole": top_hole,
                    "height": p["height"], "draft": shell.get("draft_angle", 0),
                }, f"Ø{p['outer_diameter']:g} mm", f"H {p['height']:g} mm"),
            ]
            location = f"母件局部参数坐标：X {p['x']:g}，Y {p['y']:g} mm；孔径按柱特征参数标注。"
        elif kind == "rib":
            length_x, length_y = ((p["length"], p["thickness"]) if p["axis"] == "x"
                                  else (p["thickness"], p["length"]))
            views = [
                view("俯视", "rect", length_x, length_y, {},
                     f"X 向 {length_x:g} mm", f"Y 向 {length_y:g} mm"),
                view("横向剖面示意", "rib-section", p["thickness"], p["height"], {
                    "width": p["thickness"], "height": p["height"], "draft": shell.get("draft_angle", 0),
                }, f"厚 {p['thickness']:g} mm", f"高 {p['height']:g} mm"),
            ]
            location = f"母件局部参数坐标：X {p['x']:g}，Y {p['y']:g} mm；筋长方向 {p['axis']}。"
        elif kind == "opening":
            views = [view("墙面正视", "rect", p["width"], p["height"], {},
                          f"宽 {p['width']:g} mm", f"高 {p['height']:g} mm")]
            location = f"{p['side']} 面；母件局部参数坐标：X {p['x']:g}，Z {p['z']:g} mm。"
        elif kind == "pocket":
            views = [
                view("俯视", "rounded-rect", p["length"], p["width"], {"radius": p["corner_radius"]},
                     f"L {p['length']:g} mm", f"W {p['width']:g} mm"),
                view("截面示意", "pocket-section", p["length"], p["depth"], {
                    "length": p["length"], "depth": p["depth"],
                }, f"L {p['length']:g} mm", f"深 {p['depth']:g} mm"),
            ]
            location = (f"起点 X {p['x']:g}，Y {p['y']:g} mm，相对目标 STEP 包围盒最小角；"
                        f"R{p['corner_radius']:g} mm。")
        elif kind == "counterbore":
            top_diameter = p["counterbore_diameter"] or p["hole_diameter"]
            views = [
                view("俯视", "circles", top_diameter, top_diameter, {
                    "circles": [(top_diameter,
                                 f"{'沉孔' if p['counterbore_diameter'] else '孔'} Ø{top_diameter:g} mm")]
                    + ([(p["hole_diameter"], f"孔 Ø{p['hole_diameter']:g} mm")]
                       if p["counterbore_diameter"] else []),
                }),
                view("孔剖面示意", "counterbore-section", top_diameter,
                     p["depth"], {"hole_diameter": p["hole_diameter"],
                                  "counterbore_diameter": p["counterbore_diameter"],
                                  "counterbore_depth": p["counterbore_depth"], "depth": p["depth"]},
                     f"Ø{p['hole_diameter']:g} mm", f"深 {p['depth']:g} mm"),
            ]
            location = (f"起点 X {p['x']:g}，Y {p['y']:g} mm，相对目标 STEP 包围盒最小角；"
                        f"沉孔深 {p['counterbore_depth']:g} mm。")
        elif kind == "sheet_cutout":
            if p["shape"] == "hole":
                views = [view("平板视图", "circles", p["length"], p["length"], {
                    "circles": [(p["length"], f"孔 Ø{p['length']:g} mm")],
                })]
            else:
                views = [view("平板视图", "rounded-rect", p["length"], p["width"], {
                    "radius": p["corner_radius"],
                }, f"L {p['length']:g} mm", f"W {p['width']:g} mm")]
            location = (f"展开毛坯坐标：X {p['x']:g}，Y {p['y']:g} mm；"
                        f"最小边距 {p['min_edge_distance']:g} mm。")
        if views:
            owners = part_names.get(feature.get("feature_id"), [])
            target_name = definition_names.get(feature.get("target_definition_id"))
            pages.append({"part_name": owners[0] if owners else target_name or "未映射零件",
                          "instance_names": owners,
                          "feature_id": feature.get("feature_id", ""), "feature_name": name,
                          "feature_type": kind, "views": views, "location": location})
    return pages


def _dimension_line(ax, start, end, label, font, offset=(0, 0)):
    ax.annotate("", xy=end, xytext=start,
                arrowprops={"arrowstyle": "<->", "linewidth": 0.65, "color": "#42657b",
                            "shrinkA": 0, "shrinkB": 0})
    ax.text((start[0] + end[0]) / 2 + offset[0], (start[1] + end[1]) / 2 + offset[1],
            label, ha="center", va="center", fontsize=7.5, fontproperties=font,
            color="#334b5b", bbox={"facecolor": "white", "edgecolor": "none", "pad": 1})


def _detail_limits(spec, scale):
    w, h = spec["width"] * scale, spec["height"] * scale
    span = max(w, h, 1)
    if spec["kind"] == "circles":
        outer = max(item[0] for item in spec["data"]["circles"]) * scale / 2
        margin = outer * 1.8
        return ((-outer - margin * 0.12, outer + margin * 1.4),
                (-outer - margin * 0.5, outer + margin * 0.85))
    margin = span * 0.42
    x_min, x_max = (-w / 2, w / 2) if spec["kind"] in ("boss-section", "counterbore-section") else (0, w)
    y_min, y_max = (-h, 0) if spec["kind"] in ("pocket-section", "counterbore-section") else (0, h)
    return ((x_min - margin * 0.3, x_max + margin), (y_min - margin, y_max + margin * 0.55))


def _draw_feature_detail(ax, spec, scale, font):
    width, height = spec["width"], spec["height"]
    data = spec["data"]
    w, h = width * scale, height * scale
    span = max(w, h, 1)
    if spec["kind"] in ("rect", "rounded-rect"):
        if spec["kind"] == "rect":
            ax.add_patch(Rectangle((0, 0), w, h, fill=False, linewidth=0.9, edgecolor="#263f4f"))
        else:
            radius = data.get("radius", 0) * scale
            ax.add_patch(FancyBboxPatch((0, 0), w, h,
                                        boxstyle=f"round,pad=0,rounding_size={radius}",
                                        fill=False, linewidth=0.9, edgecolor="#263f4f"))
        _dimension_line(ax, (0, -span * 0.12), (w, -span * 0.12), spec["horizontal"], font)
        _dimension_line(ax, (w + span * 0.12, 0), (w + span * 0.12, h), spec["vertical"], font,
                        (span * 0.08, 0))
    elif spec["kind"] == "circles":
        for index, (diameter, label) in enumerate(data["circles"]):
            radius = diameter * scale / 2
            ax.add_patch(Circle((0, 0), radius, fill=False, linewidth=0.9 if index == 0 else 0.65,
                                linestyle="-" if index == 0 else "--",
                                edgecolor="#263f4f" if index == 0 else "#9a654a"))
            ax.annotate(label, xy=(radius * 0.7, radius * 0.7),
                        xytext=(radius * (1.15 + index * 0.38), radius * (1.15 - index * 0.35)),
                        fontsize=7.5, fontproperties=font, color="#334b5b",
                        arrowprops={"arrowstyle": "->", "linewidth": 0.6, "color": "#42657b"},
                        bbox={"facecolor": "white", "edgecolor": "none", "pad": 1})
    elif spec["kind"] == "boss-section":
        bottom, top = data["bottom_diameter"] * scale / 2, data["top_diameter"] * scale / 2
        half_height = h / 2
        ax.add_patch(Polygon([(-bottom, -half_height), (bottom, -half_height),
                              (top, half_height), (-top, half_height)], closed=True,
                             fill=False, linewidth=0.9, edgecolor="#263f4f"))
        hole_bottom, hole_top = data["bottom_hole"] * scale / 2, data["top_hole"] * scale / 2
        ax.plot([-hole_bottom, -hole_top], [-half_height, half_height], linestyle="--", color="#9a654a")
        ax.plot([hole_bottom, hole_top], [-half_height, half_height], linestyle="--", color="#9a654a")
        _dimension_line(ax, (-bottom, -half_height - span * 0.13),
                        (bottom, -half_height - span * 0.13), spec["horizontal"], font)
        _dimension_line(ax, (bottom + span * 0.12, -half_height),
                        (bottom + span * 0.12, half_height), spec["vertical"], font,
                        (span * 0.12, 0))
    elif spec["kind"] == "shell-section":
        length, height = data["length"], data["height"]
        draft = math.tan(math.radians(data["draft"]))
        inner_left = data["wall"] + data["floor"] * draft
        inner_bottom_right = inner_left + data["inner_length"]
        inner_top_left = inner_left + data["inner_height"] * draft
        inner_top_right = inner_top_left + data["inner_length"] - 2 * data["inner_height"] * draft
        pts = [(0, 0), (length, 0), (length - height * draft, height),
               (inner_top_right, height), (inner_bottom_right, data["floor"]),
               (inner_left, data["floor"]), (inner_top_left, height), (height * draft, height)]
        ax.add_patch(Polygon([(x * scale, y * scale) for x, y in pts], closed=True,
                             fill=False, linewidth=0.9, edgecolor="#263f4f"))
        _dimension_line(ax, (0, -height * scale * 0.14), (length * scale, -height * scale * 0.14),
                        spec["horizontal"], font)
        _dimension_line(ax, (length * scale + height * scale * 0.14, 0),
                        (length * scale + height * scale * 0.14, height * scale),
                        spec["vertical"], font, (height * scale * 0.14, 0))
        _dimension_line(ax, (inner_left * scale, data["floor"] * scale * 0.45),
                        ((inner_left + data["wall"]) * scale, data["floor"] * scale * 0.45),
                        f"壁 {data['wall']:g} mm", font, (0, height * scale * 0.05))
        _dimension_line(ax, (data["wall"] * scale * 0.45, 0),
                        (data["wall"] * scale * 0.45, data["floor"] * scale),
                        f"底 {data['floor']:g} mm", font, (-span * 0.1, 0))
    elif spec["kind"] == "rib-section":
        taper = height * math.tan(math.radians(data["draft"]))
        ax.add_patch(Polygon([(0, 0), (w, 0), (w - taper * scale, h),
                              (taper * scale, h)], closed=True, fill=False,
                             linewidth=0.9, edgecolor="#263f4f"))
        _dimension_line(ax, (0, -h * 0.13), (w, -h * 0.13), spec["horizontal"], font)
        _dimension_line(ax, (w + h * 0.13, 0), (w + h * 0.13, h), spec["vertical"], font,
                        (h * 0.12, 0))
    elif spec["kind"] in ("pocket-section", "counterbore-section"):
        if spec["kind"] == "pocket-section":
            ax.plot([0, w], [0, 0], color="#9a654a", linewidth=0.8, linestyle="--")
            ax.add_patch(Polygon([(0, 0), (w, 0), (w, -h), (0, -h)], closed=True,
                                 fill=False, linewidth=0.9, edgecolor="#263f4f"))
        else:
            hole = data["hole_diameter"] * scale / 2
            cbore = data["counterbore_diameter"] * scale / 2
            cb_depth = data["counterbore_depth"] * scale
            depth = data["depth"] * scale
            section = ([(-hole, 0), (hole, 0), (hole, -depth), (-hole, -depth)]
                       if cbore <= 0 else
                       [(-cbore, 0), (cbore, 0), (cbore, -cb_depth),
                        (hole, -cb_depth), (hole, -depth), (-hole, -depth),
                        (-hole, -cb_depth), (-cbore, -cb_depth)])
            ax.add_patch(Polygon(section, closed=True,
                                 fill=False, linewidth=0.9, edgecolor="#263f4f"))
            if cbore > 0:
                _dimension_line(ax, (cbore + span * 0.12, 0), (cbore + span * 0.12, -cb_depth),
                                f"沉深 {data['counterbore_depth']:g} mm", font, (span * 0.12, 0))
            _dimension_line(ax, (hole + span * 0.18, -cb_depth), (hole + span * 0.18, -depth),
                            f"总深 {data['depth']:g} mm", font, (span * 0.12, 0))
        if spec["kind"] == "counterbore-section":
            hole = data["hole_diameter"] * scale / 2
            _dimension_line(ax, (-hole, -h * 1.14), (hole, -h * 1.14), spec["horizontal"], font)
        else:
            _dimension_line(ax, (0, -h * 1.14), (w, -h * 1.14), spec["horizontal"], font)
        if spec["kind"] == "pocket-section":
            _dimension_line(ax, (w + span * 0.12, 0), (w + span * 0.12, -h), spec["vertical"], font,
                            (span * 0.1, 0))
    else:
        raise ValueError(f"Unsupported parameter detail view: {spec['kind']}")

    x_limits, y_limits = _detail_limits(spec, scale)
    ax.set_xlim(*x_limits)
    ax.set_ylim(*y_limits)
    ax.set_aspect("equal", adjustable="box")
    ax.axis("off")


def _draw_feature_detail_page(detail, font, project, step_sha256, tolerance_mm, scale_choices):
    fig = plt.figure(figsize=(16.54, 11.69), facecolor="white")
    fig.text(0.055, 0.945, f"{detail['part_name']} · {detail['feature_name']} · 参数详图",
             fontsize=18, fontproperties=font, weight="bold", color="#233c4c")
    fig.text(0.945, 0.945, f"修订 v{project['current_version']}", ha="right",
             fontsize=13, fontproperties=font, color="#233c4c")
    fig.text(0.055, 0.91,
             f"特征 ID {detail['feature_id']} · {detail['feature_type']} · 同版 STEP SHA-256 {step_sha256}",
             fontsize=8, fontproperties=font, color="#668093")
    instance_names = detail.get("instance_names", [])
    if len(instance_names) > 1:
        shown = "、".join(instance_names[:3])
        if len(instance_names) > 3:
            shown += f" 等{len(instance_names)}个实例"
        fig.text(0.055, 0.885, f"此特征适用于：{shown}（参数坐标为零件定义局部坐标）",
                 fontsize=7.5, fontproperties=font, color="#668093")
    panels = ([0.055, 0.28, 0.42, 0.52], [0.525, 0.28, 0.42, 0.52])
    for index, spec in enumerate(detail["views"]):
        panel = panels[index] if len(detail["views"]) > 1 else [0.19, 0.22, 0.62, 0.60]
        panel_width_mm = panel[2] * fig.get_figwidth() * 25.4 * 0.94
        panel_height_mm = panel[3] * fig.get_figheight() * 25.4 * 0.94
        scale = next((value for value in scale_choices
                      if ((_detail_limits(spec, value)[0][1] - _detail_limits(spec, value)[0][0]) <= panel_width_mm
                          and (_detail_limits(spec, value)[1][1] - _detail_limits(spec, value)[1][0]) <= panel_height_mm)),
                     scale_choices[-1])
        x_limits, y_limits = _detail_limits(spec, scale)
        axis_width = (x_limits[1] - x_limits[0]) / (fig.get_figwidth() * 25.4)
        axis_height = (y_limits[1] - y_limits[0]) / (fig.get_figheight() * 25.4)
        position = [panel[0] + (panel[2] - axis_width) / 2,
                    panel[1] + (panel[3] - axis_height) / 2, axis_width, axis_height]
        ax = fig.add_axes(position)
        _draw_feature_detail(ax, spec, scale, font)
        scale_label = _scale_label(scale)
        ax.set_title(spec["title"], loc="left", fontsize=10, fontproperties=font,
                     color="#42657b", pad=8)
        ax.text(0.98, 0.96, f"比例 {scale_label}", transform=ax.transAxes,
                ha="right", va="top", fontsize=8, fontproperties=font, color="#668093")
        for spine in ax.spines.values():
            spine.set_visible(True)
            spine.set_color("#d5e0e7")
    fig.text(0.055, 0.18, detail["location"], fontsize=9, fontproperties=font, color="#334b5b")
    tolerance_note = (f"未另注线性尺寸一般公差 ±{tolerance_mm:g} mm（本次导出输入）；角度公差与 GD&T 未指定。"
                      if tolerance_mm is not None else "一般公差未指定；角度公差与 GD&T 未指定。")
    fig.text(0.055, 0.145, tolerance_note, fontsize=8, fontproperties=font, color="#668093")
    fig.text(0.055, 0.105,
             "按当前特征参数绘制；位置使用特征所属的参数坐标系，未定义的基准与公差不作推断。",
             fontsize=8, fontproperties=font, color="#875b43")
    return fig


def _draw_step_dimension_page(detail, font, project, step_sha256):
    annotation = detail["annotation"]
    feature = detail["feature"]
    part = detail["part"]
    spans = detail["spans"]
    constraint = detail.get("sketch_constraint")
    if constraint is None:
        value = feature["parameters"][annotation["parameter"]]
        target = f"{feature['name']}.{annotation['parameter']} {value:g} ±{annotation['value']:g} mm"
    elif constraint.get("kind") == "radius":
        value = constraint["value"]
        target = (f"{annotation['sketch_name']}.{constraint['constraint_id']} · "
                  f"{constraint['entity_ids'][0]} 半径 R{value:g} ±{annotation['value']:g} mm")
    elif constraint.get("kind") == "distance":
        value = constraint["value"]
        target = (f"{annotation['sketch_name']}.{constraint['constraint_id']} · "
                  f"{' / '.join(constraint['entity_ids'])} 定位间距 {value:g} ±{annotation['value']:g} mm")
    elif constraint.get("kind") == "angle":
        value = detail["angle_geometry"][3]
        target = (f"{annotation['sketch_name']}.{constraint['constraint_id']} · "
                  f"{' / '.join(constraint['entity_ids'])} 夹角 {value:g}° ±{annotation['value']:g}°")
    elif constraint.get("kind") == "orientation":
        value = constraint["value"]
        target = (f"{annotation['sketch_name']}.{constraint['constraint_id']} · "
                  f"{constraint['entity_ids'][0]} 方向角 {value:g}° ±{annotation['value']:g}°")
    elif constraint.get("kind") == "arc_angle":
        value = abs(math.degrees(detail["arc_geometry"][4]))
        target = (f"{annotation['sketch_name']}.{constraint['constraint_id']} · "
                  f"{constraint['entity_ids'][0]} 圆弧角 {value:g}° ±{annotation['value']:g}°")
    else:
        value = constraint["value"]
        target = (f"{annotation['sketch_name']}.{constraint['constraint_id']} · "
                  f"{constraint['entity_ids'][0]} 长度 {value:g} ±{annotation['value']:g} mm")
    radius_detail = detail.get("subshape_kind") in (
        "sketch-hole-radius", "sketch-arc-radius", "pocket-corner-radius")
    distance_detail = detail.get("subshape_kind") in (
        "sketch-rect-distance", "sketch-polygon-distance", "sketch-rect-length", "pocket-bottom")
    angle_detail = detail.get("subshape_kind") in ("sketch-rect-angle", "sketch-polygon-angle")
    orientation_detail = detail.get("subshape_kind") in (
        "sketch-rect-orientation", "sketch-polygon-orientation")
    arc_angle_detail = detail.get("subshape_kind") == "sketch-arc-angle"
    if radius_detail:
        horizontal = vertical = target
    elif distance_detail or angle_detail or orientation_detail or arc_angle_detail:
        horizontal = vertical = target
    elif detail.get("subshape_kind") == "sketch-rect-profile":
        horizontal = target if detail["axis"] == 0 else f"STEP 外形 X {detail['model_size'][0]:g} mm"
        vertical = target if detail["axis"] == 1 else f"STEP 外形 Y {detail['model_size'][1]:g} mm"
    elif detail.get("subshape_kind") in (
            "sketch-hole-wall", "sketch-rect-cut", "sketch-arc-cut", "sketch-polygon-cut",
            "sketch-capsule-cut", "sketch-multiwire-cut"):
        vertical = (f"STEP 圆孔直径 Ø{detail['model_size'][1]:g} mm"
                    if detail["subshape_kind"] == "sketch-hole-wall"
                    else f"STEP 切削宽度 {detail['model_size'][1]:g} mm")
        horizontal = target
    elif detail.get("subshape_kind") == "sketch-polygon-line-length":
        horizontal = f"STEP 切削深度 {detail['model_size'][0]:g} mm"
        vertical = target
    elif detail.get("subshape_kind") in ("counterbore-cylinder", "counterbore-depth"):
        parameter = annotation["parameter"]
        target = (f"{feature['name']}.{PARAMETER_LABELS[parameter]} "
                  f"{'Ø' if 'diameter' in parameter else ''}{value:g} ±{annotation['value']:g} mm")
        if detail["axis"] == 0:
            diameter_name = "孔径" if parameter == "depth" else "圆柱直径"
            horizontal, vertical = target, f"STEP {diameter_name} Ø{detail['model_size'][1]:g} mm"
        else:
            horizontal = f"STEP 圆柱轴向长度 {detail['model_size'][0]:g} mm"
            vertical = target
    elif detail.get("subshape_kind") == "pocket-bottom":
        horizontal = target if detail["axis"] == 0 else f"腔槽底面长度 {detail['model_size'][0]:g} mm"
        vertical = target if detail["axis"] == 1 else f"腔槽底面宽度 {detail['model_size'][1]:g} mm"
    elif detail["axis"] == 0:
        horizontal, vertical = target, f"STEP 外形 Y {spans[1]:g} mm"
    else:
        horizontal = f"STEP 外形 X {spans[0]:g} mm"
        vertical = target
    fig = plt.figure(figsize=(16.54, 11.69), facecolor="white")
    title_target = (f"{annotation['sketch_name']}.{constraint['constraint_id']}"
                    if constraint is not None else f"{feature['name']}.{annotation['parameter']}")
    fig.text(0.055, 0.945, f"{part['name']} · {title_target} · STEP 子形状投影",
             fontsize=18, fontproperties=font, weight="bold", color="#233c4c")
    fig.text(0.945, 0.945, f"修订 v{project['current_version']}", ha="right",
             fontsize=13, fontproperties=font, color="#233c4c")
    fig.text(0.055, 0.91,
             f"零件实例 {part['part_id']} · 特征 ID {feature['feature_id']} · {detail['view_name']} · 同版 STEP SHA-256 {step_sha256}",
             fontsize=8, fontproperties=font, color="#668093")
    ax = fig.add_axes([0.13, 0.17, 0.74, 0.68])
    for path in detail["paths"]:
        ax.plot([point[0] for point in path], [point[1] for point in path],
                color="#263f4f", linewidth=0.7)
    if radius_detail:
        _radius_leader(ax, detail["paths"], f"R{value:g} ±{annotation['value']:g} mm", font,
                       detail.get("radius_geometry"))
    elif distance_detail:
        _distance_dimension(ax, detail["paths"], detail["constraint_points"],
                            f"{value:g} ±{annotation['value']:g} mm", font)
    elif angle_detail:
        _angle_dimension(ax, detail["paths"], detail["angle_geometry"],
                         f"{value:g}° ±{annotation['value']:g}°", font)
    elif orientation_detail:
        _orientation_dimension(ax, detail["paths"], detail["orientation_geometry"],
                               f"{value:g}° ±{annotation['value']:g}°", font)
    elif arc_angle_detail:
        _arc_angle_dimension(ax, detail["paths"], detail["arc_geometry"],
                             f"{value:g}° ±{annotation['value']:g}°", font)
    else:
        _dimension(ax, detail["paths"], horizontal, vertical, font)
    ax.set_aspect("equal", adjustable="box")
    ax.axis("off")
    fig.canvas.draw()
    xs = [x for path in detail["paths"] for x, _ in path]
    ys = [y for path in detail["paths"] for _, y in path]
    view_box = ax.get_window_extent()
    width_mm = view_box.width / fig.dpi * 25.4
    height_mm = view_box.height / fig.dpi * 25.4
    scale_x = width_mm * ((max(xs) - min(xs)) / detail["model_size"][0]) / (ax.get_xlim()[1] - ax.get_xlim()[0])
    scale_y = height_mm * ((max(ys) - min(ys)) / detail["model_size"][1]) / (ax.get_ylim()[1] - ax.get_ylim()[0])
    scale = _scale_label((scale_x + scale_y) / 2)
    source_kinds = {"user_instruction": "用户明确要求", "standard": "标准", "document": "来源文件"}
    fig.text(0.055, 0.11,
             f"比例 {scale} · 尺寸箭头仅在标注目标与同版 STEP 局部几何唯一匹配后生成 · 来源：{source_kinds[annotation['source_kind']]}：{annotation['source_reference']}",
             fontsize=8, fontproperties=font, color="#334b5b")
    fig.text(0.055, 0.075,
             "视图由保存修订的 STEP 实体生成；不能唯一映射的标注只保留在参数来源索引，不伪造引线。",
             fontsize=8, fontproperties=font, color="#875b43")
    return fig


def _same_version_analysis(store, project_id, version, analysis_type):
    summaries = store.list_analysis_runs(project_id, limit=20, analysis_type=analysis_type)
    item = next((run for run in summaries if run["design_version"] == version
                 and run["status"] == "completed" and not run["stale"]), None)
    if item is None:
        return None
    return (store.get_static_analysis_run(project_id, item["run_id"]) if analysis_type == "static"
            else store.get_analysis_run(project_id, item["run_id"]))


def create_drawing_pdf(project: dict, step_path: Path, step_sha256: str, tolerance_mm: float | None,
                       dynamics_run: dict | None, static_run: dict | None,
                       approvals: list[dict] | None = None) -> bytes:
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
    dimension_rows, datum_rows = _drawing_schedules(project)
    step_dimension_pages, projection_status = _step_dimension_annotations(project, shape)
    annotation_rows = _drawing_annotation_rows(project, projection_status)
    approvals = approvals or []
    detail_pages = _feature_detail_pages(project)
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
    dimension_pages = max(1, math.ceil(len(dimension_rows) / 36))
    datum_pages = max(1, math.ceil(len(datum_rows) / 36))
    material_pages = math.ceil(max(0, len(rows) - 12) / 32)
    annotation_pages = math.ceil(len(annotation_rows) / 6)
    approval_pages = math.ceil(len(approvals) / 12)
    page_count = (1 + len(detail_pages) + len(step_dimension_pages) + dimension_pages + datum_pages
                  + material_pages + annotation_pages + approval_pages)
    page_number = 1
    revision_at = (project.get("history") or [{}])[-1].get("at") or project["created_at"]
    try:
        creation_date = datetime.fromisoformat(revision_at.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        creation_date = datetime(2000, 1, 1, tzinfo=timezone.utc)
    if creation_date.tzinfo is None:
        creation_date = creation_date.replace(tzinfo=timezone.utc)

    stream = BytesIO()
    with PdfPages(stream, metadata={"Title": f"{project['name']} 工程图",
                                    "Subject": f"Project {project['id']} revision {project['current_version']}",
                                    "CreationDate": creation_date}) as pdf:
        fig = plt.figure(figsize=(16.54, 11.69), facecolor="white")
        fig.text(0.055, 0.945, project["name"], fontsize=21, fontproperties=font,
                 weight="bold", color="#233c4c")
        fig.text(0.055, 0.915, "工程图预览  ·  正投影  ·  单位 mm", fontsize=9,
                 fontproperties=font, color="#668093")
        fig.text(0.945, 0.945, f"修订 v{project['current_version']}", ha="right",
                 fontsize=13, fontproperties=font, color="#233c4c")
        fig.text(0.945, 0.915, f"修订时间 {revision_at}",
                 ha="right", fontsize=8, fontproperties=font, color="#668093")
        fig.add_artist(plt.Line2D([0.055, 0.945], [0.895, 0.895], color="#aec0cc", linewidth=0.8,
                                  transform=fig.transFigure))

        main_view_axes = []
        main_dimensions = ((dimensions[0], dimensions[1]), (dimensions[0], dimensions[2]),
                           (dimensions[1], dimensions[2]))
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
            main_view_axes.append((ax, title, paths, main_dimensions[index]))
            for spine in ax.spines.values():
                spine.set_visible(True)
                spine.set_color("#d5e0e7")

        fig.canvas.draw()
        for ax, title, paths, model_size in main_view_axes:
            xs = [x for path in paths for x, _ in path]
            ys = [y for path in paths for _, y in path]
            unit_per_mm_x = (max(xs) - min(xs)) / max(model_size[0], 1e-9)
            unit_per_mm_y = (max(ys) - min(ys)) / max(model_size[1], 1e-9)
            view_box = ax.get_window_extent()
            axis_width_mm = view_box.width / fig.dpi * 25.4
            axis_height_mm = view_box.height / fig.dpi * 25.4
            scale_x = axis_width_mm * unit_per_mm_x / (ax.get_xlim()[1] - ax.get_xlim()[0])
            scale_y = axis_height_mm * unit_per_mm_y / (ax.get_ylim()[1] - ax.get_ylim()[0])
            ax.set_title(f"{title}  ·  比例 {_scale_label((scale_x + scale_y) / 2)}",
                         loc="left", fontproperties=font, fontsize=10, color="#42657b", pad=7)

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
        left.text(0.025, 0.195,
                  f"一般线性尺寸公差（本次导出输入）：{f'±{tolerance_mm:g} mm' if tolerance_mm is not None else '未指定'}",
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
        if not annotation_rows:
            lines.append("图中未定义局部尺寸公差或 GD&T。")
        else:
            lines.append(f"含 {len(annotation_rows)} 项用户记录的局部公差/GD&T；来源列出在后页，不代表几何验算通过。")
            if step_dimension_pages:
                lines.append(f"其中 {len(step_dimension_pages)} 个参数标注已唯一映射到 STEP 子形状并生成实投影。")
        if tolerance_mm is None:
            lines.append("未指定一般线性尺寸公差。")
        lines.append("工程图供方案审阅；求解器完成或规则通过不代表设计强度/生产放行。")
        right.text(0.025, 0.95, "检查、分析与待确认项", transform=right.transAxes,
                   va="top", fontsize=10, fontproperties=font, color="#42657b", weight="bold")
        right.text(0.025, 0.86, "\n".join(lines), transform=right.transAxes, va="top",
                   fontsize=7.3, fontproperties=font, color="#334b5b", linespacing=1.55)

        fig.text(0.945, 0.035, f"当前 Project 修订快照 · 请工程人员复核 · 第 {page_number}/{page_count} 页", ha="right",
                 fontsize=7, fontproperties=font, color="#71899a")
        pdf.savefig(fig)
        plt.close(fig)
        page_number += 1

        for detail in detail_pages:
            fig = _draw_feature_detail_page(detail, font, project, step_sha256,
                                            tolerance_mm, DETAIL_SCALES)
            fig.text(0.945, 0.045, f"第 {page_number}/{page_count} 页", ha="right",
                     fontsize=6.5, fontproperties=font, color="#71899a")
            pdf.savefig(fig)
            plt.close(fig)
            page_number += 1

        for detail in step_dimension_pages:
            fig = _draw_step_dimension_page(detail, font, project, step_sha256)
            fig.text(0.945, 0.045, f"第 {page_number}/{page_count} 页", ha="right",
                     fontsize=6.5, fontproperties=font, color="#71899a")
            pdf.savefig(fig)
            plt.close(fig)
            page_number += 1

        schedule_specs = (
            (dimension_rows, "参数尺寸索引", ["零件", "特征", "特征 ID", "尺寸参数", "值"],
             [0.14, 0.18, 0.24, 0.23, 0.21],
             "仅列当前修订中显式保存的数值参数和草图尺寸约束；未指定公差不代表默认制造公差。"),
            (datum_rows, "基准引用索引", ["零件/实例", "基准名称", "基准 ID", "类型/状态", "局部位置与姿态"],
             [0.14, 0.18, 0.17, 0.15, 0.36],
             "姿态使用当前零件定义的局部坐标和 xyzw 四元数；不代表形位公差或装配公差。"),
        )
        for schedule_rows, title, columns, widths, note in schedule_specs:
            displayed_rows = schedule_rows
            for start in range(0, max(1, len(displayed_rows)), 36):
                page_rows = displayed_rows[start:start + 36]
                fig = plt.figure(figsize=(16.54, 11.69), facecolor="white")
                fig.text(0.055, 0.945, f"{project['name']} · {title}", fontsize=18,
                         fontproperties=font, weight="bold", color="#233c4c")
                fig.text(0.945, 0.945, f"修订 v{project['current_version']}", ha="right",
                         fontsize=13, fontproperties=font, color="#233c4c")
                fig.text(0.055, 0.91, note, fontsize=8, fontproperties=font, color="#668093")
                if page_rows:
                    ax = fig.add_axes([0.055, 0.12, 0.89, 0.75])
                    ax.axis("off")
                    table_height = min(0.75, (len(page_rows) + 1) * 0.035)
                    table = ax.table(cellText=page_rows, colLabels=columns, colWidths=widths,
                                     bbox=[0, 1 - table_height / 0.75, 1, table_height / 0.75],
                                     cellLoc="left", colLoc="left")
                    table.auto_set_font_size(False)
                    table.set_fontsize(6.5)
                    for cell in table.get_celld().values():
                        cell.get_text().set_fontproperties(font)
                        cell.set_edgecolor("#d5e0e7")
                        cell.set_linewidth(0.35)
                else:
                    fig.text(0.055, 0.82, f"当前修订没有已定义的{title}条目。",
                             fontsize=12, fontproperties=font, color="#334b5b")
                item_range = (f"{start + 1}–{min(start + 36, len(schedule_rows))} / {len(schedule_rows)}"
                              if schedule_rows else "0 项")
                fig.text(0.945, 0.045,
                         f"Project {project['id']}  ·  STEP SHA-256 {step_sha256}  ·  {item_range}  ·  第 {page_number}/{page_count} 页",
                         ha="right", fontsize=6.5, fontproperties=font, color="#71899a")
                pdf.savefig(fig)
                plt.close(fig)
                page_number += 1

        for start in range(0, len(annotation_rows), 6):
            page_rows = annotation_rows[start:start + 6]
            fig = plt.figure(figsize=(16.54, 11.69), facecolor="white")
            fig.text(0.055, 0.945, f"{project['name']} · 局部公差与 GD&T 来源索引", fontsize=18,
                     fontproperties=font, weight="bold", color="#233c4c")
            fig.text(0.945, 0.945, f"修订 v{project['current_version']}", ha="right",
                     fontsize=13, fontproperties=font, color="#233c4c")
            fig.text(0.055, 0.91, "仅记录用户指定值与来源；目标按当前特征参数 ID 引用，不构成 GD&T 验算或制造放行。",
                     fontsize=8, fontproperties=font, color="#668093")
            ax = fig.add_axes([0.055, 0.12, 0.89, 0.75])
            ax.axis("off")
            table_height = min(0.75, (len(page_rows) + 1) * 0.11)
            table = ax.table(cellText=page_rows, colLabels=["目标参数", "标注值", "基准引用", "来源", "STEP映射"],
                             colWidths=[0.28, 0.12, 0.16, 0.27, 0.17],
                             bbox=[0, 1 - table_height / 0.75, 1, table_height / 0.75],
                             cellLoc="left", colLoc="left")
            table.auto_set_font_size(False)
            table.set_fontsize(7)
            for cell in table.get_celld().values():
                cell.get_text().set_fontproperties(font)
                cell.set_edgecolor("#d5e0e7")
                cell.set_linewidth(0.35)
            fig.text(0.945, 0.045,
                     f"Project {project['id']} · STEP SHA-256 {step_sha256} · {start + 1}–{start + len(page_rows)} / {len(annotation_rows)} · 第 {page_number}/{page_count} 页",
                     ha="right", fontsize=6.5, fontproperties=font, color="#71899a")
            pdf.savefig(fig)
            plt.close(fig)
            page_number += 1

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
                              f"Project {project['id']}  ·  STEP SHA-256 {step_sha256}  ·  第 {page_number}/{page_count} 页",
                              ha="right", fontsize=6.5, fontproperties=font, color="#71899a")
            pdf.savefig(continuation)
            plt.close(continuation)
            page_number += 1

        for start in range(0, len(approvals), 12):
            page_rows = [[item["actor"], item["created_at"], f"v{item['design_version']}",
                          f"±{item['tolerance_mm']:g} mm" if item.get("tolerance_mm") is not None else "未指定",
                          item["drawing_sha256"][:32] + "\n" + item["drawing_sha256"][32:],
                          item["step_sha256"][:32] + "\n" + item["step_sha256"][32:]]
                         for item in approvals[start:start + 12]]
            fig = plt.figure(figsize=(16.54, 11.69), facecolor="white")
            fig.text(0.055, 0.945, f"{project['name']} · 设计评审批准记录", fontsize=18,
                     fontproperties=font, weight="bold", color="#233c4c")
            fig.text(0.945, 0.945, f"修订 v{project['current_version']}", ha="right",
                     fontsize=13, fontproperties=font, color="#233c4c")
            fig.text(0.055, 0.91, "批准范围为该修订工程图的设计评审；这是登录账户操作记录，不是数字签名或制造放行。",
                     fontsize=8, fontproperties=font, color="#875b43")
            ax = fig.add_axes([0.055, 0.12, 0.89, 0.72])
            ax.axis("off")
            table = ax.table(cellText=page_rows,
                             colLabels=["批准人", "时间 UTC", "修订", "一般线性公差", "工程图内容 SHA-256", "STEP SHA-256"],
                             colWidths=[0.12, 0.2, 0.08, 0.13, 0.23, 0.24],
                             bbox=[0, 1 - min(0.72, (len(page_rows) + 1) * 0.052) / 0.72,
                                   1, min(0.72, (len(page_rows) + 1) * 0.052) / 0.72],
                             cellLoc="left", colLoc="left")
            table.auto_set_font_size(False)
            table.set_fontsize(6.5)
            for cell in table.get_celld().values():
                cell.get_text().set_fontproperties(font)
                cell.set_edgecolor("#d5e0e7")
                cell.set_linewidth(0.35)
            fig.text(0.945, 0.045,
                     f"Project {project['id']} · 已绑定实际 STEP 与工程图内容摘要 · 第 {page_number}/{page_count} 页",
                     ha="right", fontsize=6.5, fontproperties=font, color="#71899a")
            pdf.savefig(fig)
            plt.close(fig)
            page_number += 1
    if page_number != page_count + 1:
        raise ValueError("工程图页码与实际页数不一致")
    return stream.getvalue()
