"""Deterministic checks; engineering validation remains explicitly incomplete."""
from itertools import combinations
import math

from .domain import Project, SOLID_ROOT_TYPES


def overlap(a, b) -> bool:
    return all(a[0][axis] < b[1][axis] - 1e-7 and b[0][axis] < a[1][axis] - 1e-7 for axis in range(3))


def component_box(p):
    return ([p[axis] for axis in ("x", "y", "z")], [p[a] + p[d] for a, d in zip(("x", "y", "z"), ("length", "width", "height"))])


def _cnc_checks(project: Project) -> list[dict]:
    checks = []
    stock = next(feature for feature in project.features if feature.type == "stock")
    s = stock.parameters
    geometry = project.geometry or {}
    exact = geometry.get("exact", {})
    geometry_valid = bool(exact.get("valid")) and geometry.get("design_version") == project.current_version

    def add(rule_id, ok, feature_ids, message, suggestion):
        status = "not_checked" if ok is None else "pass" if ok else "fail"
        checks.append({"rule_id": rule_id, "category": "empirical_dfm", "status": status,
                       "severity": "info" if ok else "warning" if ok is None else "error",
                       "feature_ids": feature_ids, "position": None, "message": message,
                       "suggestion": suggestion, "design_version": project.current_version,
                       "rule_set_id": project.rule_set.rule_set_id, "rule_set_version": project.rule_set.version})

    add("geometry.exact_solid", exact.get("valid") if geometry.get("design_version") == project.current_version else None,
        [stock.feature_id], "OCCT 毛坯及加工实体有效" if exact.get("valid") else "尚无有效的同版 OCCT 实体", "修复 CAD 诊断后重算")
    for feature in project.features:
        p = feature.parameters
        if feature.type == "pocket":
            wall_ok = (p["x"] >= p["min_wall_thickness"] and p["y"] >= p["min_wall_thickness"]
                       and p["x"] + p["length"] <= s["length"] - p["min_wall_thickness"]
                       and p["y"] + p["width"] <= s["width"] - p["min_wall_thickness"]
                       and p["depth"] < s["height"])
            add("cnc.pocket_wall", wall_ok if geometry_valid else None, [feature.feature_id, stock.feature_id],
                f"腔槽保留至少 {p['min_wall_thickness']:g} mm 周边材料和正底厚", "调整腔槽位置、尺寸或深度")
            add("cnc.pocket_tool_reach", p["tool_length"] >= p["depth"] if geometry_valid else None,
                [feature.feature_id], f"刀具刃长 {p['tool_length']:g} mm / 腔深 {p['depth']:g} mm", "加长刀具或减小腔深")
            radius_ok = p["corner_radius"] + 1e-7 >= p["tool_diameter"] / 2
            add("cnc.pocket_internal_corner", radius_ok if geometry_valid else None, [feature.feature_id],
                f"内角半径 {p['corner_radius']:g} mm / 刀具半径 {p['tool_diameter'] / 2:g} mm", "增大内角半径或减小刀具直径")
            add("cnc.pocket_tool_fit", min(p["length"], p["width"]) >= p["tool_diameter"] if geometry_valid else None,
                [feature.feature_id], "刀具直径适合腔槽平面尺寸", "增大腔槽或减小刀具直径")
        elif feature.type == "counterbore":
            radius = max(p["hole_diameter"], p["counterbore_diameter"]) / 2
            edge_ok = (p["x"] - radius >= p["min_edge_distance"]
                       and p["y"] - radius >= p["min_edge_distance"]
                       and p["x"] + radius <= s["length"] - p["min_edge_distance"]
                       and p["y"] + radius <= s["width"] - p["min_edge_distance"])
            reach_ok = p["depth"] <= s["height"] and p["tool_length"] >= p["depth"]
            add("cnc.hole_reach", reach_ok if geometry_valid else None, [feature.feature_id],
                f"钻孔深度 {p['depth']:g} mm / 刀具刃长 {p['tool_length']:g} mm；等于毛坯高度为通孔", "调整孔深或刀具刃长")
            add("cnc.hole_edge_distance", edge_ok if geometry_valid else None, [feature.feature_id, stock.feature_id],
                f"孔边至少保留 {p['min_edge_distance']:g} mm 毛坯边距", "移动孔位或调整孔径")
            add("cnc.counterbore_access", (p["counterbore_diameter"] == 0 or p["counterbore_depth"] < p["depth"]) if geometry_valid else None,
                [feature.feature_id], "沉孔深度低于钻孔深度", "减小沉孔深度")
    add("cnc.process_limits", None, [stock.feature_id],
        "未检查工件装夹、切削参数、刀路碰撞、表面粗糙度、毛刺或材料切削数据", "由加工工程师检查装夹、刀路及材料工艺参数")
    return checks


