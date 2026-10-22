"""Solve the current sketch primitives in the isolated CAD worker."""
from __future__ import annotations

import math

import cadquery as cq
import numpy as np
from cadquery.occ_impl.sketch_solver import (
    SketchConstraintSolver,
    arc_first,
    arc_last,
    arc_point,
    arc_first_tangent,
    arc_last_tangent,
)


def _arc_dof(edge):
    center = edge.arcCenter()
    first = edge.startPoint() - center
    last = edge.endPoint() - center
    middle = edge.positionAt(0.5) - center
    angle = cq.Vector(0, 1).getSignedAngle(first)
    sweep = first.getSignedAngle(last)
    middle_sweep = first.getSignedAngle(middle)
    if middle_sweep > 0 and sweep < 0:
        sweep += 2 * math.pi
    elif middle_sweep < 0 and sweep > 0:
        sweep -= 2 * math.pi
    return (center.x, center.y, edge.radius(), angle, sweep)


def _point(values, kind, position):
    if kind == "LINE":
        return values[:2] + position * (values[2:] - values[:2])
    return arc_point(values, position)


def _direction(values, kind, at_end=False):
    if kind == "LINE":
        return values[2:] - values[:2]
    vector = arc_last_tangent(values) if at_end else arc_first_tangent(values)
    return np.array([vector.X(), vector.Y()])


def _angle_error(first, second, target):
    angle = math.atan2(first[0] * second[1] - first[1] * second[0], float(np.dot(first, second)))
    return (angle - target + math.pi) % (2 * math.pi) - math.pi


def _residuals(flat, entities, geoms, constraints, initial):
    offsets, cursor = [], 0
    for values in entities:
        offsets.append((cursor, cursor + len(values)))
        cursor += len(values)
    current = [flat[start:end] for start, end in offsets]
    result = []
    for constraint in constraints:
        (left, right), kind, value = constraint
        a, a0 = current[left], initial[left]
        ta = geoms[left]
        b = current[right] if right is not None else None
        tb = geoms[right] if right is not None else None
        if kind == "Fixed":
            result.extend((a[:3] - a0[:3]) if ta == "CIRCLE" else (a - a0))
        elif kind == "FixedPoint":
            result.extend(_point(a, ta, value) - _point(a0, ta, value))
        elif kind == "Coincident":
            result.extend(_point(a, ta, 1.0) - _point(b, tb, 0.0))
        elif kind == "Angle":
            result.append(_angle_error(_direction(a, ta), _direction(b, tb), value))
        elif kind == "Length":
            result.append(float(np.linalg.norm(a[2:] - a[:2]) - value) if ta == "LINE" else a[2] * a[4] - value)
        elif kind == "Distance":
            p1, p2, distance = value
            result.append(float(np.linalg.norm(_point(a, ta, p1) - _point(b, tb, p2)) - distance))
        elif kind == "Radius":
            result.append(a[2] - value)
        elif kind == "Orientation":
            target = np.array(value)
            result.append(_angle_error(_direction(a, ta), target, 0.0))
        elif kind == "ArcAngle":
            result.append(a[4] - value)
    return np.asarray(result, dtype=float)


def _degrees_of_freedom(entities, geoms, constraints, solved):
    initial = [np.asarray(entity, dtype=float) for entity in entities]
    flat = np.concatenate([np.asarray(entity, dtype=float) for entity in solved])
    residual = _residuals(flat, entities, geoms, constraints, initial)
    physical_columns, cursor = [], 0
    for values, kind in zip(entities, geoms):
        width = len(values)
        # shortcut: full-circle seam angles are not physical DOFs; keep circle constraints limited until datum points exist.
        physical_columns.extend(cursor + i for i in range(width) if not (kind == "CIRCLE" and i in (3, 4)))
        cursor += width
    if not residual.size or not physical_columns:
        return len(physical_columns)
    jacobian = np.empty((len(residual), len(physical_columns)))
    for column_index, column in enumerate(physical_columns):
        delta = 1e-6 * max(1.0, abs(flat[column]))
        plus, minus = flat.copy(), flat.copy()
        plus[column] += delta
        minus[column] -= delta
        jacobian[:, column_index] = (
            _residuals(plus, entities, geoms, constraints, initial)
            - _residuals(minus, entities, geoms, constraints, initial)
        ) / (2 * delta)
    singular_values = np.linalg.svd(jacobian, compute_uv=False)
    rank = int(np.count_nonzero(singular_values > max(1e-7, (singular_values[0] if len(singular_values) else 0) * 1e-7)))
    return max(0, len(physical_columns) - rank)


