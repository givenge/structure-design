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
    if kind == "POINT":
        return values[:2]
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
        indices, kind, value = constraint
        left, right = indices[:2]
        a, a0 = current[left], initial[left]
        ta = geoms[left]
        b = current[right] if right is not None else None
        tb = geoms[right] if right is not None else None
        if kind == "Fixed":
            result.extend((a[:3] - a0[:3]) if ta == "FULL_CIRCLE" else (a - a0))
        elif kind == "FixedPoint":
            result.extend(_point(a, ta, value) - _point(a0, ta, value))
        elif kind == "Coincident":
            result.extend(_point(a, ta, 1.0) - _point(b, tb, 0.0))
        elif kind == "Concentric":
            result.extend(a[:2] - b[:2])
        elif kind == "Symmetry":
            p1, p2 = value
            pa = a[:2] if ta == "FULL_CIRCLE" else _point(a, ta, p1)
            pb = b[:2] if tb == "FULL_CIRCLE" else _point(b, tb, p2)
            basis = current[indices[2]]
            midpoint = ((pa - basis[:2]) + (pb - basis[:2])) / 2
            if geoms[indices[2]] == "POINT":
                result.extend(midpoint)
            else:
                direction = basis[2:] - basis[:2]
                length = float(np.linalg.norm(direction))
                if not math.isfinite(length) or length <= 1e-9:
                    raise ValueError("对称约束的直线轴不能退化")
                tangent = direction / length
                normal = np.array([-tangent[1], tangent[0]])
                result.extend((np.dot(normal, midpoint), np.dot(tangent, pb - pa)))
        elif kind in ("Midpoint", "PointOnLine"):
            point, curve, curve_kind = (a, b, tb) if ta == "POINT" else (b, a, ta)
            if kind == "Midpoint":
                result.extend(point - _point(curve, curve_kind, 0.5))
            else:
                direction = curve[2:] - curve[:2]
                length = float(np.linalg.norm(direction))
                if length <= 1e-9:
                    raise ValueError("点在线上约束的直线不能退化")
                offset = point - curve[:2]
                result.append((direction[0] * offset[1] - direction[1] * offset[0]) / length)
        elif kind == "Tangent":
            result.extend(_point(a, ta, 1.0) - _point(b, tb, 0.0))
            result.append(_angle_error(_direction(a, ta, at_end=True), _direction(b, tb), 0.0))
        elif kind == "Angle":
            result.append(_angle_error(_direction(b, tb), _direction(a, ta, at_end=True), value))
        elif kind == "Length":
            result.append(float(np.linalg.norm(a[2:] - a[:2]) - value) if ta == "LINE"
                          else a[2] * 2 * math.pi - value if ta == "FULL_CIRCLE" else abs(a[2] * a[4]) - value)
        elif kind in ("Distance", "HorizontalDistance", "VerticalDistance"):
            p1, p2, distance = value
            delta = _point(b, tb, p2) - _point(a, ta, p1)
            result.append(float((np.linalg.norm(delta) if kind == "Distance"
                                 else delta[0 if kind == "HorizontalDistance" else 1]) - distance))
        elif kind in ("Radius", "Diameter"):
            result.append(a[2] * (2 if kind == "Diameter" else 1) - value)
        elif kind == "Orientation":
            target = np.array(value)
            result.append(_angle_error(_direction(a, ta), target, 0.0))
        elif kind == "ArcAngle":
            result.append(a[4] - value)
        elif kind == "Horizontal":
            result.append(a[3] - a[1])
        elif kind == "Vertical":
            result.append(a[2] - a[0])
        elif kind in ("Parallel", "Perpendicular"):
            da, db = _direction(a, ta), _direction(b, tb)
            result.append(_angle_error(da, db, value))
        elif kind == "Equal":
            result.append(float(np.linalg.norm(a[2:] - a[:2]) - np.linalg.norm(b[2:] - b[:2])) if ta == "LINE" else a[2] - b[2])
    return np.asarray(result, dtype=float)