def _sheet_metal_checks(project: Project) -> list[dict]:
    checks = []
    blank = next(feature for feature in project.features if feature.type == "sheet_blank")
    b = blank.parameters
    geometry = project.geometry or {}
    exact = geometry.get("exact", {})
    geometry_valid = bool(exact.get("valid")) and geometry.get("design_version") == project.current_version

    def add(rule_id, ok, feature_ids, message, suggestion):
        status = "not_checked" if ok is None else "pass" if ok else "fail"
        checks.append({"rule_id": rule_id, "category": "empirical_dfm", "status": status,
                       "severity": "info" if ok else "warning" if ok is None else "error",
                       "feature_ids": feature_ids, "position": None, "message": message,
                       "suggestion": suggestion, "design_version": project.current_version,
                       "rule_set_id": project.rule_set.rule_set_id, "rule_set_version": project.rule_set.version})

    add("geometry.exact_solid", exact.get("valid") if geometry.get("design_version") == project.current_version else None,
        [blank.feature_id], "OCCT 钣金毛坯与折弯实体有效" if exact.get("valid") else "尚无有效的同版 OCCT 实体", "修复 CAD 诊断后重算")
    add("sheet.blank_thickness", b["thickness"] < min(b["length"], b["width"]), [blank.feature_id],
        f"板厚 {b['thickness']:g} mm 小于平面尺寸", "检查板厚与板面尺寸输入")
    for feature in project.features:
        p = feature.parameters
        if feature.type == "flange":
            edge_length = b["length"] if p["side"] in ("front", "back") else b["width"]
            relief_ok = (p["corner_relief"] >= p["inside_radius"] + b["thickness"]
                         and p["position"] >= p["corner_relief"]
                         and p["position"] + p["length"] <= edge_length - p["corner_relief"])
            add("sheet.flange_relief", relief_ok if geometry_valid else None, [feature.feature_id, blank.feature_id],
                f"法兰两端保留至少 {p['corner_relief']:g} mm 角部避让", "缩短/移动法兰或增加角部避让")
            add("sheet.bend_geometry", p["inside_radius"] > 0 if geometry_valid else None, [feature.feature_id],
                f"内弯半径 {p['inside_radius']:g} mm，板厚 {b['thickness']:g} mm；实体按恒厚圆柱弯曲构造",
                "确认弯曲半径符合材料和设备要求")
        elif feature.type == "sheet_cutout":
            radius = p["length"] / 2 if p["shape"] == "hole" else 0
            x_min, x_max = ((p["x"] - radius, p["x"] + radius) if radius else (p["x"], p["x"] + p["length"]))
            y_min, y_max = ((p["y"] - radius, p["y"] + radius) if radius else (p["y"], p["y"] + p["width"]))
            edge_ok = (x_min >= p["min_edge_distance"] and y_min >= p["min_edge_distance"]
                       and x_max <= b["length"] - p["min_edge_distance"]
                       and y_max <= b["width"] - p["min_edge_distance"])
            add("sheet.cutout_edge_distance", edge_ok if geometry_valid else None, [feature.feature_id, blank.feature_id],
                f"孔/槽边缘距板边至少 {p['min_edge_distance']:g} mm", "移动或缩小孔/槽并检查折弯区避让")
    pattern = geometry.get("flat_pattern")
    pattern_ok = None
    pattern_message = "缺少与当前设计版本绑定的可用 DXF 展开图"
    if geometry_valid and isinstance(pattern, dict) and pattern.get("design_version") == project.current_version:
        if pattern.get("status") == "available":
            expected_source = project.spec.sheet_metal_bend_data.model_dump(mode="json") if project.spec.sheet_metal_bend_data else None
            pattern_ok = (pattern.get("file_name") == "model.dxf" and type(pattern.get("size")) is int
                          and pattern["size"] > 0 and pattern.get("source") == expected_source)
            allowances = pattern.get("bend_allowances", [])
            pattern_ok = pattern_ok and all(math.isclose(
                bend["allowance_mm"], math.pi / 2 * (bend["inside_radius_mm"] + bend["k_factor"] * bend["thickness_mm"]),
                rel_tol=1e-10, abs_tol=1e-10) for bend in allowances)
            if pattern_ok:
                pattern_message = (f"DXF 与设计修订 {project.current_version} 绑定；折弯展开量按记录来源中的 K 因子计算"
                                   if allowances else f"DXF 与设计修订 {project.current_version} 绑定；当前无折弯")
        elif pattern.get("status") == "invalid_data":
            pattern_ok = False
            pattern_message = "折弯来源中的材料牌号、板厚或内弯半径与当前设计不一致"
        elif pattern.get("status") == "overlap":
            pattern_ok = False
            pattern_message = "同一板边上的法兰展开区间重叠，不能生成可用下料图"
    add("sheet.flat_pattern", pattern_ok, [blank.feature_id] + [feature.feature_id for feature in project.features if feature.type == "flange"],
        pattern_message, "补齐来源并使材料牌号、板厚和内弯半径与当前设计一致")
    add("sheet.forming_limits", None, [blank.feature_id],
        "未验证回弹、裂纹、最小成形半径、压料/模具与材料状态；K 因子来源未做独立试验确认",
        "由材料供应商和折弯工艺工程师确认")
    return checks


def _fdm_checks(project: Project) -> list[dict]:
    geometry = project.geometry or {}
    exact = geometry.get("exact", {})
    geometry_valid = bool(exact.get("valid")) and geometry.get("design_version") == project.current_version
    settings = project.spec.fdm_print
    printed = geometry.get("fdm_print", {})
    print_valid = geometry_valid and printed.get("design_version") == project.current_version
    checks = []

    def add(rule_id, ok, feature_ids, message, suggestion):
        status = "not_checked" if ok is None else "pass" if ok else "fail"
        checks.append({"rule_id": rule_id, "category": "empirical_dfm", "status": status,
                       "severity": "info" if ok else "warning" if ok is None else "error",
                       "feature_ids": feature_ids, "position": None, "message": message,
                       "suggestion": suggestion, "design_version": project.current_version,
                       "rule_set_id": project.rule_set.rule_set_id, "rule_set_version": project.rule_set.version})

    add("geometry.exact_solid", exact.get("valid") if geometry_valid else None, [],
        "FDM 零件的 OCCT 实体有效" if geometry_valid else "尚无有效的同版 OCCT 实体", "修复 CAD 诊断后重算")
    add("fdm.orientation", printed.get("orientation") == settings.orientation if print_valid else None, [],
        f"打印 STL 使用 {settings.orientation} 姿态并落在构建平面", "重新计算打印网格")
    bounds = printed.get("build_bbox", {})
    size = [bounds["max"][axis] - bounds["min"][axis] for axis in range(3)] if bounds else None
    if not print_valid or settings.build_volume_mm is None or size is None:
        envelope_ok = None
        envelope_message = "未提供打印设备构建体积，或当前没有有效的同版打印包围盒"
    else:
        volume = settings.build_volume_mm
        envelope_ok = all(actual <= allowed + 1e-7 for actual, allowed in zip(size, (volume.length, volume.width, volume.height)))
        envelope_message = f"打印包围盒 {size[0]:g} × {size[1]:g} × {size[2]:g} mm / 设备 {volume.length:g} × {volume.width:g} × {volume.height:g} mm"
    add("fdm.build_envelope", envelope_ok, [], envelope_message, "调整打印姿态或提供匹配的设备包络")

    wall_features = []
    detail_features = []
    for feature in project.features:
        p = feature.parameters
        if feature.type == "shell":
            wall_features.extend(((feature.feature_id, p["wall_thickness"]), (feature.feature_id, p["floor_thickness"])))
        elif feature.type == "rib":
            wall_features.append((feature.feature_id, p["thickness"]))
            detail_features.append((feature.feature_id, p["thickness"]))
        elif feature.type == "boss":
            wall_features.append((feature.feature_id, (p["outer_diameter"] - p["hole_diameter"]) / 2))
            detail_features.extend(((feature.feature_id, p["hole_diameter"]), (feature.feature_id, p["outer_diameter"])))
        elif feature.type == "opening":
            detail_features.extend(((feature.feature_id, p["width"]), (feature.feature_id, p["height"])))
    if settings.minimum_wall_thickness_mm is None or not wall_features:
        wall_ok = None
        wall_message = "缺少最小壁厚阈值或当前实体没有可检查的参数化壁厚"
    else:
        wall_ok = all(thickness + 1e-7 >= settings.minimum_wall_thickness_mm for _, thickness in wall_features) if geometry_valid else None
        wall_message = f"可参数化壁厚最小值 {min(value for _, value in wall_features):g} mm / 要求 {settings.minimum_wall_thickness_mm:g} mm"
    add("fdm.minimum_wall", wall_ok, list(dict.fromkeys(feature_id for feature_id, _ in wall_features)), wall_message,
        "增大相关壁厚或降低用户配置的阈值；本检查只覆盖参数化特征中的已知壁厚")

    if settings.minimum_feature_size_mm is None or not detail_features:
        detail_ok = None
        detail_message = "缺少最小细节阈值或当前实体没有可检查的参数化细节"
    else:
        detail_ok = all(size + 1e-7 >= settings.minimum_feature_size_mm for _, size in detail_features) if geometry_valid else None
        detail_message = f"已知参数化细节最小尺寸 {min(value for _, value in detail_features):g} mm / 要求 {settings.minimum_feature_size_mm:g} mm"
    add("fdm.minimum_feature", detail_ok, list(dict.fromkeys(feature_id for feature_id, _ in detail_features)), detail_message,
        "增大相关细节或降低用户配置的阈值；该项不提取任意 B-rep 薄区")

    if settings.max_overhang_from_vertical_degrees is None or printed.get("support_required") is None:
        support_ok = None
        support_message = "未配置悬垂角阈值，无法判断是否需要支撑"
    else:
        support_ok = not printed["support_required"] if print_valid else None
        count = printed.get("unsupported_triangle_count")
        support_message = ("当前三角网格未检测到超过阈值的向下悬垂面" if count == 0 else
                           f"检测到 {count} 个超出 {settings.max_overhang_from_vertical_degrees:g}° 阈值的向下三角面，需要支撑")
    add("fdm.support_requirement", support_ok, [], support_message,
        "调整打印姿态或在外部切片器中添加支撑；本程序不生成支撑结构")
    add("fdm.process_limits", None, [], "未验证层高、喷嘴/材料组合、收缩、各向异性、翘曲或切片器设置",
        "由打印工程师确认设备、材料和切片参数")
    return checks