def solve_sketch(sketch, return_wires=False, return_entity_edges=False):
    if isinstance(sketch, dict):
        from .domain import Sketch
        sketch = Sketch.model_validate(sketch)
    rows = {entity.entity_id: i for i, entity in enumerate(sketch.entities)}
    entities, geoms = [], []
    try:
        for item in sketch.entities:
            if item.type == "line":
                values, geom = (*item.start, *item.end), "LINE"
            elif item.type == "arc":
                values, geom = _arc_dof(cq.Edge.makeThreePointArc(
                    cq.Vector(*item.start, 0), cq.Vector(*item.through, 0), cq.Vector(*item.end, 0))), "CIRCLE"
            else:
                values, geom = (*item.center, item.radius, 0.0, 2 * math.pi), "CIRCLE"
            entities.append(values)
            geoms.append(geom)

        constraints = []
        for item in sketch.constraints:
            value = item.value
            if item.kind == "angle" or item.kind == "arc_angle":
                value = math.radians(value)
            elif item.kind == "orientation":
                angle = math.radians(value)
                value = (math.cos(angle), math.sin(angle))
            elif item.kind == "distance":
                value = (*(item.positions or (1.0, 0.0)), value)
            indices = (rows[item.entity_ids[0]], rows[item.entity_ids[1]] if len(item.entity_ids) == 2 else None)
            kind = {"fixed_point": "FixedPoint", "coincident": "Coincident", "arc_angle": "ArcAngle"}.get(item.kind, item.kind.title())
            constraints.append((indices, kind, value))

        solver = SketchConstraintSolver(entities, constraints, geoms)
        solved, status = solver.solve()
        cost = float(status["cost"])
        if not math.isfinite(cost) or cost > 1e-8 or status["status"] < 0:
            report = {"sketch_id": sketch.sketch_id, "plane": sketch.plane, "origin": sketch.origin,
                      "status": "contradictory", "degrees_of_freedom": 0,
                      "entity_count": len(entities), "constraint_count": len(constraints), "wire_count": 0,
                      "closed_wire_count": 0, "diagnostics": [f"约束无法同时满足（残差 {cost:.6g}）；请检查尺寸或删除冲突约束。"]}
            if return_entity_edges:
                return report, [], {}
            return (report, []) if return_wires else report

        solved_edges, entity_edges = [], {}
        for item, values in zip(sketch.entities, solved):
            if item.type == "line":
                edge = cq.Edge.makeLine(cq.Vector(values[0], values[1], 0), cq.Vector(values[2], values[3], 0))
            elif item.type == "arc":
                edge = cq.Edge.makeThreePointArc(cq.Vector(*arc_first(values), 0), cq.Vector(*arc_point(values, 0.5), 0), cq.Vector(*arc_last(values), 0))
            else:
                edge = cq.Edge.makeCircle(values[2], cq.Vector(values[0], values[1], 0), cq.Vector(0, 0, 1))
            if return_entity_edges:
                entity_edges[item.entity_id] = edge
            if not item.construction:
                solved_edges.append(edge)
        wires = cq.Wire.combine(solved_edges, tol=1e-6) if solved_edges else []
        closed_count = sum(wire.IsClosed() for wire in wires)
        degrees = _degrees_of_freedom(entities, geoms, constraints, solved)
        diagnostics = []
        if degrees:
            diagnostics.append(f"草图仍有 {degrees} 个自由度；尺寸和位置尚未完全约束。")
        open_count = len(wires) - closed_count
        if open_count:
            diagnostics.append(f"有 {open_count} 条开放轮廓；需要闭合后才能用于实体特征。")
        report = {"sketch_id": sketch.sketch_id, "plane": sketch.plane, "origin": sketch.origin,
                  "status": "underconstrained" if degrees else "fully_constrained",
                  "degrees_of_freedom": degrees, "entity_count": len(entities), "constraint_count": len(constraints),
                  "wire_count": len(wires), "closed_wire_count": closed_count, "diagnostics": diagnostics}
        if return_entity_edges:
            return report, wires, entity_edges
        return (report, wires) if return_wires else report
    except Exception as exc:
        report = {"sketch_id": sketch.sketch_id, "plane": sketch.plane, "origin": sketch.origin,
                  "status": "invalid_geometry", "degrees_of_freedom": 0,
                  "entity_count": len(entities), "constraint_count": len(sketch.constraints), "wire_count": 0,
                  "closed_wire_count": 0, "diagnostics": [f"草图求解失败：{type(exc).__name__}: {exc}"]}
        if return_entity_edges:
            return report, [], {}
        return (report, []) if return_wires else report