def _symmetry_jacobian(current, geoms, indices, positions, offsets):
    def anchor(index, position):
        values, geom = current[index], geoms[index]
        jacobian = np.zeros((2, len(values)))
        if geom in ("POINT", "FULL_CIRCLE"):
            jacobian[:, :2] = np.eye(2)
            return values[:2], jacobian
        if geom == "LINE":
            jacobian[:, :2], jacobian[:, 2:] = (1 - position) * np.eye(2), position * np.eye(2)
        else:
            angle = values[3] + position * values[4]
            radial = np.array([math.sin(angle), math.cos(angle)])
            angular = values[2] * np.array([math.cos(angle), -math.sin(angle)])
            jacobian[:, :2], jacobian[:, 2], jacobian[:, 3], jacobian[:, 4] = np.eye(2), radial, angular, position * angular
        return _point(values, geom, position), jacobian

    left, right, axis = indices
    a, ja = anchor(left, positions[0])
    b, jb = anchor(right, positions[1])
    basis = current[axis]
    if geoms[axis] == "POINT":
        derivatives = ((left, ja / 2), (right, jb / 2), (axis, -np.eye(2)))
    else:
        direction = basis[2:] - basis[:2]
        length = float(np.linalg.norm(direction))
        if not math.isfinite(length) or length <= 1e-9:
            raise ValueError("对称约束的直线轴不能退化")
        tangent = direction / length
        rotation = np.array([[0., -1.], [1., 0.]])
        normal = rotation @ tangent
        projection = (np.eye(2) - np.outer(tangent, tangent)) / length
        midpoint = ((a - basis[:2]) + (b - basis[:2])) / 2
        middle_gradient = midpoint @ rotation @ projection
        direction_gradient = (b - a) @ projection
        axis_derivative = np.array([np.r_[-normal - middle_gradient, middle_gradient],
                                    np.r_[-direction_gradient, direction_gradient]])
        derivatives = ((left, np.vstack((normal @ ja / 2, -tangent @ ja))),
                       (right, np.vstack((normal @ jb / 2, tangent @ jb))), (axis, axis_derivative))
    rows = np.zeros((2, sum(map(len, current))))
    for index, derivative in derivatives:
        # The two anchors may share one curve's physical coordinates.
        rows[:, offsets[index]:offsets[index] + len(current[index])] += derivative
    return rows