def _part_process_scope_checks(project: Project, checks: list[dict]) -> list[dict]:
    process_names = {"injection_molding": "注塑", "cnc": "CNC", "sheet_metal": "钣金", "fdm": "FDM"}
    instances = {}
    for instance in project.instances:
        instances.setdefault(instance.definition_id, []).append(instance.instance_id)
    exports = {item["instance_id"]: item for item in (project.geometry or {}).get("part_fdm_exports", [])}
    sheet_exports = {item["instance_id"]: item for item in (project.geometry or {}).get("part_sheet_exports", [])}
    geometry = project.geometry or {}
    exact = geometry.get("exact", {})
    geometry_valid = bool(exact.get("valid")) and geometry.get("design_version") == project.current_version

    def add_part_check(rule_id, ok, instance_id, message, suggestion, feature_ids=None):
        status = "not_checked" if ok is None else "pass" if ok else "fail"
        checks.append({
            "rule_id": rule_id, "category": "empirical_dfm", "status": status,
            "severity": "info" if ok else "warning" if ok is None else "error",
            "feature_ids": feature_ids or [instance_id], "position": None, "message": message,
            "suggestion": suggestion, "design_version": project.current_version,
            "rule_set_id": project.rule_set.rule_set_id, "rule_set_version": project.rule_set.version,
        })

    for definition in project.part_definitions:
        if definition.manufacturing is None:
            continue
        cnc_features = [feature for feature in project.features
                        if feature.target_definition_id == definition.definition_id
                        and feature.type in ("pocket", "counterbore")]
        if definition.manufacturing.process == "cnc" and cnc_features:
            for instance_id in instances.get(definition.definition_id, []):
                for feature in cnc_features:
                    p = feature.parameters
                    refs = [feature.feature_id, instance_id]
                    if feature.type == "pocket":
                        add_part_check("cnc.part_pocket_tool_reach",
                                       p["tool_length"] >= p["depth"] if geometry_valid else None, instance_id,
                                       f"刀具刃长 {p['tool_length']:g} mm / 腔深 {p['depth']:g} mm",
                                       "加长刀具或减小腔深", refs)
                        add_part_check("cnc.part_pocket_internal_corner",
                                       p["corner_radius"] + 1e-7 >= p["tool_diameter"] / 2, instance_id,
                                       f"内角半径 {p['corner_radius']:g} mm / 刀具半径 {p['tool_diameter'] / 2:g} mm",
                                       "增大内角半径或减小刀具直径", refs)
                        add_part_check("cnc.part_pocket_tool_fit",
                                       min(p["length"], p["width"]) >= p["tool_diameter"], instance_id,
                                       "刀具直径适合腔槽平面尺寸", "增大腔槽或减小刀具直径", refs)
                        add_part_check("cnc.part_pocket_edge_stock", None, instance_id,
                                       "导入件源边界未提供可靠的局部毛坯余量检查",
                                       "由加工工程师确认零件边缘和底部保留材料", refs)
                    else:
                        add_part_check("cnc.part_hole_tool_reach",
                                       p["tool_length"] >= p["depth"] if geometry_valid else None, instance_id,
                                       f"刀具刃长 {p['tool_length']:g} mm / 钻孔深度 {p['depth']:g} mm",
                                       "加长刀具或减小孔深", refs)
                        add_part_check("cnc.part_counterbore_access",
                                       p["counterbore_diameter"] == 0 or p["counterbore_depth"] < p["depth"],
                                       instance_id, "沉孔深度低于钻孔深度", "减小沉孔深度", refs)
                        add_part_check("cnc.part_hole_edge_distance", None, instance_id,
                                       "导入件孔边到外轮廓的距离尚未验证",
                                       "由加工工程师确认孔边距", refs)
                add_part_check("cnc.part_process_limits", None, instance_id,
                               "未验证装夹、刀路碰撞、切削参数、表面质量或材料切削数据",
                               "由加工工程师检查刀路、装夹和材料工艺参数")
            continue
        sheet_blank = next((feature for feature in project.features
                            if feature.target_definition_id == definition.definition_id
                            and feature.type == "sheet_blank"), None)
        if definition.manufacturing.process == "sheet_metal" and sheet_blank is not None:
            blank = sheet_blank.parameters
            sheet_features = [feature for feature in project.features
                              if feature.target_definition_id == definition.definition_id]
            for instance_id in instances.get(definition.definition_id, []):
                pattern = sheet_exports.get(instance_id, {}).get("flat_pattern")
                pattern_status = pattern.get("status") if isinstance(pattern, dict) else None
                pattern_ok = (pattern_status == "available" if pattern_status in ("available", "invalid_data", "overlap")
                              else None)
                pattern_message = ("同版零件展开 DXF 已生成并通过来源匹配"
                                   if pattern_status == "available" else
                                   "折弯数据来源与板材参数不匹配" if pattern_status == "invalid_data" else
                                   "同一板边上的折弯区间重叠" if pattern_status == "overlap" else
                                   "缺少折弯时不要求 K 因子；有折弯时需要匹配的来源记录")
                add_part_check("sheet.part_flat_pattern", pattern_ok, instance_id, pattern_message,
                               "填写匹配的板材牌号、板厚、内弯半径和来源 K 因子", [sheet_blank.feature_id, instance_id])
                add_part_check("sheet.part_blank_geometry",
                               blank["thickness"] < min(blank["length"], blank["width"]) if geometry_valid else None,
                               instance_id, "显式参数化平板的板厚小于长宽",
                               "检查用户输入的板长、板宽和板厚", [sheet_blank.feature_id, instance_id])
                for feature in sheet_features:
                    p = feature.parameters
                    refs = [feature.feature_id, instance_id]
                    if feature.type == "flange":
                        edge = blank["length"] if p["side"] in ("front", "back") else blank["width"]
                        relief_ok = (p["corner_relief"] >= p["inside_radius"] + blank["thickness"]
                                     and p["position"] >= p["corner_relief"]
                                     and p["position"] + p["length"] <= edge - p["corner_relief"])
                        add_part_check("sheet.part_flange_relief", relief_ok if geometry_valid else None,
                                       instance_id, "法兰长度与角部避让符合当前平板边界",
                                       "缩短法兰或增加两端角部避让", refs)
                    elif feature.type == "sheet_cutout":
                        radius = p["length"] / 2 if p["shape"] == "hole" else 0
                        x_min, x_max = ((p["x"] - radius, p["x"] + radius) if radius else
                                        (p["x"], p["x"] + p["length"]))
                        y_min, y_max = ((p["y"] - radius, p["y"] + radius) if radius else
                                        (p["y"], p["y"] + p["width"]))
                        edge_ok = (x_min >= p["min_edge_distance"] and y_min >= p["min_edge_distance"]
                                   and x_max <= blank["length"] - p["min_edge_distance"]
                                   and y_max <= blank["width"] - p["min_edge_distance"])
                        add_part_check("sheet.part_cutout_edge_distance", edge_ok if geometry_valid else None,
                                       instance_id, "孔/槽边缘距显式平板边界满足用户阈值",
                                       "移动或缩小孔/槽", refs)
                add_part_check("sheet.part_forming_limits", None, instance_id,
                               "未验证回弹、裂纹、最小成形半径、模具和材料状态",
                               "由材料供应商和折弯工艺工程师确认")
            continue
        if definition.manufacturing.process == "fdm":
            settings = project.spec.fdm_print
            for instance_id in instances.get(definition.definition_id, []):
                exported = exports.get(instance_id)
                if exported is None:
                    continue
                bounds = exported["build_bbox"]
                size = [bounds["max"][axis] - bounds["min"][axis] for axis in range(3)]
                volume = settings.build_volume_mm
                if volume is None:
                    envelope_ok = None
                    envelope_message = "未提供打印设备构建体积"
                else:
                    envelope_ok = all(actual <= allowed + 1e-7 for actual, allowed in zip(
                        size, (volume.length, volume.width, volume.height)))
                    envelope_message = (f"{definition.name} 的定向 STL 包围盒 {size[0]:g} × {size[1]:g} × {size[2]:g} mm；"
                                        f"设备 {volume.length:g} × {volume.width:g} × {volume.height:g} mm")
                add_part_check("fdm.part_build_envelope", envelope_ok, instance_id, envelope_message,
                               "调整打印姿态或增大用户提供的设备包络")
                support = exported.get("support_required")
                support_ok = None if support is None else not support
                support_message = ("未提供最大悬垂角阈值" if support is None else
                                   "该零件网格未检测到超过用户阈值的向下悬垂面" if not support else
                                   f"该零件检测到 {exported.get('unsupported_triangle_count', 0)} 个需要支撑的向下三角面")
                add_part_check("fdm.part_support_requirement", support_ok, instance_id, support_message,
                               "调整打印姿态或在外部切片器中处理支撑；本程序不生成支撑")
                add_part_check("fdm.part_process_limits", None, instance_id,
                               "未验证任意 B-rep 的薄壁/细节、切片参数、材料各向异性或翘曲",
                               "由打印工程师检查切片设置并试制确认")
        if definition.source_part_id is not None and definition.manufacturing.process == project.spec.process:
            continue
        if definition.import_id is not None:
            reason = "STEP 导入实体只有 B-rep 几何，没有当前工艺的参数化特征"
        else:
            active = process_names.get(project.spec.process, "未指定")
            reason = f"该零件选择了{process_names[definition.manufacturing.process]}，项目 CAD/规则当前按{active}工艺重算"
        checks.append({
            "rule_id": "manufacturing.part_process_scope", "category": "empirical_dfm",
            "status": "not_checked", "severity": "warning",
            "feature_ids": definition.source_feature_ids or instances.get(definition.definition_id, []),
            "position": None,
            "message": f"{definition.name}：{reason}；已保存材料快照，但工艺专属规则和输出未验证",
            "suggestion": "将该零件导入对应工艺项目并建立原生参数化特征，再执行对应工艺检查和文件导出",
            "design_version": project.current_version, "rule_set_id": project.rule_set.rule_set_id,
            "rule_set_version": project.rule_set.version,
        })
    grouped_features = {}
    feature_by_id = {feature.feature_id: feature for feature in project.features}
    for feature in project.features:
        group_id = feature.parameters.get("channel_group_id", "")
        if not group_id:
            continue
        pending = list(feature.depends_on)
        visited = set()
        roots = set()
        while pending:
            dependency_id = pending.pop()
            if dependency_id in visited:
                continue
            visited.add(dependency_id)
            dependency = feature_by_id.get(dependency_id)
            if dependency is None:
                continue
            if dependency.type in ("shell", "stock", "sheet_blank", *SOLID_ROOT_TYPES):
                roots.add(dependency_id)
            else:
                pending.extend(dependency.depends_on)
        if len(roots) == 1:
            grouped_features.setdefault((group_id, next(iter(roots))), []).append(feature)
    geometry = project.geometry or {}
    geometry_valid = geometry.get("design_version") == project.current_version and geometry.get("exact", {}).get("valid") is True
    reports = {(item["channel_group_id"], item["part_id"]): item for item in geometry.get("channel_checks", [])}
    for (group_id, part_id), features in grouped_features.items():
        patterned = any(feature.type in ("pattern", "mirror")
                        and feature.parameters.get("target_feature_id") in {item.feature_id for item in features}
                        for feature in project.features)
        report = reports.get((group_id, part_id)) if geometry_valid and not patterned else None
        status = "pass" if report and report["status"] == "connected" else (
            "fail" if report and report["status"] == "disconnected" else "not_checked")
        count = report.get("connected_component_count") if report else None
        message = (f"零件 {part_id} 的通道组 {group_id} 由阵列/镜像产生副本；当前连通性结果不覆盖副本"
                   if patterned else
                   f"零件 {part_id} 的通道组 {group_id} 切除体积形成 {count} 个连通空腔；入口/出口与外部连通性未检查"
                   if count is not None else
                   f"零件 {part_id} 的通道组 {group_id} 缺少当前修订的精确连通性结果")
        checks.append({
            "rule_id": "geometry.channel_cut_connectivity", "category": "geometry", "status": status,
            "severity": "info" if status == "pass" else "error" if status == "fail" else "warning",
            "feature_ids": [feature.feature_id for feature in features], "position": None,
            "message": message,
            "suggestion": "检查切除位置、方向与交汇处；还须单独确认各端口是否通到外部",
            "design_version": project.current_version, "rule_set_id": project.rule_set.rule_set_id,
            "rule_set_version": project.rule_set.version,
        })
        external_count = report.get("external_port_count") if report else None
        expected_count = report.get("expected_port_count") if report else None
        external_status = ("not_checked" if patterned or external_count is None or expected_count is None
                           else "pass" if external_count == expected_count else "fail")
        external_message = (f"零件 {part_id} 的通道组 {group_id} 含阵列/镜像副本，端口数量未验证"
                            if patterned else
                            f"零件 {part_id} 的通道组 {group_id} 检出 {external_count} 个对外开口；尚未设置目标数量"
                            if external_count is not None and expected_count is None else
                            f"零件 {part_id} 的通道组 {group_id} 检出 {external_count} 个对外开口，目标为 {expected_count} 个"
                            if external_count is not None else
                            f"零件 {part_id} 的通道组 {group_id} 当前无法确定对外开口数量")
        checks.append({
            "rule_id": "geometry.channel_external_port_count", "category": "geometry",
            "status": external_status,
            "severity": "info" if external_status == "pass" else "error" if external_status == "fail" else "warning",
            "feature_ids": [feature.feature_id for feature in features], "position": None,
            "message": external_message,
            "suggestion": "为该通道组设置目标端口数量，并确认各开口用途",
            "design_version": project.current_version, "rule_set_id": project.rule_set.rule_set_id,
            "rule_set_version": project.rule_set.version,
        })
        port_targets = [feature for feature in features if feature.parameters.get("channel_port_id")]
        measurements = {item["port_id"]: item for item in (report or {}).get("port_measurements", [])}
        if not port_targets:
            checks.append({
                "rule_id": "geometry.channel_interface_dimensions", "category": "geometry",
                "status": "not_checked", "severity": "warning",
                "feature_ids": [feature.feature_id for feature in features], "position": None,
                "message": f"零件 {part_id} 的通道组 {group_id} 尚未绑定口径或承口目标尺寸",
                "suggestion": "为唯一来源特征设置端口 ID 和目标孔径/承口尺寸",
                "design_version": project.current_version, "rule_set_id": project.rule_set.rule_set_id,
                "rule_set_version": project.rule_set.version,
            })
        for feature in port_targets:
            port_id = feature.parameters["channel_port_id"]
            measurement = measurements.get(port_id)
            dimension_status = ("not_checked" if patterned or not measurement else measurement["status"])
            actual = (f"孔径 {measurement.get('bore_diameter_mm')} mm、承口 {measurement.get('seat_diameter_mm')} × "
                      f"{measurement.get('seat_length_mm')} mm" if measurement and measurement.get("bore_diameter_mm") is not None
                      else "无法唯一定位此特征对应的外部开口和圆柱面")
            target_parts = []
            for key, label in (("channel_bore_diameter_target_mm", "孔径"),
                               ("channel_seat_diameter_target_mm", "承口直径"),
                               ("channel_seat_length_target_mm", "承口长度")):
                value = feature.parameters.get(key)
                if value is not None:
                    target_parts.append(f"{label} {value:g} mm")
            source_index = measurement["source_index"] if measurement else feature.feature_id
            checks.append({
                "rule_id": "geometry.channel_interface_dimensions", "category": "geometry",
                "status": dimension_status,
                "severity": "info" if dimension_status == "pass" else "error" if dimension_status == "fail" else "warning",
                "feature_ids": [feature.feature_id], "position": measurement.get("center_mm") if measurement else None,
                "message": (f"端口 {port_id}（来源 {source_index}）：实测{actual}；目标{'、'.join(target_parts)}"
                            if measurement or target_parts else f"端口 {port_id}：{actual}"),
                "suggestion": "确认当前修订的 B-rep 投影唯一；歧义时拆分来源特征或重新建模",
                "design_version": project.current_version, "rule_set_id": project.rule_set.rule_set_id,
                "rule_set_version": project.rule_set.version,
            })
    return checks