def _constraint_rank(entities, geoms, constraints, solved, types):
    geoms = ["FULL_CIRCLE" if kind == "circle" else geom for kind, geom in zip(types, geoms)]
    initial = [np.asarray(entity, dtype=float) for entity in entities]
    flat = np.concatenate([np.asarray(entity, dtype=float) for entity in solved])
    residual = _residuals(flat, entities, geoms, constraints, initial)
    physical_columns, fixed_columns, offsets, cursor = [], set(), [], 0
    fixed_entities = {indices[0] for indices, kind, _ in constraints if kind == "Fixed"}
    for index, (values, kind) in enumerate(zip(entities, types)):
        width = len(values)
        # shortcut: full-circle seam angles are not physical DOFs; keep circle constraints limited until datum points exist.
        columns = [cursor + i for i in range(width) if not (kind == "circle" and i in (3, 4))]
        physical_columns.extend(columns)
        if index in fixed_entities:
            fixed_columns.update(columns)
        offsets.append(cursor)
        cursor += width
    free_columns = [column for column in physical_columns if column not in fixed_columns]
    if not residual.size or not free_columns:
        return len(free_columns), max(0, len(residual) - len(fixed_columns))
    numeric_constraints = [constraint for constraint in constraints if constraint[1] not in ("PointOnLine", "Symmetry")]
    numeric_residual = _residuals(flat, entities, geoms, numeric_constraints, initial)
    jacobian = np.empty((len(numeric_residual), len(free_columns)))
    for column_index, column in enumerate(free_columns):
        delta = 1e-6 * max(1.0, abs(flat[column]))
        plus, minus = flat.copy(), flat.copy()
        plus[column] += delta
        minus[column] -= delta
        jacobian[:, column_index] = (
            _residuals(plus, entities, geoms, numeric_constraints, initial)
            - _residuals(minus, entities, geoms, numeric_constraints, initial)
        ) / (2 * delta)
    midpoint_pairs = {frozenset(indices) for indices, kind, _ in constraints if kind == "Midpoint"}
    current = [flat[offset:offset + len(values)] for offset, values in zip(offsets, entities)]
    for indices, kind, value in constraints:
        if kind == "Symmetry":
            jacobian = np.vstack((jacobian, _symmetry_jacobian(current, geoms, indices, value, offsets)[:, free_columns]))
            continue
        if kind != "PointOnLine":
            continue
        left, right = indices
        # A midpoint already implies this row; tiny-coordinate rounding must not invent extra rank.
        if frozenset((left, right)) in midpoint_pairs:
            continue
        point, line = (left, right) if geoms[left] == "POINT" else (right, left)
        pi, li = offsets[point], offsets[line]
        direction = flat[li + 2:li + 4] - flat[li:li + 2]
        offset = flat[pi:pi + 2] - flat[li:li + 2]
        length = float(np.linalg.norm(direction))
        normal = np.array([-direction[1], direction[0]]) / length
        distance = float(np.dot(normal, offset))
        end = np.array([offset[1], -offset[0]]) / length - distance * direction / length ** 2
        row = np.zeros(len(flat))
        row[pi:pi + 2], row[li:li + 2], row[li + 2:li + 4] = normal, -end - normal, end
        # An analytic row avoids zero-length perturbations and false rank for tiny lines.
        jacobian = np.vstack((jacobian, row[free_columns]))
    for axis in {indices[2] for indices, kind, _ in constraints if kind == "Symmetry" and geoms[indices[2]] == "LINE"}:
        if axis in fixed_entities:
            continue
        columns = [free_columns.index(offsets[axis] + i) for i in range(4)]
        start, end = jacobian[:, columns[:2]].copy(), jacobian[:, columns[2:]].copy()
        length = float(np.linalg.norm(current[axis][2:] - current[axis][:2]))
        # An invertible center/direction basis separates short-axis translation from rotation.
        jacobian[:, columns[:2]], jacobian[:, columns[2:]] = start + end, (end - start) * length / 2
    if any(kind in ("PointOnLine", "Symmetry") for _, kind, _ in constraints):
        # Balance tiny-line derivatives so independent unit constraints remain visible to SVD.
        norms = np.linalg.norm(jacobian, axis=1, keepdims=True)
        jacobian /= np.where(norms > 0, norms, 1)
        norms = np.linalg.norm(jacobian, axis=0, keepdims=True)
        jacobian /= np.where(norms > 0, norms, 1)
    singular_values = np.linalg.svd(jacobian, compute_uv=False)
    rank = len(fixed_columns) + int(np.count_nonzero(singular_values > max(1e-7, (singular_values[0] if len(singular_values) else 0) * 1e-7)))
    return max(0, len(physical_columns) - rank), max(0, len(residual) - rank)


def _entity_from_edge(item, edge):
    def xy(point):
        return [float(point.x), float(point.y)]
    data = item.model_dump()
    if item.type == "point":
        data.update(position=xy(edge.Center()))
    elif item.type == "line":
        data.update(start=xy(edge.startPoint()), end=xy(edge.endPoint()))
    elif item.type == "arc":
        data.update(start=xy(edge.startPoint()), through=xy(edge.positionAt(0.5)), end=xy(edge.endPoint()))
    else:
        data.update(center=xy(edge.arcCenter()), radius=float(edge.radius()))
    return type(item).model_validate(data).model_dump()


def _short_line_edge(values):
    # shortcut: STEP readers can merge sub-confusion vertices; verify exact imports before projecting them as model endpoints.
    from OCP.BRep import BRep_Builder
    from OCP.Geom import Geom_Line
    from OCP.TopAbs import TopAbs_FORWARD, TopAbs_REVERSED
    from OCP.TopoDS import TopoDS_Edge, TopoDS_Vertex
    from OCP.gp import gp_Dir, gp_Pnt

    start, end = cq.Vector(*values[:2], 0), cq.Vector(*values[2:], 0)
    direction = end - start
    length, builder = direction.Length, BRep_Builder()
    tolerance = length / 10
    first, last, wrapped = TopoDS_Vertex(), TopoDS_Vertex(), TopoDS_Edge()
    # MakeEdge(point, point) collapses sub-confusion lines; retain the actual curve and vertices.
    builder.MakeVertex(first, gp_Pnt(*start.toTuple()), tolerance)
    builder.MakeVertex(last, gp_Pnt(*end.toTuple()), tolerance)
    builder.MakeEdge(wrapped, Geom_Line(gp_Pnt(*start.toTuple()), gp_Dir(*direction.toTuple())), tolerance)
    builder.Add(wrapped, first.Oriented(TopAbs_FORWARD))
    builder.Add(wrapped, last.Oriented(TopAbs_REVERSED))
    builder.UpdateVertex(first, 0., wrapped, tolerance)
    builder.UpdateVertex(last, length, wrapped, tolerance)
    builder.Range(wrapped, 0., length)
    builder.SameParameter(wrapped, True)
    builder.SameRange(wrapped, True)
    edge = cq.Edge(wrapped)
    if not edge.isValid():
        raise ValueError("短直线的真实 B-rep 无效")
    return edge


def _reference_dimensions(sketch, edges):
    entities = {item.entity_id: item for item in sketch.entities}

    def geometry(key):
        edge, item = edges[key], entities[key]
        if item.type == "point":
            return np.asarray(edge.Center().toTuple()[:2]), "POINT"
        if item.type == "line":
            return np.asarray((*edge.startPoint().toTuple()[:2], *edge.endPoint().toTuple()[:2])), "LINE"
        return np.asarray(_arc_dof(edge)), "CIRCLE"

    result = []
    for item in sketch.constraints:
        if item.driving:
            continue
        edge = edges[item.entity_ids[0]]
        if item.kind == "length":
            value = edge.Length()
        elif item.kind in ("radius", "diameter"):
            value = edge.radius() * (2 if item.kind == "diameter" else 1)
        elif item.kind == "arc_angle":
            value = math.degrees(_arc_dof(edge)[4])
        elif item.kind == "orientation":
            a, ta = geometry(item.entity_ids[0])
            direction = _direction(a, ta)
            value = (math.degrees(math.atan2(direction[1], direction[0])) + 180) % 360 - 180
        elif item.kind == "angle":
            a, ta = geometry(item.entity_ids[0])
            b, tb = geometry(item.entity_ids[1])
            da, db = _direction(a, ta, at_end=True), _direction(b, tb)
            angle = math.atan2(db[0] * da[1] - db[1] * da[0], float(np.dot(db, da)))
            value = math.degrees((angle + math.pi) % (2 * math.pi) - math.pi)
        else:
            a, ta = geometry(item.entity_ids[0])
            b, tb = geometry(item.entity_ids[1])
            p1, p2 = item.positions or (1.0, 0.0)
            delta = _point(b, tb, p2) - _point(a, ta, p1)
            value = np.linalg.norm(delta) if item.kind == "distance" else delta[0 if item.kind == "horizontal_distance" else 1]
        if not math.isfinite(value):
            raise ValueError("参考尺寸的实际测量值必须有限")
        result.append({"constraint_id": item.constraint_id, "kind": item.kind, "value": float(value)})
    return result