def run_checks(project: Project) -> list[dict]:
    inactive = project.inactive_definition_ids
    project = project.model_copy(update={"features": project.active_features,
        "rollback_before_feature_id": None,
        "part_definitions": [item for item in project.part_definitions if item.definition_id not in inactive],
        "instances": [item for item in project.instances if item.definition_id not in inactive]})
    checks = []
    if not project.features and not project.step_imports:
        return checks
    if project.spec.process == "cnc" and any(feature.type == "stock" for feature in project.features):
        return _part_process_scope_checks(project, _cnc_checks(project))
    if project.spec.process == "sheet_metal" and any(feature.type == "sheet_blank" and feature.target_definition_id is None
                                                       for feature in project.features):
        return _part_process_scope_checks(project, _sheet_metal_checks(project))
    if project.spec.process == "fdm":
        return _part_process_scope_checks(project, _fdm_checks(project))
    shell = next((f for f in project.features if f.type == "shell"), None)
    if shell is None:
        exact = (project.geometry or {}).get("exact", {})

        def add(rule_id, ok, ids, message, suggestion="", category="geometry", position=None, severity=None):
            status = "not_checked" if ok is None else "pass" if ok else "fail"
            checks.append({"rule_id": rule_id, "category": category, "status": status,
                           "severity": severity or ("info" if ok else "warning" if ok is None else "error"),
                           "feature_ids": ids, "position": position, "message": message,
                           "suggestion": suggestion, "design_version": project.current_version,
                           "rule_set_id": project.rule_set.rule_set_id, "rule_set_version": project.rule_set.version})

        generated_solid = any(feature.type in SOLID_ROOT_TYPES
                              and feature.parameters.get("operation", "add") == "add"
                              and feature.target_definition_id is None and not feature.depends_on
                              for feature in project.features)
        add("geometry.exact_solid", bool(exact.get("valid")) and exact.get("solid_count", 0) > 0, [],
            "OCCT 参数化零件实体有效" if generated_solid and exact.get("valid")
            else "OCCT 导入装配实体有效" if exact.get("valid")
            else "尚无有效的 OCCT 实体", "修复 CAD 诊断")
        for pair in (project.geometry or {}).get("clearances", []):
            distance = pair["distance_mm"]
            add("geometry.exact_clearance", distance + 1e-6 >= project.spec.min_clearance, pair["feature_ids"],
                f"{' / '.join(pair['part_ids'])} 的 OCCT 最短距离 {distance:.4g} mm；要求 {project.spec.min_clearance:g} mm",
                "移动零件并确认连接处间隙")
        for pair in (project.geometry or {}).get("interferences", []):
            add("geometry.exact_interference", pair["volume_mm3"] <= 1e-6, pair["feature_ids"],
                f"{' / '.join(pair['part_ids'])} 的精确相交体积 {pair['volume_mm3']:.4g} mm³", "修复装配干涉")
        add("material.imported_properties", None, [], "STEP 未提供经过核验的材料密度和允许值",
            "补充来源明确的材料属性；未提供时不计算质量或安全系数", category="empirical_dfm")
        add("simulation.mechanical_thermal", None, [], "未执行强度、疲劳、热或流体仿真",
            "建立真实载荷、材料模型、边界条件与验证计划", category="simulation")
        return _part_process_scope_checks(project, checks)
    s, spec = shell.parameters, project.spec
    lid = next((f for f in project.features if f.type == "lid"), None)
    wall, floor = s["wall_thickness"], s["floor_thickness"]

    def add(rule_id, ok, ids, message, suggestion="", category="geometry", position=None, severity=None):
        status = "not_checked" if ok is None else "pass" if ok else "fail"
        checks.append({"rule_id": rule_id, "category": category, "status": status,
                       "severity": severity or ("info" if ok else "warning" if ok is None else "error"),
                       "feature_ids": ids, "position": position, "message": message,
                       "suggestion": suggestion, "design_version": project.current_version,
                       "rule_set_id": project.rule_set.rule_set_id, "rule_set_version": project.rule_set.version})

    total_height = s["height"] + (lid.parameters["thickness"] + lid.parameters["gap"] if lid else 0)
    dimensions_ok = all(value <= maximum for value, maximum in zip((s["length"], s["width"], total_height), (spec.max_dimensions.length, spec.max_dimensions.width, spec.max_dimensions.height)))
    add("dimensions.maximum", dimensions_ok, [shell.feature_id] + ([lid.feature_id] if lid else []),
        f"装配外尺寸 {s['length']:g} × {s['width']:g} × {total_height:g} mm；含盖板与间隙", "调整外尺寸或经确认后修改允许范围")
    add("wall.configured_range", spec.wall_range.min <= wall <= spec.wall_range.max, [shell.feature_id],
        f"壁厚 {wall:g} mm；用户配置范围 {spec.wall_range.min:g}–{spec.wall_range.max:g} mm", "按材料与供应商确认的范围调整壁厚", category="empirical_dfm")
    add("floor.configured_range", spec.wall_range.min <= floor <= spec.wall_range.max, [shell.feature_id],
        f"底板厚度 {floor:g} mm；使用相同的用户配置厚度范围", "调整底板厚度或单独确认供应商要求", category="empirical_dfm")
    draft_angle = s["draft_angle"]
    add("molding.draft_angle", draft_angle > 0, [shell.feature_id],
        f"壳体及其盖板、筋、柱使用 {draft_angle:g}° 正Z拔模角；此项只验证模型有拔模角，不验证材料/纹理对应的角度是否足够",
        "由材料供应商和模具工程师确认适用拔模角", category="empirical_dfm",
        severity="info" if draft_angle > 0 else "warning")
    side_openings = [f for f in project.features if f.type == "opening"]
    opening_overlaps = []
    for first, second in combinations(side_openings, 2):
        if first.parameters["side"] != second.parameters["side"]:
            continue
        a, b = first.parameters, second.parameters
        overlap_x = min(a["x"] + a["width"], b["x"] + b["width"]) - max(a["x"], b["x"])
        overlap_z = min(a["z"] + a["height"], b["z"] + b["height"]) - max(a["z"], b["z"])
        if overlap_x > 1e-7 and overlap_z > 1e-7:
            opening_overlaps.append((first, second))
    if side_openings:
        overlapping_ids = list(dict.fromkeys(feature.feature_id for pair in opening_overlaps for feature in pair))
        add("opening.overlap", not opening_overlaps,
            overlapping_ids or [feature.feature_id for feature in side_openings],
            (f"{len(opening_overlaps)} 组同侧开口矩形范围重叠，实际会连成连续开口"
             if opening_overlaps else "同一侧壁的矩形开口互不重叠"),
            "调整开口位置以分离，或明确合并为一个连续开口")
    snap_fits = [f for f in project.features if f.type == "snap_fit"]
    unassessed_features = [f for f in project.features if f.type not in ("shell", "lid", "component", "boss", "rib", "opening", "locator")]
    direct_pull = draft_angle > 0 and not side_openings and not snap_fits and not unassessed_features and not project.step_imports
    reasons = []
    if draft_angle <= 0:
        reasons.append("侧壁没有拔模角")
    if side_openings:
        reasons.append("侧壁开孔需要侧向抽芯")
    if snap_fits:
        reasons.append("简单卡扣含横向挂钩，与正Z直抽冲突")
    if unassessed_features or project.step_imports:
        reasons.append("存在尚未做脱模方向分析的几何")
    add("molding.direct_pull", direct_pull, [shell.feature_id, *(f.feature_id for f in side_openings + unassessed_features)],
        "当前建模特征满足正Z直抽的几何边界" if direct_pull else "；".join(reasons),
        "移除侧向开孔或补充侧向机构，并逐项确认脱模方向", category="empirical_dfm",
        severity="info" if direct_pull else "warning")
    side_action_features = side_openings + snap_fits
    add("molding.side_action", not side_action_features, [f.feature_id for f in side_action_features],
        "当前没有侧抽或横向倒扣特征" if not side_action_features else f"{len(side_action_features)} 个开孔/卡扣需要侧抽、可收缩型芯或重新分型",
        "确认侧向机构/分型面，或修改开孔位置和方向", category="empirical_dfm",
        severity="info" if not side_action_features else "warning")
    exact = (project.geometry or {}).get("exact", {})
    geometry_valid = (bool(exact.get("valid"))
                      and (project.geometry or {}).get("design_version") == project.current_version)
    add("geometry.exact_solid", bool(exact.get("valid")) and exact.get("solid_count", 0) > 0, [f.feature_id for f in project.features if f.type != "component"],
        "OCCT 精确实体有效" if exact.get("valid") else "尚无有效的 OCCT 精确实体", "修复 CAD 诊断并重新计算")
    clearance = spec.min_clearance
    cavity_min = [wall + clearance, wall + clearance, floor + clearance]
    cavity_max = [s["length"] - wall - clearance, s["width"] - wall - clearance, s["height"] - clearance]
    components = [f for f in project.features if f.type == "component"]
    structures = []
    for f in components:
        box = component_box(f.parameters)
        ok = all(box[0][a] >= cavity_min[a] and box[1][a] <= cavity_max[a] for a in range(3))
        # shortcut: rounded inner corners use a conservative rectangular setback, replace with signed CAD distance for freeform envelopes.
        radius = max(s["corner_radius"] - wall, 0)
        for x, y in [(box[0][0], box[0][1]), (box[0][0], box[1][1]), (box[1][0], box[0][1]), (box[1][0], box[1][1])]:
            cx = min(max(x, wall + radius), s["length"] - wall - radius)
            cy = min(max(y, wall + radius), s["width"] - wall - radius)
            if radius > 0 and ((x - cx) ** 2 + (y - cy) ** 2) ** .5 > max(radius - clearance, 0) + 1e-7:
                ok = False
        add("component.shell_clearance", ok, [f.feature_id, shell.feature_id], f"{f.name} 对壳体的必要间隙为 {clearance:g} mm（矩形包络检查）", "移动/缩小器件包络或增大壳体", position=box[0])
    for a, b in combinations(components, 2):
        box_a, box_b = component_box(a.parameters), component_box(b.parameters)
        add("component.interference", not overlap(box_a, box_b), [a.feature_id, b.feature_id], f"{a.name} 与 {b.name} 的矩形包络干涉检查", "调整器件布局以消除重叠", position=box_a[0])
    for f in project.features:
        p = f.parameters
        if f.type == "boss":
            r = p["outer_diameter"] / 2
            box = ([p["x"] - r, p["y"] - r, floor], [p["x"] + r, p["y"] + r, floor + p["height"]])
            ok = (p["hole_diameter"] < p["outer_diameter"] and box[0][0] >= wall and box[0][1] >= wall and box[1][0] <= s["length"] - wall and box[1][1] <= s["width"] - wall and box[1][2] <= s["height"])
            add("boss.hole_geometry", ok, [f.feature_id, shell.feature_id], f"{f.name} 环形柱/同心盲孔及壳内位置检查", "调整柱位置、高度或内外径", position=[p["x"], p["y"], floor])
            structures.append((f, box))
        elif f.type == "rib":
            dx, dy = (p["length"], p["thickness"]) if p["axis"] == "x" else (p["thickness"], p["length"])
            box = ([p["x"], p["y"], floor], [p["x"] + dx, p["y"] + dy, floor + p["height"]])
            ok = box[0][0] >= wall and box[0][1] >= wall and box[1][0] <= s["length"] - wall and box[1][1] <= s["width"] - wall and box[1][2] <= s["height"]
            add("rib.adjacency", ok, [f.feature_id, shell.feature_id], f"{f.name} 与底板相连且不超出内腔的基本检查", "调整筋位置、长度或高度", position=box[0])
            ratio_ok = p["thickness"] <= wall
            add("rib.wall_thickness_relation", ratio_ok, [f.feature_id, shell.feature_id],
                f"筋厚 {p['thickness']:g} mm 与壳壁厚 {wall:g} mm 的几何比对；不预测缩水、翘曲或强度",
                "由材料和供应商核对筋/壁比例", category="empirical_dfm",
                severity="info" if ratio_ok else "warning", position=box[0])
            structures.append((f, box))
        elif f.type == "opening":
            ok = p["x"] >= s["corner_radius"] and p["x"] + p["width"] <= s["length"] - s["corner_radius"] and p["z"] >= floor and p["z"] + p["height"] <= s["height"]
            add("opening.boundary", ok, [f.feature_id, shell.feature_id], "开孔是否完整位于指定侧壁直段", "移动开孔至侧壁直段并保留上下边界", position=[p["x"], 0 if p["side"] == "front" else s["width"], p["z"]])
    if "clearances" in (project.geometry or {}):
        for pair in project.geometry["clearances"]:
            distance = pair["distance_mm"]
            add("geometry.exact_clearance", distance + 1e-6 >= clearance, pair["feature_ids"],
                f"{' / '.join(pair['part_ids'])} 的 OCCT 最短距离 {distance:.4g} mm；要求 {clearance:g} mm", "移动器件或结构，保留必要间隙")
        for pair in project.geometry.get("interferences", []):
            add("geometry.exact_interference", pair["volume_mm3"] <= 1e-6, pair["feature_ids"],
                f"{' / '.join(pair['part_ids'])} 的精确相交体积 {pair['volume_mm3']:.4g} mm³", "修改发生相交的器件包络或结构")
    else:
        for structure, box in structures:
            for component in components:
                add("component.structure_interference", not overlap(box, component_box(component.parameters)), [structure.feature_id, component.feature_id],
                    f"{structure.name} 与 {component.name} 的保守包围盒干涉检查", "调整结构或器件位置；圆柱邻近处需进一步精确距离验证", position=box[0])
    if snap_fits:
        for snap in snap_fits:
            collides = any(snap.feature_id in pair.get("feature_ids", [])
                           for pair in (project.geometry or {}).get("interferences", []))
            ok = geometry_valid and not collides
            add("snap.geometry", ok if geometry_valid else None, [snap.feature_id, shell.feature_id],
                "卡扣梁、挂钩与壳壁扣位已生成且装配无实体干涉" if ok else "卡扣与壳壁扣位发生实体干涉",
                "调整梁宽、挂钩、扣位或侧向间隙")
    else:
        add("snap.geometry", None, [f.feature_id for f in project.features if f.type == "lid"],
            "尚未建模盖板卡扣及其配合扣位", "螺钉与定位销当前不代表卡扣连接")
    add("snap.retention", None, [f.feature_id for f in snap_fits],
        "卡扣只检查梁/挂钩/扣位几何；未计算梁挠度、装配力、疲劳或保持力",
        "按材料、梁长厚度及装配循环完成结构校核", category="empirical_dfm")
    bosses = [f for f in project.features if f.type == "boss"]
    locators = [f for f in project.features if f.type == "locator"]
    if locators and lid:
        for locator in locators:
            p = locator.parameters
            engagement = p["pin_length"] - lid.parameters["gap"]
            fits = (p["pin_diameter"] + p["clearance"] < wall and engagement > 0
                    and engagement <= s["height"] - floor)
            add("assembly.locator_fit", fits if geometry_valid else None, [locator.feature_id, lid.feature_id, shell.feature_id],
                f"{locator.name} 插入壳壁 {engagement:g} mm，孔径差 {p['clearance']:g} mm",
                "调整销径、间隙、插入长度或壳壁位置", category="geometry",
                severity="info" if fits else "error")
        add("assembly.locator_strength", None, [f.feature_id for f in locators],
            "定位销只检查几何插入和间隙；未验证材料强度、抗拔或装配保持力",
            "按载荷和材料完成连接校核", category="empirical_dfm")
    if lid:
        groove_enabled = lid.parameters["seal_groove_width"] > 0
        groove_checked = groove_enabled and geometry_valid
        groove_message = ("盖板密封槽已通过 CAD 截面与实体合法性检查" if groove_checked
                          else "密封槽已配置但尚无有效同版 CAD 结果" if groove_enabled
                          else "未配置盖板密封槽")
        add("seal.groove_geometry", True if groove_checked else None, [lid.feature_id], groove_message,
            "配置槽宽、槽深和内缩位置，确认其不与螺钉孔相交", category="geometry")
        add("seal.gasket_compression", None, [lid.feature_id],
            "未定义垫圈材料、截面或压缩量，无法确认密封性能",
            "补充垫圈规格、沟槽配合及目标压缩量", category="empirical_dfm")
    if lid:
        lp = lid.parameters
        draft_shrink = lp["thickness"] * math.tan(math.radians(draft_angle))
        for boss in bosses:
            p = boss.parameters
            hole_diameter = p["screw_shank_diameter"] + lp["hole_clearance"]
            embed_length = p["screw_length"] - lp["thickness"] - lp["gap"]
            edge_margin = s["corner_radius"] + hole_diameter / 2 + draft_shrink
            fits_edge = (p["x"] >= edge_margin and p["y"] >= edge_margin
                         and p["x"] <= s["length"] - edge_margin and p["y"] <= s["width"] - edge_margin)
            bore_fits = p["screw_shank_diameter"] <= p["hole_diameter"]
            head_covers_hole = p["screw_head_diameter"] > hole_diameter
            engagement_fits = p["min_engagement_length"] <= embed_length <= p["height"]
            ok = fits_edge and bore_fits and head_covers_hole and engagement_fits
            add("assembly.fastening_geometry", ok, [boss.feature_id, lid.feature_id],
                f"{boss.name} 配孔 {hole_diameter:g} mm；头部 {p['screw_head_diameter']:g} mm；孔内长度 {embed_length:g} mm（要求 {p['min_engagement_length']:g}–{p['height']:g} mm）",
                "调整螺钉杆径/头径/长度、盖板孔隙或柱位置", position=[p["x"], p["y"], s["height"]])
        add("assembly.fastening_strength", None, [f.feature_id for f in bosses] + [lid.feature_id],
            "只检查光孔配合、盖板头部覆盖和孔内长度；未建模螺纹/实际螺钉，也未计算夹持力、螺纹强度或防松",
            "按具体螺钉、材料与载荷完成连接设计验证", category="empirical_dfm")
    else:
        add("assembly.fastening_geometry", None, [f.feature_id for f in bosses], "没有盖板，无法检查螺钉配孔与孔内长度", "添加盖板后再检查")
    add("dfm.professional", None, [], "未验证材料/纹理所需拔模角、缩水、翘曲、熔接线、浇口、顶出与模具可制造性", "由模具工程师与供应商审核，并使用专业成型仿真", category="empirical_dfm")
    add("simulation.mechanical_thermal", None, [], "未执行强度、疲劳、热或流体仿真", "建立真实载荷、材料模型、边界条件与验证计划", category="simulation")
    return _part_process_scope_checks(project, checks)


def hard_failures(checks: list[dict]) -> list[str]:
    return [f"{c['rule_id']}: {c['message']}" for c in checks if c["status"] == "fail" and c["severity"] == "error"]