def solve_sketch(sketch, return_wires=False, return_entity_edges=False):
    if isinstance(sketch, dict):
        from .domain import Sketch
        sketch = Sketch.model_validate(sketch)
    rows = {entity.entity_id: i for i, entity in enumerate(sketch.entities)}
    driving_constraints = [item for item in sketch.constraints if item.driving]
    has_symmetry = any(item.kind == "symmetry" for item in driving_constraints)
    entities, geoms = [], []
    try:
        for item in sketch.entities:
            if item.type == "point":
                values, geom = tuple(item.position), "POINT"
            elif item.type == "line":
                values, geom = (*item.start, *item.end), "LINE"
            elif item.type == "arc":
                values, geom = _arc_dof(cq.Edge.makeThreePointArc(
                    cq.Vector(*item.start, 0), cq.Vector(*item.through, 0), cq.Vector(*item.end, 0))), "CIRCLE"
            else:
                values, geom = (*item.center, item.radius, 0.0, 2 * math.pi), "CIRCLE"
            entities.append(values)
            geoms.append(geom)

        constraints = []
        for item in driving_constraints:
            value = item.value
            if item.kind == "angle" or item.kind == "arc_angle":
                value = math.radians(value)
            elif item.kind == "orientation":
                angle = math.radians(value)
                value = (math.cos(angle), math.sin(angle))
            elif item.kind == "symmetry":
                value = item.positions or (1.0, 0.0)
            elif item.kind in ("distance", "horizontal_distance", "vertical_distance"):
                value = (*(item.positions or (1.0, 0.0)), value)
            indices = (tuple(rows[key] for key in item.entity_ids) if item.kind == "symmetry" else
                       (rows[item.entity_ids[0]], rows[item.entity_ids[1]] if len(item.entity_ids) == 2 else None))
            kind = {"fixed_point": "FixedPoint", "coincident": "Coincident", "arc_angle": "ArcAngle",
                    "point_on_line": "PointOnLine", "horizontal_distance": "HorizontalDistance",
                    "vertical_distance": "VerticalDistance"}.get(item.kind, item.kind.title())
            if item.kind in ("parallel", "perpendicular"):
                a, b = (np.asarray(entities[index]) for index in indices)
                da, db = a[2:] - a[:2], b[2:] - b[:2]
                value = (0 if np.dot(da, db) >= 0 else math.pi) if item.kind == "parallel" else math.copysign(math.pi / 2, da[0] * db[1] - da[1] * db[0])
            constraints.append((indices, kind, value))

        if any(item.type == "point" for item in sketch.entities) or any(item.kind in ("horizontal", "vertical", "parallel", "perpendicular", "equal", "tangent", "concentric", "diameter",
                                                                                 "horizontal_distance", "vertical_distance", "symmetry") or
               item.kind == "length" and sketch.entities[rows[item.entity_ids[0]]].type == "circle" for item in driving_constraints):
            from scipy.optimize import least_squares
            initial = [np.asarray(entity, dtype=float) for entity in entities]
            physical_geoms = ["FULL_CIRCLE" if item.type == "circle" else geom for item, geom in zip(sketch.entities, geoms)]
            flat = np.concatenate(initial)
            lower, upper = np.full(len(flat), -np.inf), np.full(len(flat), np.inf)
            offsets = np.cumsum([0, *map(len, entities)])
            for offset, item, geom in zip(offsets, sketch.entities, geoms):
                if geom == "CIRCLE":
                    lower[offset + 2] = 1e-9
                if item.type == "arc":
                    lower[offset + 4], upper[offset + 4] = -2 * math.pi + 1e-9, 2 * math.pi - 1e-9
            if has_symmetry:
                fixed = {indices[0] for indices, kind, _ in constraints if kind == "Fixed"}
                columns = [column for i, item in enumerate(sketch.entities) if i not in fixed
                           for column in range(offsets[i], offsets[i + 1])
                           if not (item.type == "circle" and column - offsets[i] in (3, 4))]
                axes = {indices[2] for indices, kind, _ in constraints
                        if kind == "Symmetry" and physical_geoms[indices[2]] == "LINE" and indices[2] not in fixed}
                variables, axis_lengths = flat.copy(), {}
                for axis in axes:
                    offset = offsets[axis]
                    direction = flat[offset + 2:offset + 4] - flat[offset:offset + 2]
                    axis_lengths[axis] = float(np.linalg.norm(direction))
                    variables[offset:offset + 2] = flat[offset:offset + 2] + direction / 2
                    variables[offset + 2:offset + 4] = direction / axis_lengths[axis]

                def coordinates(free):
                    current = variables.copy()
                    current[columns] = free
                    for axis, length in axis_lengths.items():
                        offset = offsets[axis]
                        center, direction = current[offset:offset + 2].copy(), current[offset + 2:offset + 4].copy()
                        current[offset:offset + 2], current[offset + 2:offset + 4] = center - length * direction / 2, center + length * direction / 2
                    return current

                def residual(free):
                    return _residuals(coordinates(free), entities, physical_geoms, constraints, initial)

                def jacobian(free):
                    current = coordinates(free)
                    values = [current[start:end] for start, end in zip(offsets, offsets[1:])]
                    other = [constraint for constraint in constraints if constraint[1] != "Symmetry"]
                    numeric = np.empty((len(_residuals(current, entities, physical_geoms, other, initial)), len(columns)))
                    for column in range(len(columns)):
                        step = 1e-6 * max(1., abs(free[column]))
                        plus, minus = free.copy(), free.copy()
                        plus[column] += step
                        minus[column] -= step
                        numeric[:, column] = (_residuals(coordinates(plus), entities, physical_geoms, other, initial)
                                              - _residuals(coordinates(minus), entities, physical_geoms, other, initial)) / (2 * step)
                    blocks, cursor = [], 0
                    for indices, kind, value in constraints:
                        if kind == "Symmetry":
                            rows = _symmetry_jacobian(values, physical_geoms, indices, value, offsets)
                            for axis, length in axis_lengths.items():
                                offset = offsets[axis]
                                start, end = rows[:, offset:offset + 2].copy(), rows[:, offset + 2:offset + 4].copy()
                                rows[:, offset:offset + 2], rows[:, offset + 2:offset + 4] = start + end, (end - start) * length / 2
                            blocks.append(rows[:, columns])
                        else:
                            count = len(_residuals(current, entities, physical_geoms, [(indices, kind, value)], initial))
                            blocks.append(numeric[cursor:cursor + count])
                            cursor += count
                    return np.vstack(blocks)

                # Exact fixed coordinates must not be perturbed into a different tiny axis.
                if columns:
                    solution = least_squares(residual, variables[columns], jac=jacobian, bounds=(lower[columns], upper[columns]),
                                             max_nfev=500, ftol=1e-11, xtol=1e-11, gtol=1e-11)
                    flat = coordinates(solution.x)
                    status = {"cost": float(np.dot(solution.fun, solution.fun)), "status": solution.status}
                else:
                    error = residual([])
                    status = {"cost": float(np.dot(error, error)), "status": 1}
                solved = [flat[start:end] for start, end in zip(offsets, offsets[1:])]
            else:
                solution = least_squares(_residuals, flat, args=(entities, physical_geoms, constraints, initial),
                                         bounds=(lower, upper), max_nfev=500, ftol=1e-11, xtol=1e-11, gtol=1e-11)
                solved = [solution.x[start:end] for start, end in zip(offsets, offsets[1:])]
                status = {"cost": float(np.dot(solution.fun, solution.fun)), "status": solution.status}
        else:
            solver = SketchConstraintSolver(entities, constraints, geoms)
            solved, status = solver.solve()
        cost = float(status["cost"])
        if not math.isfinite(cost) or cost > 1e-8 or status["status"] < 0:
            report = {"sketch_id": sketch.sketch_id, "plane": sketch.plane, "origin": sketch.origin,
                      "status": "contradictory", "degrees_of_freedom": 0,
                      "entity_count": len(entities), "constraint_count": len(sketch.constraints), "wire_count": 0,
                      "reference_dimensions": [],
                      "closed_wire_count": 0, "diagnostics": [f"约束无法同时满足（残差 {cost:.6g}）；请检查尺寸或删除冲突约束。"]}
            if return_entity_edges:
                return report, [], {}
            return (report, []) if return_wires else report

        solved_edges, entity_edges = [], {}
        for item, values in zip(sketch.entities, solved):
            if item.type == "point":
                edge = cq.Vertex.makeVertex(values[0], values[1], 0)
            elif item.type == "line":
                edge = (_short_line_edge(values) if has_symmetry and np.linalg.norm(values[2:] - values[:2]) < 1e-7 else
                        cq.Edge.makeLine(cq.Vector(values[0], values[1], 0), cq.Vector(values[2], values[3], 0)))
            elif item.type == "arc":
                if not 0 < abs(values[4]) < 2 * math.pi:
                    raise ValueError("三点圆弧不能为零角或达到一周；完整圆请使用圆实体")
                edge = cq.Edge.makeThreePointArc(cq.Vector(*arc_first(values), 0), cq.Vector(*arc_point(values, 0.5), 0), cq.Vector(*arc_last(values), 0))
            else:
                edge = cq.Edge.makeCircle(values[2], cq.Vector(values[0], values[1], 0), cq.Vector(0, 0, 1))
            _entity_from_edge(item, edge)
            entity_edges[item.entity_id] = edge
            if not item.construction:
                solved_edges.append(edge)
        wires = cq.Wire.combine(solved_edges, tol=1e-6) if solved_edges else []
        closed_count = sum(wire.IsClosed() for wire in wires)
        degrees, redundant = _constraint_rank(entities, geoms, constraints, solved, [item.type for item in sketch.entities])
        diagnostics = []
        if degrees:
            diagnostics.append(f"草图仍有 {degrees} 个自由度；尺寸和位置尚未完全约束。")
        if redundant:
            diagnostics.append(f"过约束：有 {redundant} 个冗余标量约束；当前约束可同时满足，建议移除重复约束。")
        open_count = len(wires) - closed_count
        if open_count:
            diagnostics.append(f"有 {open_count} 条开放轮廓；需要闭合后才能用于实体特征。")
        report = {"sketch_id": sketch.sketch_id, "plane": sketch.plane, "origin": sketch.origin,
                  "status": "overconstrained" if redundant else "underconstrained" if degrees else "fully_constrained",
                  "redundant_constraints": redundant,
                  "degrees_of_freedom": degrees, "entity_count": len(entities), "constraint_count": len(sketch.constraints),
                  "wire_count": len(wires), "closed_wire_count": closed_count, "diagnostics": diagnostics,
                  "reference_dimensions": _reference_dimensions(sketch, entity_edges)}
        if return_entity_edges:
            return report, wires, entity_edges
        return (report, wires) if return_wires else report
    except Exception as exc:
        report = {"sketch_id": sketch.sketch_id, "plane": sketch.plane, "origin": sketch.origin,
                  "status": "invalid_geometry", "degrees_of_freedom": 0,
                  "entity_count": len(entities), "constraint_count": len(sketch.constraints), "wire_count": 0,
                  "reference_dimensions": [],
                  "closed_wire_count": 0, "diagnostics": [f"草图求解失败：{type(exc).__name__}: {exc}"]}
        if return_entity_edges:
            return report, [], {}
        return (report, []) if return_wires else report


def preview_sketch(payload):
    from .domain import Sketch, SketchSolveReport
    sketch = Sketch.model_validate(payload["sketch"])
    report, _, edges = solve_sketch(sketch, return_entity_edges=True)
    report.update(datum_definition_id=sketch.datum_definition_id, datum_id=sketch.datum_id)
    if payload.get("datum"):
        from .cad import _datum_sketch_plane_frame
        report["plane_frame"] = _datum_sketch_plane_frame(sketch.model_dump(), payload["datum"], payload["source_version"])
    entities = [_entity_from_edge(item, edges[item.entity_id]) for item in sketch.entities if item.entity_id in edges]
    return {"source_version": payload["source_version"], "report": SketchSolveReport.model_validate(report).model_dump(), "entities": entities}


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(preview_sketch(json.load(sys.stdin)), allow_nan=False))
