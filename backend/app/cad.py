"""Versioned, process-safe CAD worker: semantic parameters -> OCCT solids -> previews."""

from __future__ import annotations

from collections import OrderedDict
from hashlib import sha256
from importlib.metadata import version
from itertools import combinations, product
import json
import math
from pathlib import Path
import platform
import tempfile
from threading import RLock

import cadquery as cq
import ezdxf
import OCP
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.IFSelect import IFSelect_RetDone
from OCP.Interface import Interface_Static
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TColStd import TColStd_SequenceOfAsciiString
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDocStd import TDocStd_Document
from OCP.TDF import TDF_Label
from OCP.XCAFDoc import XCAFDoc_DocumentTool
from OCP.gp import gp_Quaternion, gp_Trsf, gp_Vec

from .domain import brep_reference_id
from .sketch_solver import solve_sketch


PROTOCOL_VERSION = "1"
EPS = 1e-6
_CACHE_LIMIT = 192
_SHAPES: OrderedDict[str, cq.Shape] = OrderedDict()
_STEP_IMPORT_LOCK = RLock()
_STEP_MAX_FACES = 100_000
_STEP_MAX_DEPTH = 32
_TRAJECTORY_MAX_SUBDIVISIONS = 16
_TRAJECTORY_MAX_CHECKED_SAMPLES = 20_000
_TRAJECTORY_MAX_PAIR_CHECKS = 1_000_000
_STEP_UNIT_MAP = {
    "mm": "MM", "millimetre": "MM", "millimeter": "MM",
    "cm": "CM", "centimetre": "CM", "centimeter": "CM",
    "m": "M", "metre": "M", "meter": "M",
    "km": "KM", "kilometre": "KM", "kilometer": "KM",
    "inch": "INCH", "inches": "INCH", "ft": "FT", "foot": "FT", "feet": "FT",
    "mi": "MI", "mile": "MI", "miles": "MI", "um": "UM", "micrometre": "UM", "micrometer": "UM",
    "nm": "NM", "nanometre": "NM", "nanometer": "NM",
}
# shortcut: one regular enclosure per task; extend assembly builders when independently authored parts are needed.
_PARAMETERS = {
    "shell": {"length", "width", "height", "wall_thickness", "floor_thickness", "corner_radius", "draft_angle"},
    "lid": {"thickness", "gap", "hole_clearance", "seal_groove_width", "seal_groove_depth", "seal_groove_inset"},
    "component": {"x", "y", "z", "length", "width", "height"},
    "boss": {"x", "y", "height", "outer_diameter", "hole_diameter", "screw_shank_diameter", "screw_head_diameter", "screw_length", "min_engagement_length"},
    "rib": {"x", "y", "length", "thickness", "height", "axis"},
    "opening": {"x", "z", "width", "height", "side"},
    "locator": {"side", "position", "pin_diameter", "pin_length", "clearance"},
    "snap_fit": {"side", "position", "beam_width", "beam_thickness", "beam_length", "hook_depth", "hook_height", "hook_overhang", "clearance"},
    "stock": {"length", "width", "height"},
    "pocket": {"x", "y", "length", "width", "depth", "corner_radius", "tool_diameter", "tool_length", "min_wall_thickness"},
    "counterbore": {"x", "y", "hole_diameter", "depth", "tool_length", "counterbore_diameter", "counterbore_depth", "min_edge_distance"},
    "sheet_blank": {"length", "width", "thickness"},
    "flange": {"side", "direction", "position", "length", "height", "inside_radius", "corner_relief"},
    "sheet_cutout": {"shape", "x", "y", "length", "width", "corner_radius", "min_edge_distance"},
    "extrude": {"sketch_id", "length", "reverse"},
    "cut": {"sketch_id", "length", "reverse"},
    "hole": {"sketch_id", "length", "reverse"},
    "revolve": {"sketch_id", "angle_degrees", "axis", "axis_position"},
    "fillet": {"target_feature_id", "size", "edge_set"},
    "chamfer": {"target_feature_id", "size", "edge_set"},
    "hollow": {"target_feature_id", "thickness"},
    "pattern": {"target_feature_id", "count", "spacing", "axis"},
    "mirror": {"target_feature_id", "plane", "offset"},
    "sweep": {"profile_sketch_id", "path_sketch_id"},
    "loft": {"section_sketch_ids", "ruled"},
}


class GeometryFailure(ValueError):
    def __init__(self, message: str, feature_id: str | None = None):
        self.feature_id = feature_id
        super().__init__(f"{feature_id}: {message}" if feature_id else message)


def _ordered_features(project: dict) -> list[dict]:
    features = project.get("features", [])
    if not isinstance(features, list) or len(features) > 100:
        raise GeometryFailure("invalid_feature_graph: expected at most 100 features")
    by_id = {}
    for feature in features:
        if not isinstance(feature, dict):
            raise GeometryFailure("invalid_feature: expected an object")
        fid = feature.get("feature_id")
        if not isinstance(fid, str) or not fid or fid in by_id:
            raise GeometryFailure("invalid_feature_id: IDs must be unique non-empty strings")
        if feature.get("type") not in _PARAMETERS:
            raise GeometryFailure(f"unsupported_feature: {feature.get('type')}", fid)
        by_id[fid] = feature
    shells = [f for f in features if f["type"] == "shell"]
    stocks = [f for f in features if f["type"] == "stock"]
    sheet_blanks = [f for f in features if f["type"] == "sheet_blank" and f.get("target_definition_id") is None]
    if (len(shells) > 1 or len(stocks) > 1 or len(sheet_blanks) > 1 or (shells and stocks)
            or (sheet_blanks and (shells or stocks or project.get("step_imports")))
            or (stocks and project.get("step_imports"))
            or (not shells and not stocks and not sheet_blanks and not project.get("step_imports"))):
        raise GeometryFailure("invalid_base_geometry: a project requires one parametric base or imported STEP assembly")
    if stocks and project.get("spec", {}).get("process") != "cnc":
        raise GeometryFailure("invalid_process: CNC stock requires process=cnc", stocks[0]["feature_id"])
    if stocks and stocks[0].get("depends_on"):
        raise GeometryFailure("invalid_dependencies: CNC stock must be a root feature", stocks[0]["feature_id"])
    if sheet_blanks and project.get("spec", {}).get("process") != "sheet_metal":
        raise GeometryFailure("invalid_process: sheet metal blank requires process=sheet_metal", sheet_blanks[0]["feature_id"])
    if sheet_blanks and sheet_blanks[0].get("depends_on"):
        raise GeometryFailure("invalid_dependencies: sheet blank must be a root feature", sheet_blanks[0]["feature_id"])
    if sum(f["type"] == "lid" for f in features) > 1:
        raise GeometryFailure("invalid_lid_count: at most one lid is supported")
    shell_id = shells[0]["feature_id"] if shells else None
    stock_id = stocks[0]["feature_id"] if stocks else None
    sheet_id = sheet_blanks[0]["feature_id"] if sheet_blanks else None
    lids = [f for f in features if f["type"] == "lid"]
    lid_id = lids[0]["feature_id"] if lids else None
    lids = [f for f in features if f["type"] == "lid"]
    lid_id = lids[0]["feature_id"] if lids else None
    imported_definitions = {part["definition_id"]: part for part in project.get("part_definitions", [])
                            if part.get("source_has_geometry")}
    target_sheet_blanks = {feature.get("target_definition_id"): feature for feature in features
                           if feature["type"] == "sheet_blank" and feature.get("target_definition_id")}
    for feature in features:
        fid = feature["feature_id"]
        deps = feature.get("depends_on", [])
        if not isinstance(deps, list) or any(not isinstance(d, str) for d in deps):
            raise GeometryFailure("invalid_dependencies: expected feature IDs", fid)
        if len(deps) != len(set(deps)) or any(d not in by_id for d in deps):
            raise GeometryFailure("invalid_dependencies: missing or repeated dependency", fid)
        params = feature.get("parameters")
        target_feature_id = params.get("target_feature_id") if isinstance(params, dict) else None
        if feature["type"] in ("hollow", "pattern", "mirror") and target_feature_id not in deps:
            raise GeometryFailure("invalid_dependencies: geometric operations must depend on their source feature", fid)
        target_definition_id = feature.get("target_definition_id")
        target = imported_definitions.get(target_definition_id)
        cnc_target = (target is not None and target.get("kind") == "manufactured"
                      and (target.get("manufacturing") or {}).get("process") == "cnc")
        sheet_target = (target is not None and target.get("kind") == "manufactured"
                        and (target.get("manufacturing") or {}).get("process") == "sheet_metal")
        allowed_target_feature = feature["type"] in ("extrude", "cut", "hole") or (
            cnc_target and feature["type"] in ("pocket", "counterbore")) or (
            sheet_target and feature["type"] in ("sheet_blank", "flange", "sheet_cutout"))
        if target_definition_id is not None and (target is None or not allowed_target_feature):
            raise GeometryFailure("invalid_target: imported manufacturing features require a matching process assignment", fid)
        if sheet_target:
            blank = target_sheet_blanks.get(target_definition_id)
            if feature["type"] == "sheet_blank":
                if deps or sum(item["type"] == "sheet_blank" and item.get("target_definition_id") == target_definition_id
                               for item in features) != 1:
                    raise GeometryFailure("invalid_sheet_blank: one independent blank is required per sheet metal part", fid)
            elif blank is None or blank["feature_id"] not in deps:
                raise GeometryFailure("invalid_dependencies: imported sheet features must depend on their part blank", fid)
        if shell_id is None and stock_id is None and sheet_id is None and target_definition_id is None:
            raise GeometryFailure("invalid_target: STEP-only project features must target an imported definition", fid)
        if shell_id is not None and feature["type"] != "shell" and target_definition_id is None and shell_id not in deps:
            raise GeometryFailure("invalid_dependencies: feature must depend on shell", fid)
        if stock_id is not None and feature is not stocks[0]:
            if feature["type"] not in ("pocket", "counterbore") or stock_id not in deps:
                raise GeometryFailure("invalid_dependencies: CNC cuts must depend on stock", fid)
        if sheet_id is not None and feature is not sheet_blanks[0]:
            if feature["type"] not in ("flange", "sheet_cutout") or sheet_id not in deps:
                raise GeometryFailure("invalid_dependencies: sheet metal features must depend on the blank", fid)
        if feature["type"] == "locator" and (lid_id is None or lid_id not in deps):
            raise GeometryFailure("invalid_locator: locating pins require a lid dependency", fid)
        if feature["type"] == "snap_fit" and (lid_id is None or lid_id not in deps):
            raise GeometryFailure("invalid_snap_fit: clips require a lid dependency", fid)
    ordered, complete = [], set()
    while len(ordered) < len(features):
        ready = [f for f in features if f["feature_id"] not in complete and set(f.get("depends_on", [])) <= complete]
        if not ready:
            raise GeometryFailure("cyclic_dependency: feature graph must be acyclic")
        ordered.extend(ready)
        complete.update(f["feature_id"] for f in ready)
    return ordered


def _parameters(feature: dict) -> dict:
    fid, kind, params = feature["feature_id"], feature["type"], feature.get("parameters")
    if not isinstance(params, dict) or set(params) != _PARAMETERS[kind]:
        raise GeometryFailure(f"invalid_parameters: required keys are {sorted(_PARAMETERS[kind])}", fid)
    for key, value in params.items():
        if key == "axis":
            if value not in ("x", "y", "z"):
                raise GeometryFailure("invalid_parameters: axis must be x, y or z", fid)
        elif key == "plane":
            if value not in ("XY", "XZ", "YZ"):
                raise GeometryFailure("invalid_parameters: plane must be XY, XZ or YZ", fid)
        elif key == "side":
            if value not in ("front", "back", "left", "right") or (value in ("left", "right") and kind not in ("locator", "flange")):
                raise GeometryFailure("invalid_parameters: unsupported side", fid)
        elif key == "direction":
            if value not in ("up", "down"):
                raise GeometryFailure("invalid_parameters: direction must be up or down", fid)
        elif key == "shape":
            if value not in ("hole", "slot"):
                raise GeometryFailure("invalid_parameters: sheet cutout shape must be hole or slot", fid)
        elif key == "sketch_id":
            if not isinstance(value, str) or not value:
                raise GeometryFailure("invalid_parameters: sketch_id must be a nonempty string", fid)
        elif key in ("profile_sketch_id", "path_sketch_id"):
            if not isinstance(value, str) or not value:
                raise GeometryFailure(f"invalid_parameters: {key} must be a nonempty string", fid)
        elif key == "section_sketch_ids":
            if not isinstance(value, list) or not 2 <= len(value) <= 8 or len(value) != len(set(value)) or any(not isinstance(item, str) or not item for item in value):
                raise GeometryFailure("invalid_parameters: section_sketch_ids must contain 2 to 8 unique sketch IDs", fid)
        elif key == "ruled":
            if not isinstance(value, bool):
                raise GeometryFailure("invalid_parameters: ruled must be boolean", fid)
        elif key == "target_feature_id":
            if not isinstance(value, str) or not value:
                raise GeometryFailure("invalid_parameters: target_feature_id must be a nonempty string", fid)
        elif key == "edge_set":
            if value != "all":
                raise GeometryFailure("invalid_parameters: edge_set must be all", fid)
        elif key == "reverse":
            if not isinstance(value, bool):
                raise GeometryFailure("invalid_parameters: reverse must be boolean", fid)
        elif key == "draft_angle":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 10:
                raise GeometryFailure("invalid_parameters: draft_angle must be between 0 and 10 degrees", fid)
        elif isinstance(value, bool) or not isinstance(value, (int, float)):
            raise GeometryFailure(f"invalid_parameters: {key} must be finite numeric mm", fid)
        elif abs(value) > 10000:
            raise GeometryFailure(f"invalid_parameters: {key} exceeds worker's 10000 mm limit", fid)
        elif not math.isfinite(value):
            raise GeometryFailure(f"invalid_parameters: {key} must be finite numeric mm", fid)
        elif key not in ("x", "y", "z", "axis_position", "offset") and (value < 0 or (value == 0 and key not in ("gap", "corner_radius", "draft_angle", "hole_clearance", "min_engagement_length", "seal_groove_width", "seal_groove_depth", "clearance", "position", "counterbore_diameter", "counterbore_depth", "corner_relief"))):
            raise GeometryFailure(f"invalid_parameters: {key} must be positive", fid)
    return params


def _rounded_box(length: float, width: float, height: float, radius: float) -> cq.Shape:
    box = cq.Workplane("XY").box(length, width, height, centered=(False, False, False))
    if radius > EPS:
        box = box.edges("|Z").fillet(radius)
    return box.val()


def _rounded_wire(length: float, width: float, radius: float, z: float, x: float = 0, y: float = 0) -> cq.Wire:
    if radius <= EPS:
        return cq.Workplane("XY", origin=(x, y, z)).rect(length, width, centered=False).wire().val()
    q = math.sqrt(0.5)
    return (cq.Workplane("XY", origin=(x, y, z)).moveTo(radius, 0).lineTo(length - radius, 0)
            .threePointArc((length - radius + radius * q, radius - radius * q), (length, radius))
            .lineTo(length, width - radius)
            .threePointArc((length - radius + radius * q, width - radius + radius * q), (length - radius, width))
            .lineTo(radius, width)
            .threePointArc((radius - radius * q, width - radius + radius * q), (0, width - radius))
            .lineTo(0, radius)
            .threePointArc((radius - radius * q, radius - radius * q), (radius, 0)).close().wire().val())


def _rectangle_wire(length: float, width: float, z: float, x: float = 0, y: float = 0) -> cq.Wire:
    return cq.Workplane("XY", origin=(x, y, z)).rect(length, width, centered=False).wire().val()


def _circle_fits_rounded_rect(x: float, y: float, radius: float, length: float, width: float, corner: float) -> bool:
    if x - radius < -EPS or y - radius < -EPS or x + radius > length + EPS or y + radius > width + EPS:
        return False
    corners = (
        (corner, corner, x - radius < corner, y - radius < corner),
        (length - corner, corner, x + radius > length - corner, y - radius < corner),
        (corner, width - corner, x - radius < corner, y + radius > width - corner),
        (length - corner, width - corner, x + radius > length - corner, y + radius > width - corner),
    )
    for cx, cy, touches_x, touches_y in corners:
        in_corner = touches_x and touches_y
        if in_corner and math.hypot(x - cx, y - cy) + radius > corner + EPS:
            return False
    return True


def _locator_center(p: dict, shell: dict, feature_id: str) -> tuple[float, float]:
    shrink = shell["height"] * math.tan(math.radians(shell["draft_angle"]))
    radius = (p["pin_diameter"] + p["clearance"]) / 2
    corner = max(shell["corner_radius"] - shrink, 0)
    if p["pin_diameter"] + p["clearance"] >= shell["wall_thickness"]:
        raise GeometryFailure("locator_hole_too_wide: pin clearance hole must leave material on both sides", feature_id)
    if p["side"] in ("front", "back"):
        if not shrink + corner + radius <= p["position"] <= shell["length"] - shrink - corner - radius:
            raise GeometryFailure("locator_position: pin must lie on a straight top-wall segment", feature_id)
        y = (shrink + shell["wall_thickness"] / 2 if p["side"] == "front"
             else shell["width"] - shrink - shell["wall_thickness"] / 2)
        return p["position"], y
    if not shrink + corner + radius <= p["position"] <= shell["width"] - shrink - corner - radius:
        raise GeometryFailure("locator_position: pin must lie on a straight top-wall segment", feature_id)
    x = (shrink + shell["wall_thickness"] / 2 if p["side"] == "left"
         else shell["length"] - shrink - shell["wall_thickness"] / 2)
    return x, p["position"]


def _locator_pin(p: dict, shell: dict, lid: dict, feature_id: str) -> cq.Solid:
    embed = p["pin_length"] - lid["gap"]
    if embed <= EPS or embed > shell["height"] - shell["floor_thickness"]:
        raise GeometryFailure("locator_length: pin must enter the top wall without reaching the floor", feature_id)
    x, y = _locator_center(p, shell, feature_id)
    root_radius = p["pin_diameter"] / 2
    tip_radius = root_radius - p["pin_length"] * math.tan(math.radians(shell["draft_angle"]))
    if tip_radius <= EPS:
        raise GeometryFailure("locator_draft: draft angle consumes the locating pin", feature_id)
    bottom = shell["height"] + lid["gap"] - p["pin_length"]
    pin = (cq.Solid.makeCylinder(root_radius, p["pin_length"], cq.Vector(x, y, bottom))
           if shell["draft_angle"] <= EPS else
           cq.Solid.makeCone(tip_radius, root_radius, p["pin_length"], cq.Vector(x, y, bottom)))
    return _valid(pin, feature_id)


def _snap_fit_geometry(p: dict, shell: dict, lid: dict, feature_id: str) -> tuple[cq.Solid, cq.Solid]:
    slope = math.tan(math.radians(shell["draft_angle"]))
    shell_shrink = shell["height"] * slope
    if p["clearance"] <= EPS:
        raise GeometryFailure("invalid_snap_fit: a positive beam and window clearance is required", feature_id)
    z0 = shell["height"] + lid["gap"] - p["beam_length"]
    window_top = z0 + p["hook_height"] + p["clearance"]
    if z0 <= shell["floor_thickness"] or window_top >= shell["height"]:
        raise GeometryFailure("invalid_snap_fit: beam hook and shell window must remain inside the side wall", feature_id)
    outer_corner = max(shell["corner_radius"] - shell_shrink, 0)
    cavity_corner = max(shell["corner_radius"] - shell["wall_thickness"] - shell_shrink, 0)
    half_window = p["beam_width"] / 2 + p["clearance"]
    half_head = p["beam_width"] / 2 + p["hook_overhang"]
    if (p["position"] < shell_shrink + outer_corner + half_window
            or p["position"] > shell["length"] - shell_shrink - outer_corner - half_window
            or p["position"] < shell_shrink + shell["wall_thickness"] + cavity_corner + half_head
            or p["position"] > shell["length"] - shell_shrink - shell["wall_thickness"] - cavity_corner - half_head):
        raise GeometryFailure("invalid_snap_fit: hook and shell window must fit on a straight wall segment", feature_id)

    x0 = p["position"] - p["beam_width"] / 2
    head_x = p["position"] - half_head
    neck_z = p["hook_height"]
    if p["side"] == "front":
        outer_y0, outer_yh = z0 * slope, shell["height"] * slope
        inner_yh = shell["wall_thickness"] + (z0 + neck_z) * slope
        beam_y0, beam_yh = outer_y0 - p["clearance"] - p["beam_thickness"], outer_yh - p["clearance"] - p["beam_thickness"]
        beam_inner_y0, beam_inner_yh = outer_y0 - p["clearance"], outer_yh - p["clearance"]
        neck_range = (beam_inner_y0, inner_yh + p["clearance"])
        head_range = (inner_yh + p["clearance"], inner_yh + p["clearance"] + p["hook_depth"])
        window_range = (outer_y0 - EPS, shell["wall_thickness"] + window_top * slope + EPS)
        connector_range = (beam_yh, shell_shrink + EPS)
    else:
        outer_y0, outer_yh = shell["width"] - z0 * slope, shell["width"] - shell["height"] * slope
        inner_yh = shell["width"] - shell["wall_thickness"] - (z0 + neck_z) * slope
        beam_y0, beam_yh = outer_y0 + p["clearance"], outer_yh + p["clearance"]
        beam_inner_y0, beam_inner_yh = outer_y0 + p["clearance"], outer_yh + p["clearance"]
        neck_range = (inner_yh - p["clearance"], beam_inner_y0 + p["beam_thickness"])
        head_range = (inner_yh - p["clearance"] - p["hook_depth"], inner_yh - p["clearance"])
        window_range = (shell["width"] - shell["wall_thickness"] - window_top * slope - EPS, outer_y0 + EPS)
        connector_range = (shell["width"] - shell_shrink - EPS, beam_yh + p["beam_thickness"])

    beam_bottom = _rectangle_wire(p["beam_width"], p["beam_thickness"], z0, x0, beam_y0)
    beam_top = _rectangle_wire(p["beam_width"], p["beam_thickness"], shell["height"], x0, beam_yh)
    beam = cq.Solid.makeLoft([beam_bottom, beam_top], ruled=True)
    connector = cq.Solid.makeBox(p["beam_width"], connector_range[1] - connector_range[0], lid["gap"] + EPS,
                                 cq.Vector(x0, connector_range[0], shell["height"]))
    neck = cq.Solid.makeBox(p["beam_width"], neck_range[1] - neck_range[0], neck_z,
                            cq.Vector(x0, neck_range[0], z0))
    head = cq.Solid.makeBox(p["beam_width"] + 2 * p["hook_overhang"], head_range[1] - head_range[0], neck_z,
                            cq.Vector(head_x, head_range[0], z0))
    clip = beam.fuse(connector).fuse(neck).fuse(head).clean()
    _valid(clip, feature_id)
    window = cq.Solid.makeBox(p["beam_width"] + 2 * p["clearance"], window_range[1] - window_range[0],
                              p["hook_height"] + p["clearance"] + 2 * EPS,
                              cq.Vector(x0 - p["clearance"], window_range[0], z0 - EPS))
    _valid(window, feature_id)
    return clip, window


def _drafted_rounded_box(length: float, width: float, height: float, radius: float, angle: float, feature_id: str) -> cq.Shape:
    if angle <= EPS:
        return _rounded_box(length, width, height, radius)
    shrink = height * math.tan(math.radians(angle))
    top_length, top_width = length - 2 * shrink, width - 2 * shrink
    if min(top_length, top_width) <= EPS:
        raise GeometryFailure("draft_angle_consumes_profile: drafted sides collapse before the top", feature_id)
    bottom = _rounded_wire(length, width, radius, 0)
    top = _rounded_wire(top_length, top_width, max(radius - shrink, 0), height, shrink, shrink)
    return cq.Solid.makeLoft([bottom, top], ruled=True)


def _drafted_rectangle(length: float, width: float, height: float, angle: float, x: float, y: float, z: float, feature_id: str) -> cq.Shape:
    if angle <= EPS:
        return cq.Solid.makeBox(length, width, height, cq.Vector(x, y, z))
    shrink = height * math.tan(math.radians(angle))
    top_length, top_width = length - 2 * shrink, width - 2 * shrink
    if min(top_length, top_width) <= EPS:
        raise GeometryFailure("draft_angle_consumes_profile: drafted sides collapse before the top", feature_id)
    bottom = _rectangle_wire(length, width, z, x, y)
    top = _rectangle_wire(top_length, top_width, z + height, x + shrink, y + shrink)
    return cq.Solid.makeLoft([bottom, top], ruled=True)


def _valid(shape: cq.Shape, feature_id: str, solids: int = 1) -> cq.Shape:
    if shape.isNull() or not shape.isValid() or len(shape.Solids()) != solids or not math.isfinite(shape.Volume()) or shape.Volume() <= EPS:
        raise GeometryFailure("invalid_solid: empty, invalid or disconnected geometry", feature_id)
    return shape


def _require_each_cut_profile_intersects(body: cq.Shape, cutter: cq.Compound, feature_id: str) -> None:
    for profile in cutter.Solids():
        volume = body.intersect(profile).Volume()
        if not math.isfinite(volume) or volume <= EPS:
            raise GeometryFailure("invalid_cut: every polygon must remove target material", feature_id)


def _plane_for_sketch(report: dict, origin) -> cq.Plane:
    plane_axes = {
        "XY": ((1, 0, 0), (0, 0, 1)),
        "XZ": ((1, 0, 0), (0, -1, 0)),
        "YZ": ((0, 1, 0), (1, 0, 0)),
    }
    x_dir, normal = plane_axes[report["plane"]]
    return cq.Plane(origin=cq.Vector(*origin), xDir=cq.Vector(*x_dir), normal=cq.Vector(*normal))


def _profile_wire(sketch_data, feature_id: str, *, closed=True) -> cq.Wire:
    report, wires, origin, raw = sketch_data
    if report["status"] in ("contradictory", "invalid_geometry"):
        raise GeometryFailure("invalid_sketch: the referenced sketch did not solve", feature_id)
    if len(wires) != 1 or (closed and not wires[0].IsClosed()):
        requirement = "exactly one closed" if closed else "exactly one"
        raise GeometryFailure(f"invalid_profile: operation requires {requirement} nonconstruction wire", feature_id)
    return wires[0].moved(_plane_for_sketch(report, origin).location)


def _sheet_flange(p: dict, blank: dict, feature_id: str) -> cq.Solid:
    thickness = blank["thickness"]
    outer_radius = p["inside_radius"] + thickness
    edge_length = blank["length"] if p["side"] in ("front", "back") else blank["width"]
    if (p["corner_relief"] + EPS < outer_radius
            or p["position"] < p["corner_relief"]
            or p["position"] + p["length"] > edge_length - p["corner_relief"]):
        raise GeometryFailure("flange_corner_relief: flange must leave relief greater than its bend radius at both ends", feature_id)
    axes = {
        "front": ((0, 0, 0), (1, 0, 0), (0, -1, 0)),
        "back": ((0, blank["width"], 0), (1, 0, 0), (0, 1, 0)),
        "left": ((0, 0, 0), (0, 1, 0), (-1, 0, 0)),
        "right": ((blank["length"], 0, 0), (0, 1, 0), (1, 0, 0)),
    }
    origin, axis, outward = axes[p["side"]]
    outward = cq.Vector(*outward)
    start = cq.Vector(*origin) + cq.Vector(*(value * p["position"] for value in axis))

    def point(distance, z):
        vertical = z if p["direction"] == "up" else thickness - z
        return start + outward.multiply(distance) + cq.Vector(0, 0, vertical)

    inner, outer, height = p["inside_radius"], outer_radius, p["height"]
    half = math.sqrt(0.5)
    p0 = point(0, 0)
    p1 = point(outer, outer)
    p2 = point(outer, outer + height)
    p3 = point(inner, outer + height)
    p4 = point(inner, outer)
    p5 = point(0, thickness)
    outer_mid = point(outer * half, outer - outer * half)
    inner_mid = point(inner * half, outer - inner * half)
    wire = cq.Wire.assembleEdges([
        cq.Edge.makeThreePointArc(p0, outer_mid, p1), cq.Edge.makeLine(p1, p2),
        cq.Edge.makeLine(p2, p3), cq.Edge.makeLine(p3, p4),
        cq.Edge.makeThreePointArc(p4, inner_mid, p5), cq.Edge.makeLine(p5, p0),
    ])
    face = cq.Face.makeFromWires(wire)
    if not face.isValid() or face.Area() <= EPS:
        raise GeometryFailure("invalid_flange_profile: bent sheet cross-section is not a closed face", feature_id)
    return _valid(cq.Solid.extrudeLinear(wire, [], cq.Vector(*(value * p["length"] for value in axis))), feature_id)


def _rectangle_union_loops(rectangles: list[tuple[float, float, float, float]]) -> list[list[tuple[float, float]]]:
    rectangles = [tuple(round(value, 9) for value in rect) for rect in rectangles]
    xs = sorted({value for x0, _, x1, _ in rectangles for value in (x0, x1)})
    ys = sorted({value for _, y0, _, y1 in rectangles for value in (y0, y1)})
    occupied = {
        (i, j)
        for i, (x0, x1) in enumerate(zip(xs, xs[1:]))
        for j, (y0, y1) in enumerate(zip(ys, ys[1:]))
        if any(x0 < (x0 + x1) / 2 < x1 and y0 < (y0 + y1) / 2 < y1
               and rx0 <= (x0 + x1) / 2 <= rx1 and ry0 <= (y0 + y1) / 2 <= ry1
               for rx0, ry0, rx1, ry1 in rectangles)
    }
    edges = set()
    for i, j in occupied:
        x0, x1 = xs[i], xs[i + 1]
        y0, y1 = ys[j], ys[j + 1]
        if (i, j - 1) not in occupied: edges.add(((x0, y0), (x1, y0)))
        if (i + 1, j) not in occupied: edges.add(((x1, y0), (x1, y1)))
        if (i, j + 1) not in occupied: edges.add(((x1, y1), (x0, y1)))
        if (i - 1, j) not in occupied: edges.add(((x0, y1), (x0, y0)))

    outgoing: dict[tuple[float, float], set[tuple[tuple[float, float], tuple[float, float]]]] = {}
    for edge in edges:
        outgoing.setdefault(edge[0], set()).add(edge)

    def direction(edge):
        dx, dy = edge[1][0] - edge[0][0], edge[1][1] - edge[0][1]
        return 0 if dx > 0 else 1 if dy > 0 else 2 if dx < 0 else 3

    loops = []
    while edges:
        edge = min(edges)
        start = edge[0]
        points = [start]
        while True:
            edges.remove(edge)
            end = edge[1]
            if end == start:
                break
            points.append(end)
            choices = [candidate for candidate in outgoing.get(end, ()) if candidate in edges]
            if not choices:
                raise GeometryFailure("flat_pattern_outline: rectangle union did not form closed contours")
            incoming = direction(edge)
            turn_order = {1: 0, 0: 1, 3: 2, 2: 3}
            edge = min(choices, key=lambda candidate: turn_order[(direction(candidate) - incoming) % 4])
        if len(points) < 4:
            raise GeometryFailure("flat_pattern_outline: developed sheet contour is degenerate")
        simplified = []
        for point in points:
            while len(simplified) >= 2:
                a, b = simplified[-2:]
                if abs((b[0] - a[0]) * (point[1] - b[1]) - (b[1] - a[1]) * (point[0] - b[0])) > 1e-9:
                    break
                simplified.pop()
            simplified.append(point)
        while len(simplified) >= 3:
            a, b, c = simplified[-2], simplified[-1], simplified[0]
            if abs((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])) > 1e-9:
                break
            simplified.pop()
        loops.append(simplified)
    return loops


def _sheet_flat_pattern(project: dict, blank_feature: dict, features: list[dict], parameters: dict,
                        output_dir: Path, *, bend_data: dict | None = None,
                        material_grade: str | None = None, file_name: str = "model.dxf",
                        use_project_source: bool = True) -> dict:
    blank = parameters[blank_feature["feature_id"]]
    flanges = [feature for feature in features if feature["type"] == "flange"]
    if use_project_source:
        bend_data = project.get("spec", {}).get("sheet_metal_bend_data")
    grade = material_grade if material_grade is not None else project.get("spec", {}).get("material", {}).get("name", "")
    allowances = []
    if flanges and not bend_data:
        return {"design_version": project["current_version"], "status": "not_checked",
                "reason": "missing_bend_data", "source": None, "bend_allowances": []}
    if flanges:
        thickness_matches = math.isclose(bend_data["thickness_mm"], blank["thickness"], rel_tol=0, abs_tol=1e-7)
        material_matches = bend_data["material_grade"].strip().casefold() == grade.strip().casefold()
        radii_match = all(math.isclose(bend_data["inside_radius_mm"], parameters[feature["feature_id"]]["inside_radius"],
                                       rel_tol=0, abs_tol=1e-7) for feature in flanges)
        if not (thickness_matches and material_matches and radii_match):
            return {"design_version": project["current_version"], "status": "invalid_data",
                    "reason": "source_mismatch", "source": bend_data, "bend_allowances": []}
        k_factor = bend_data["k_factor"]
        intervals: dict[str, list[tuple[float, float]]] = {}
        for feature in flanges:
            p = parameters[feature["feature_id"]]
            interval = (p["position"], p["position"] + p["length"])
            side_intervals = intervals.setdefault(p["side"], [])
            if any(max(interval[0], other[0]) < min(interval[1], other[1]) - EPS for other in side_intervals):
                return {"design_version": project["current_version"], "status": "overlap",
                        "reason": "developed_overlap", "source": bend_data, "bend_allowances": []}
            side_intervals.append(interval)
            allowance = math.pi / 2 * (p["inside_radius"] + k_factor * blank["thickness"])
            allowances.append({"feature_id": feature["feature_id"], "angle_degrees": 90,
                               "inside_radius_mm": p["inside_radius"], "thickness_mm": blank["thickness"],
                               "k_factor": k_factor, "allowance_mm": allowance})

    rectangles = [(0, 0, blank["length"], blank["width"])]
    bend_lines = []
    for feature in flanges:
        p = parameters[feature["feature_id"]]
        allowance = next(item["allowance_mm"] for item in allowances if item["feature_id"] == feature["feature_id"])
        extension = p["height"] + allowance
        if p["side"] == "front":
            rectangles.append((p["position"], -extension, p["position"] + p["length"], 0))
            bend_lines.append(((p["position"], 0), (p["position"] + p["length"], 0), p["direction"]))
        elif p["side"] == "back":
            rectangles.append((p["position"], blank["width"], p["position"] + p["length"], blank["width"] + extension))
            bend_lines.append(((p["position"], blank["width"]), (p["position"] + p["length"], blank["width"]), p["direction"]))
        elif p["side"] == "left":
            rectangles.append((-extension, p["position"], 0, p["position"] + p["length"]))
            bend_lines.append(((0, p["position"]), (0, p["position"] + p["length"]), p["direction"]))
        else:
            rectangles.append((blank["length"], p["position"], blank["length"] + extension, p["position"] + p["length"]))
            bend_lines.append(((blank["length"], p["position"]), (blank["length"], p["position"] + p["length"]), p["direction"]))

    document = ezdxf.new("R2010")
    document.header["$INSUNITS"] = 4
    for name, color in (("CUT", 7), ("BEND_UP", 3), ("BEND_DOWN", 1)):
        document.layers.new(name, dxfattribs={"color": color})
    modelspace = document.modelspace()
    for loop in _rectangle_union_loops(rectangles):
        modelspace.add_lwpolyline(loop, close=True, dxfattribs={"layer": "CUT"})
    for start, end, direction_name in bend_lines:
        modelspace.add_line(start, end, dxfattribs={"layer": "BEND_UP" if direction_name == "up" else "BEND_DOWN"})
    for feature in features:
        if feature["type"] != "sheet_cutout":
            continue
        p = parameters[feature["feature_id"]]
        if p["shape"] == "hole":
            modelspace.add_circle((p["x"], p["y"]), p["length"] / 2, dxfattribs={"layer": "CUT"})
        elif p["corner_radius"] <= EPS:
            modelspace.add_lwpolyline([(p["x"], p["y"]), (p["x"] + p["length"], p["y"]),
                                      (p["x"] + p["length"], p["y"] + p["width"]), (p["x"], p["y"] + p["width"])],
                                     close=True, dxfattribs={"layer": "CUT"})
        else:
            x, y, length, width, radius = p["x"], p["y"], p["length"], p["width"], p["corner_radius"]
            bulge = math.tan(math.pi / 8)
            modelspace.add_lwpolyline([
                (x + radius, y, 0), (x + length - radius, y, bulge),
                (x + length, y + radius, 0), (x + length, y + width - radius, bulge),
                (x + length - radius, y + width, 0), (x + radius, y + width, bulge),
                (x, y + width - radius, 0), (x, y + radius, bulge),
            ], format="xyb", close=True, dxfattribs={"layer": "CUT"})

    path = output_dir / file_name
    document.saveas(path)
    content = path.read_bytes()
    if not content:
        raise GeometryFailure("flat_pattern_export: DXF output is empty")
    return {"design_version": project["current_version"], "status": "available", "reason": None,
            "file_name": path.name, "size": len(content), "sha256": sha256(content).hexdigest(),
            "source": bend_data if flanges else None, "bend_allowances": allowances}


def _make_feature(feature: dict, p: dict, shell: dict, sketches: dict, bosses: list[dict], locators: list[dict], snaps: list[dict], target_shape: cq.Shape | None = None) -> cq.Shape:
    kind, fid = feature["type"], feature["feature_id"]
    if kind == "sheet_blank":
        return _valid(cq.Solid.makeBox(p["length"], p["width"], p["thickness"]), fid)
    if kind == "flange":
        return _sheet_flange(p, shell, fid)
    if kind == "sheet_cutout":
        if p["shape"] == "hole":
            cutter = cq.Solid.makeCylinder(p["length"] / 2, shell["thickness"] + 2 * EPS,
                                           cq.Vector(p["x"], p["y"], -EPS))
        else:
            wire = _rounded_wire(p["length"], p["width"], p["corner_radius"], -EPS, p["x"], p["y"])
            cutter = cq.Solid.extrudeLinear(wire, [], cq.Vector(0, 0, shell["thickness"] + 2 * EPS))
        return _valid(cutter, fid)
    if kind == "stock":
        return _valid(cq.Solid.makeBox(p["length"], p["width"], p["height"]), fid)
    if kind == "pocket":
        bounds = target_shape.BoundingBox() if target_shape is not None else None
        x = (bounds.xmin if bounds is not None else 0) + p["x"]
        y = (bounds.ymin if bounds is not None else 0) + p["y"]
        z = (bounds.zmax if bounds is not None else shell["height"]) - p["depth"]
        wire = _rounded_wire(p["length"], p["width"], p["corner_radius"], z, x, y)
        return _valid(cq.Solid.extrudeLinear(wire, [], cq.Vector(0, 0, p["depth"] + EPS)), fid)
    if kind == "counterbore":
        bounds = target_shape.BoundingBox() if target_shape is not None else None
        x = (bounds.xmin if bounds is not None else 0) + p["x"]
        y = (bounds.ymin if bounds is not None else 0) + p["y"]
        top = bounds.zmax if bounds is not None else shell["height"]
        radius = p["hole_diameter"] / 2
        drill = cq.Solid.makeCylinder(radius, p["depth"] + EPS,
                                     cq.Vector(x, y, top - p["depth"]))
        if p["counterbore_diameter"] > 0:
            counter = cq.Solid.makeCylinder(p["counterbore_diameter"] / 2, p["counterbore_depth"] + EPS,
                                            cq.Vector(x, y, top - p["counterbore_depth"]))
            drill = drill.fuse(counter).clean()
        return _valid(drill, fid)
    length, width, height = shell["length"], shell["width"], shell["height"]
    wall, floor = shell["wall_thickness"], shell["floor_thickness"]
    if kind == "shell":
        if 2 * wall >= min(length, width) or floor >= height:
            raise GeometryFailure("empty_cavity: wall/floor thickness consumes the enclosure", fid)
        if p["corner_radius"] >= min(length, width) / 2:
            raise GeometryFailure("invalid_radius: corner radius must be less than half the shortest side", fid)
        angle = p["draft_angle"]
        shrink = math.tan(math.radians(angle))
        outer = _drafted_rounded_box(length, width, height, p["corner_radius"], angle, fid)
        inner_height = height - floor + EPS
        inner_length = length - 2 * wall - 2 * floor * shrink
        inner_width = width - 2 * wall - 2 * floor * shrink
        inner_radius = max(p["corner_radius"] - wall - floor * shrink, 0)
        inner = _drafted_rounded_box(inner_length, inner_width, inner_height,
                                     inner_radius, angle, fid)
        inner = inner.translate((wall + floor * shrink, wall + floor * shrink, floor))
        return _valid(outer.cut(inner).clean(), fid)
    if kind == "lid":
        thickness, angle = p["thickness"], shell["draft_angle"]
        shell_shrink = height * math.tan(math.radians(angle))
        lid_length, lid_width = length - 2 * shell_shrink, width - 2 * shell_shrink
        lid_radius = max(shell["corner_radius"] - shell_shrink, 0)
        body = _drafted_rounded_box(lid_length, lid_width, thickness, lid_radius, angle, fid)
        shrink = thickness * math.tan(math.radians(angle))
        holes = []
        bores = []
        if ((p["seal_groove_width"] == 0) != (p["seal_groove_depth"] == 0)
                or p["seal_groove_depth"] >= thickness):
            raise GeometryFailure("invalid_seal_groove: width and depth must be enabled together below lid thickness", fid)
        for boss in bosses:
            boss_radius = boss["outer_diameter"] / 2
            if (boss["hole_diameter"] >= boss["outer_diameter"]
                    or boss["x"] - boss_radius < wall or boss["x"] + boss_radius > length - wall
                    or boss["y"] - boss_radius < wall or boss["y"] + boss_radius > width - wall
                    or floor + boss["height"] > height):
                # Let the boss feature report its own invalid geometry after this dependent lid is built.
                continue
            hole_radius = (boss["screw_shank_diameter"] + p["hole_clearance"]) / 2
            bottom_radius = hole_radius - shrink
            if bottom_radius <= EPS:
                raise GeometryFailure("invalid_lid_hole: draft angle consumes the screw clearance hole", fid)
            local_x, local_y = boss["x"] - shell_shrink, boss["y"] - shell_shrink
            if (not _circle_fits_rounded_rect(local_x, local_y, bottom_radius, lid_length, lid_width, lid_radius)
                    or not _circle_fits_rounded_rect(local_x - shrink, local_y - shrink, hole_radius,
                                                     lid_length - 2 * shrink, lid_width - 2 * shrink,
                                                     max(lid_radius - shrink, 0))):
                raise GeometryFailure("invalid_lid_hole: screw clearance hole does not fit the drafted lid", fid)
            if any(math.hypot(boss["x"] - x, boss["y"] - y) < hole_radius + other_radius - EPS for x, y, other_radius in holes):
                raise GeometryFailure("overlapping_lid_holes: screw clearance holes overlap", fid)
            bore = (cq.Solid.makeCylinder(hole_radius, thickness, cq.Vector(local_x, local_y, 0))
                    if shrink <= EPS else cq.Solid.makeCone(bottom_radius, hole_radius, thickness,
                                                             cq.Vector(local_x, local_y, 0)))
            body = body.cut(bore)
            holes.append((boss["x"], boss["y"], hole_radius))
            bores.append(bore)
        if p["seal_groove_width"] > 0:
            inset, groove_width = p["seal_groove_inset"], p["seal_groove_width"]
            outer_length, outer_width = lid_length - 2 * inset, lid_width - 2 * inset
            inner_length, inner_width = outer_length - 2 * groove_width, outer_width - 2 * groove_width
            outer_radius = max(lid_radius - inset, 0)
            inner_radius = max(outer_radius - groove_width, 0)
            if min(outer_length, outer_width, inner_length, inner_width) <= EPS:
                raise GeometryFailure("invalid_seal_groove: inset and width consume the lid", fid)
            outer_wire = _rounded_wire(outer_length, outer_width, outer_radius, 0, inset, inset)
            inner_wire = _rounded_wire(inner_length, inner_width, inner_radius, 0, inset + groove_width, inset + groove_width)
            face = cq.Face.makeFromWires(outer_wire, [inner_wire])
            groove = cq.Solid.extrudeLinear(outer_wire, [inner_wire], cq.Vector(0, 0, p["seal_groove_depth"]))
            if not face.isValid() or face.Area() <= EPS or not groove.isValid():
                raise GeometryFailure("invalid_seal_groove: groove profile is not a valid closed ring", fid)
            if any(groove.intersect(bore).Volume() > EPS for bore in bores):
                raise GeometryFailure("invalid_seal_groove: groove intersects a screw hole", fid)
            body = body.cut(groove).clean()
            if not body.isValid() or body.Volume() <= EPS:
                raise GeometryFailure("invalid_seal_groove: groove breaks through or disconnects the lid", fid)
        groove_shape = groove if p["seal_groove_width"] > 0 else None
        snap_clips = []
        for locator in locators:
            locator_id, lp = locator["feature_id"], locator["parameters"]
            pin = _locator_pin(lp, shell, p, locator_id).translate((-shell_shrink, -shell_shrink, -height - p["gap"]))
            if any(pin.intersect(bore).Volume() > EPS for bore in bores):
                raise GeometryFailure("locator_pin_interference: locating pin conflicts with the screw pattern", locator_id)
            if groove_shape is not None and groove_shape.intersect(pin).Volume() > EPS:
                raise GeometryFailure("locator_pin_interference: seal groove removes locating pin support", locator_id)
            body = body.fuse(pin).clean()
            if not body.isValid() or len(body.Solids()) != 1:
                raise GeometryFailure("locator_pin_disconnected: locating pin must join the lid", locator_id)
        for snap in snaps:
            snap_id = snap["feature_id"]
            clip = snap["clip"].translate((-shell_shrink, -shell_shrink, -height - p["gap"]))
            if groove_shape is not None and groove_shape.intersect(clip).Volume() > EPS:
                raise GeometryFailure("snap_fit_interference: seal groove removes snap clip support", snap_id)
            if any(clip.intersect(previous).Volume() > EPS for previous in snap_clips):
                raise GeometryFailure("snap_fit_overlap: lid clips must remain separate", snap_id)
            body = body.fuse(clip).clean()
            if not body.isValid() or len(body.Solids()) != 1:
                raise GeometryFailure("snap_fit_disconnected: clip must join the lid", snap_id)
            snap_clips.append(clip)
        return _valid(body.clean().translate((shell_shrink, shell_shrink, height + p["gap"])), fid)
    if kind == "component":
        return _valid(cq.Solid.makeBox(p["length"], p["width"], p["height"], cq.Vector(p["x"], p["y"], p["z"])), fid)
    if kind == "sweep":
        profile, path = sketches.get(p["profile_sketch_id"]), sketches.get(p["path_sketch_id"])
        if profile is None or path is None:
            raise GeometryFailure("missing_sketch: sweep profile or path does not exist", fid)
        profile_wire = _profile_wire(profile, fid)
        path_wire = _profile_wire(path, fid, closed=False)
        return _valid(cq.Solid.sweep(profile_wire, [], path_wire, True, False), fid)
    if kind == "loft":
        sections = [sketches.get(sketch_id) for sketch_id in p["section_sketch_ids"]]
        if any(section is None for section in sections):
            raise GeometryFailure("missing_sketch: one or more loft sections do not exist", fid)
        wires = [_profile_wire(section, fid) for section in sections]
        return _valid(cq.Solid.makeLoft(wires, p["ruled"]), fid)
    if kind in ("extrude", "cut", "hole", "revolve"):
        item = sketches.get(p["sketch_id"])
        if item is None:
            raise GeometryFailure("missing_sketch: the referenced sketch does not exist", fid)
        profile_entities = [entity for entity in item[3]["entities"] if not entity.get("construction")]
        if kind == "hole" and (len(profile_entities) != 1 or profile_entities[0].get("type") != "circle"):
            raise GeometryFailure("invalid_hole: a hole requires one complete circle", fid)
        if kind == "cut" and len(item[1]) > 1:
            # shortcut: multiwire cuts support standard planes and line/circular profiles only; add CAD/STEP coverage before other curves.
            profile_types = {entity.get("type") for entity in profile_entities}
            if (item[0]["plane"] not in ("XY", "XZ", "YZ") or not profile_entities
                    or not profile_types <= {"line", "arc", "circle"}
                    or item[0]["closed_wire_count"] != len(item[1])):
                raise GeometryFailure("invalid_profile: multiple cut wires require closed XY/XZ/YZ lines, arcs or circles", fid)
            plane = _plane_for_sketch(item[0], item[2])
            wires = [wire.moved(plane.location) for wire in item[1]]
            try:
                faces = [cq.Face.makeFromWires(wire) for wire in wires]
                if any(not face.isValid() or face.Area() <= EPS for face in faces):
                    raise ValueError("profile does not enclose a finite area")
                if any(faces[index].intersect(faces[other]).Area() > EPS
                       for index in range(len(faces)) for other in range(index + 1, len(faces))):
                    raise ValueError("multiple cut polygons must be disjoint and cannot nest")
            except Exception as exc:
                if isinstance(exc, GeometryFailure):
                    raise
                raise GeometryFailure(f"invalid_profile: {exc}", fid) from exc
            distance = -p["length"] if p["reverse"] else p["length"]
            cutters = [_valid(cq.Solid.extrudeLinear(wire, [], plane.zDir * distance), fid)
                       for wire in wires]
            return _valid(cq.Compound.makeCompound(cutters), fid, solids=len(cutters))
        world_wire = _profile_wire(item, fid)
        try:
            face = cq.Face.makeFromWires(world_wire)
            if not face.isValid() or face.Area() <= EPS:
                raise ValueError("profile does not enclose a finite area")
        except Exception as exc:
            raise GeometryFailure(f"invalid_profile: {exc}", fid) from exc
        plane = _plane_for_sketch(item[0], item[2])
        if kind == "revolve":
            if p["axis"] == "x":
                local_start, local_end = (0, p["axis_position"]), (1, p["axis_position"])
            else:
                local_start, local_end = (p["axis_position"], 0), (p["axis_position"], 1)
            axis_start, axis_end = plane.toWorldCoords(local_start), plane.toWorldCoords(local_end)
            return _valid(cq.Solid.revolve(world_wire, [], p["angle_degrees"], axis_start, axis_end), fid)
        distance = -p["length"] if p["reverse"] else p["length"]
        return _valid(cq.Solid.extrudeLinear(world_wire, [], plane.zDir * distance), fid)
    if kind == "boss":
        r = p["outer_diameter"] / 2
        if p["hole_diameter"] >= p["outer_diameter"]:
            raise GeometryFailure("invalid_boss: hole must be smaller than outer diameter", fid)
        if p["x"] - r < wall or p["x"] + r > length - wall or p["y"] - r < wall or p["y"] + r > width - wall:
            raise GeometryFailure("invalid_boss: boss must remain inside the cavity footprint", fid)
        if floor + p["height"] > height:
            raise GeometryFailure("invalid_boss: boss extends above the shell", fid)
        taper = p["height"] * math.tan(math.radians(shell["draft_angle"]))
        inner_bottom, inner_top = p["hole_diameter"] / 2, p["hole_diameter"] / 2 + taper
        outer_top = r - taper
        if min(outer_top, inner_top) <= EPS or inner_top >= outer_top:
            raise GeometryFailure("invalid_boss_draft: draft angle closes the boss wall or screw bore", fid)
        # The blind bore widens toward the pull opening and ends at the floor.
        outer = (cq.Solid.makeCylinder(r, p["height"], cq.Vector(p["x"], p["y"], floor))
                 if taper <= EPS else cq.Solid.makeCone(r, outer_top, p["height"], cq.Vector(p["x"], p["y"], floor)))
        bore = (cq.Solid.makeCylinder(inner_bottom, p["height"], cq.Vector(p["x"], p["y"], floor))
                if taper <= EPS else cq.Solid.makeCone(inner_bottom, inner_top, p["height"], cq.Vector(p["x"], p["y"], floor)))
        return _valid(outer.cut(bore), fid)
    if kind == "rib":
        dx, dy = (p["length"], p["thickness"]) if p["axis"] == "x" else (p["thickness"], p["length"])
        if p["x"] < wall or p["y"] < wall or p["x"] + dx > length - wall or p["y"] + dy > width - wall or floor + p["height"] > height:
            raise GeometryFailure("invalid_rib: rib must remain inside the cavity", fid)
        return _valid(_drafted_rectangle(dx, dy, p["height"], shell["draft_angle"], p["x"], p["y"], floor, fid), fid)
    if p["x"] < 0 or p["x"] + p["width"] > length or p["z"] < floor or p["z"] + p["height"] > height:
        raise GeometryFailure("invalid_opening: opening must lie on the selected wall above the floor", fid)
    draft = math.tan(math.radians(shell["draft_angle"]))
    if p["side"] == "front":
        bottom, top = wall + p["z"] * draft + EPS, wall + (p["z"] + p["height"]) * draft + EPS
        points = ((-EPS, p["z"]), (bottom, p["z"]), (top, p["z"] + p["height"]),
                  (-EPS, p["z"] + p["height"]))
    else:
        bottom = width - wall - p["z"] * draft - EPS
        top = width - wall - (p["z"] + p["height"]) * draft - EPS
        points = ((bottom, p["z"]), (width + EPS, p["z"]),
                  (width + EPS, p["z"] + p["height"]), (top, p["z"] + p["height"]))
    profile = cq.Wire.makePolygon([cq.Vector(0, y, z) for y, z in points], close=True)
    cutter = cq.Solid.extrudeLinear(profile, [], cq.Vector(p["width"], 0, 0)).translate((p["x"], 0, 0))
    return _valid(cutter, fid)


def _bbox(shape: cq.Shape) -> dict:
    # BoundingBox() can include mesh deflection, so measure analytic geometry for version/export checks.
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape.wrapped, box, False, False)
    values = box.Get()
    return {"min": list(values[:3]), "max": list(values[3:])}


# shortcut: six-decimal geometric signatures are revision-local; keep duplicate signatures unselectable and upgrade to canonical OCCT subshape serialization before cross-revision rebinding.
def _topology_coordinates(values) -> list[float]:
    return [0.0 if abs(value) < 5e-7 else round(float(value), 6) for value in values]


def _topology_point(point) -> list[float]:
    return _topology_coordinates(point.toTuple())


def _edge_topology_signature(edge) -> tuple[str, dict]:
    length = float(edge.Length())
    try:
        samples = [_topology_point(edge.positionAt(length * ratio, mode="length"))
                   for ratio in (0, 0.25, 0.5, 0.75, 1)]
    except Exception:
        point = _topology_point(edge.Center())
        samples = [point, point, point, point, point]
    canonical = min(samples, list(reversed(samples)))
    bounds = _bbox(edge)
    descriptor = {
        "geometry_type": edge.geomType(), "length_mm": round(length, 6),
        "points": canonical,
        "bbox": {key: _topology_coordinates(value) for key, value in bounds.items()},
    }
    signature = json.dumps(descriptor, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return signature, descriptor


def _face_topology_signature(face) -> tuple[str, dict]:
    bounds = _bbox(face)
    try:
        normal = _topology_point(face.normalAt())
    except Exception:
        normal = None
    descriptor = {
        "geometry_type": face.geomType(), "area_mm2": round(float(face.Area()), 6),
        "point_mm": _topology_point(face.Center()), "normal": normal,
        "bbox": {key: _topology_coordinates(values) for key, values in bounds.items()},
        "edges": sorted(_edge_topology_signature(edge)[0] for edge in face.Edges()),
    }
    signature = json.dumps(descriptor, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return signature, descriptor


def _topology_preview(shape: cq.Shape, fid: str, design_version: int) -> tuple[dict, list[dict]]:
    edges = shape.Edges()
    edge_records = []
    for edge in edges:
        signature, descriptor = _edge_topology_signature(edge)
        try:
            points, _ = edge.sample(0.15)
        except Exception as exc:
            raise GeometryFailure("tessellation_failure: OCCT edge sampling did not finish", fid) from exc
        polyline = [_topology_point(point) for point in points]
        if len(polyline) < 2:
            polyline = [_topology_point(edge.startPoint()), _topology_point(edge.endPoint())]
        segments = list(zip(polyline, polyline[1:]))
        if edge.IsClosed() and len(polyline) > 2:
            segments.append((polyline[-1], polyline[0]))
        edge_records.append((edge, signature, descriptor, segments))

    edge_counts: dict[str, int] = {}
    for _, signature, _, _ in edge_records:
        edge_counts[signature] = edge_counts.get(signature, 0) + 1
    edge_fingerprints = {signature: sha256(signature.encode()).hexdigest() for signature in edge_counts}
    edge_ids = {signature: brep_reference_id(design_version, fid, "edge", edge_fingerprints[signature])
                for signature in edge_counts}
    edge_reference = {}
    for edge, signature, descriptor, _ in edge_records:
        if signature in edge_reference:
            continue
        try:
            point = _topology_point(edge.positionAt(edge.Length() / 2, mode="length"))
        except Exception:
            point = _topology_point(edge.Center())
        edge_reference[signature] = {
            "reference_id": edge_ids[signature], "fingerprint": edge_fingerprints[signature],
            "design_version": design_version, "kind": "edge",
            "geometry_type": descriptor["geometry_type"],
            "point_mm": point,
            "normal": None, "area_mm2": None, "length_mm": descriptor["length_mm"],
            "selectable": edge_counts[signature] == 1,
        }

    faces = shape.Faces()
    face_records = []
    for face in faces:
        signature, descriptor = _face_topology_signature(face)
        face_records.append((face, signature, descriptor))
    face_counts: dict[str, int] = {}
    for _, signature, _ in face_records:
        face_counts[signature] = face_counts.get(signature, 0) + 1
    face_fingerprints = {signature: sha256(signature.encode()).hexdigest() for signature in face_counts}
    face_ids = {signature: brep_reference_id(design_version, fid, "face", face_fingerprints[signature])
                for signature in face_counts}
    face_reference = {}
    for _, signature, descriptor in face_records:
        face_reference.setdefault(signature, {
            "reference_id": face_ids[signature], "fingerprint": face_fingerprints[signature],
            "design_version": design_version, "kind": "face",
            "geometry_type": descriptor["geometry_type"],
            "point_mm": descriptor["point_mm"], "normal": descriptor["normal"],
            "area_mm2": descriptor["area_mm2"], "length_mm": None,
            "selectable": face_counts[signature] == 1,
        })

    reference_keys = [("edge", signature) for signature in edge_counts]
    reference_keys.extend(("face", signature) for signature in face_counts)
    reference_keys.sort(key=lambda key: (edge_ids if key[0] == "edge" else face_ids)[key[1]])
    reference_indices = {key: index for index, key in enumerate(reference_keys)}
    references = [(edge_reference if kind == "edge" else face_reference)[signature]
                  for kind, signature in reference_keys]

    vertices: list[float] = []
    triangles: list[int] = []
    triangle_reference_indices: list[int] = []
    mesher = BRepMesh_IncrementalMesh(shape.wrapped, 0.15, False, 0.15, False)
    if not mesher.IsDone():
        raise GeometryFailure("tessellation_failure: OCCT meshing did not finish", fid)
    for face, signature, _ in face_records:
        face_vertices, face_triangles = face.tessellate(0.15, 0.15)
        if not face_vertices or not face_triangles:
            raise GeometryFailure("tessellation_failure: exact face produced no preview triangles", fid)
        offset = len(vertices) // 3
        vertices.extend(coordinate for vertex in face_vertices for coordinate in vertex.toTuple())
        triangles.extend(offset + index for triangle in face_triangles for index in triangle)
        triangle_reference_indices.extend([reference_indices[("face", signature)]] * len(face_triangles))

    edge_segments: list[float] = []
    edge_reference_indices: list[int] = []
    for _, signature, _, segments in edge_records:
        index = reference_indices[("edge", signature)]
        for start, end in segments:
            edge_segments.extend((*start, *end))
            edge_reference_indices.append(index)
    if not vertices or not triangles:
        raise GeometryFailure("tessellation_failure: exact shape produced no preview triangles", fid)
    return ({"vertices": vertices, "triangles": triangles,
             "triangle_reference_indices": triangle_reference_indices,
             "edge_segments": edge_segments, "edge_reference_indices": edge_reference_indices}, references)


def _part(shape: cq.Shape, fid: str, name: str, kind: str, feature_ids: list[str], design_version: int) -> dict:
    mesh, topology_refs = _topology_preview(shape, fid, design_version)
    center = shape.Center().toTuple()
    inertia = cq.Shape.matrixOfInertia(shape)
    if not shape.Volume() > EPS or any(not math.isfinite(value) for value in center + tuple(value for row in inertia for value in row)):
        raise GeometryFailure("mass_properties_failure: exact shape has invalid center or inertia", fid)
    return {
        "part_id": fid, "feature_ids": feature_ids, "name": name, "kind": kind,
        "bbox": _bbox(shape), "volume_mm3": shape.Volume(),
        "solid_count": len(shape.Solids()),
        "mass_properties": {"center_of_mass_mm": list(center), "inertia_tensor_mm5": inertia},
        "mesh": mesh, "topology_refs": topology_refs,
    }


def _instance_shape(shape: cq.Shape, instance: dict) -> cq.Shape:
    pose = instance.get("pose", {})
    translation = pose.get("translation_mm", [0, 0, 0])
    quaternion = pose.get("rotation_xyzw", [0, 0, 0, 1])
    if translation == [0, 0, 0] and quaternion == [0, 0, 0, 1]:
        return shape
    # shortcut: the authored source bounding-box minimum is the local origin; use explicit datums when freeform part origins are introduced.
    origin = _bbox(shape)["min"]
    local = shape.translate(cq.Vector(-origin[0], -origin[1], -origin[2]))
    transform = gp_Trsf()
    transform.SetRotation(gp_Quaternion(*quaternion))
    transform.SetTranslationPart(gp_Vec(*translation))
    placed = local.moved(cq.Location(transform))
    return placed.translate(cq.Vector(*origin))


def _pose_location(pose: dict) -> cq.Location:
    transform = gp_Trsf()
    transform.SetRotation(gp_Quaternion(*pose.get("rotation_xyzw", [0, 0, 0, 1])))
    transform.SetTranslationPart(gp_Vec(*pose.get("translation_mm", [0, 0, 0])))
    return cq.Location(transform)


def _read_step_assembly(path: str | Path, assumed_unit: str, source_name: str | None = None):
    from cadquery.occ_impl.importers import assembly as step_assembly_importer

    step_reader = STEPCAFControl_Reader()
    step_reader.SetColorMode(True)
    step_reader.SetNameMode(True)
    step_reader.SetLayerMode(True)
    step_reader.SetSHUOMode(True)
    Interface_Static.SetIVal_s("read.stepcaf.subshapes.name", 1)
    status = step_reader.ReadFile(str(path))
    if status != IFSelect_RetDone:
        raise GeometryFailure("step_read_failure: OCCT rejected the STEP file")

    length_units = TColStd_SequenceOfAsciiString()
    angle_units = TColStd_SequenceOfAsciiString()
    solid_angle_units = TColStd_SequenceOfAsciiString()
    step_reader.Reader().FileUnits(length_units, angle_units, solid_angle_units)
    source_units = list(dict.fromkeys(length_units.Value(index).ToCString()
                                      for index in range(1, length_units.Length() + 1)))
    if source_units:
        declared_units = {_STEP_UNIT_MAP.get(unit.strip().casefold()) for unit in source_units}
        if None in declared_units:
            raise GeometryFailure("step_unit_unsupported: STEP declares an unsupported length unit")
        if len(declared_units) != 1:
            # shortcut: mixed STEP length units are rejected; add per-component conversion if real files require it.
            raise GeometryFailure("step_mixed_units: STEP contains multiple length units")
        import_unit = declared_units.pop()
    else:
        import_unit = assumed_unit.upper()
    Interface_Static.SetCVal_s("xstep.cascade.unit", import_unit)
    document = TDocStd_Document(TCollection_ExtendedString("StructureDesignSTEP"))
    if not step_reader.Transfer(document):
        raise GeometryFailure("step_transfer_failure: OCCT could not transfer the STEP document")
    assembly_name = Path(source_name or path).stem[:100] or "导入装配"
    assembly = cq.Assembly(name=assembly_name)
    try:
        shape_tool = XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
        with _STEP_IMPORT_LOCK:
            original_get_name = step_assembly_importer._get_name

            def get_step_name(label):
                name = original_get_name(label)
                if name.isdecimal() and shape_tool.IsReference_s(label):
                    referred = TDF_Label()
                    if shape_tool.GetReferredShape_s(label, referred):
                        return original_get_name(referred) or name
                return name

            # Linux OCCT may leave occurrence labels numeric while the referred product has its name.
            step_assembly_importer._get_name = get_step_name
            try:
                step_assembly_importer._importDoc(document, assembly)
            finally:
                step_assembly_importer._get_name = original_get_name
    except ValueError as exc:
        if "does not contain an assembly" not in str(exc):
            raise
        shapes = cq.importers.importStep(str(path), unit=import_unit).objects
        solids = [item for item in shapes if isinstance(item, cq.Shape) and item.Solids()]
        if not solids:
            raise GeometryFailure("step_empty: the STEP file contains no solid geometry") from None
        assembly = cq.Assembly(name=assembly_name or "导入零件")
        assembly.add(cq.Compound.makeCompound(solids), name="导入实体")
    return assembly, source_units


def _step_name(value: str) -> str:
    # OCP 7.8's ExtendedString binding exposes UTF-8 bytes as Latin-1 for some STEP names.
    try:
        repaired = value.encode("latin-1").decode("utf-8")
    except UnicodeError:
        return value
    has_cjk = lambda text: any(0x3400 <= ord(char) <= 0x9FFF or 0x3040 <= ord(char) <= 0x30FF or 0xAC00 <= ord(char) <= 0xD7AF for char in text)
    if (any("\x80" <= char <= "\x9f" for char in value) or any(marker in value for marker in ("Ã", "Â", "â"))
            or has_cjk(repaired)):
        return repaired
    return value


def _step_nodes(assembly: cq.Assembly, import_id: str) -> tuple[list[dict], dict[str, cq.Shape]]:
    nodes, shapes = [], {}
    stack = [(assembly, None, 0)]
    face_count = 0
    while stack:
        node, parent_id, depth = stack.pop()
        if depth > _STEP_MAX_DEPTH:
            raise GeometryFailure("step_resource_limit: assembly nesting exceeds 32 levels")
        if len(nodes) + len(stack) + len(node.children) + 1 > 128:
            raise GeometryFailure("step_resource_limit: an imported assembly can contain at most 128 nodes")
        node_id = f"n{len(nodes) + 1:06d}"
        name = _step_name(node.name).strip() if isinstance(node.name, str) else ""
        name = name or f"零件 {len(nodes) + 1}"
        if len(name) > 100:
            raise GeometryFailure("step_name_limit: STEP item names cannot exceed 100 characters")
        shape = node.obj if isinstance(node.obj, cq.Shape) else None
        has_geometry = shape is not None
        if shape is not None:
            if not shape.isValid() or not shape.Solids() or any(solid.Volume() <= EPS for solid in shape.Solids()):
                raise GeometryFailure("step_invalid_solid: every imported physical item must contain valid solids", node_id)
            face_count += len(shape.Faces())
            if face_count > _STEP_MAX_FACES:
                raise GeometryFailure("step_resource_limit: STEP face count exceeds 100,000")
            shapes[node_id] = shape
        translation, quaternion = node.loc.toTuple()[0], node.loc.wrapped.Transformation().GetRotation()
        nodes.append({
            "import_id": import_id, "source_node_id": node_id, "parent_source_node_id": parent_id,
            "name": name, "kind": "purchased" if has_geometry else "reference",
            "source_has_geometry": has_geometry,
            "pose": {"translation_mm": list(translation),
                     "rotation_xyzw": [quaternion.X(), quaternion.Y(), quaternion.Z(), quaternion.W()]},
        })
        for child in reversed(node.children):
            stack.append((child, node_id, depth + 1))
    if not shapes:
        raise GeometryFailure("step_empty: the STEP file contains no physical solid geometry")
    return nodes, shapes


def inspect_step(path: str | Path, import_id: str, assumed_unit: str = "MM") -> dict:
    """Read a bounded STEP assembly tree and return names, local poses, and source units."""
    try:
        assembly, source_units = _read_step_assembly(path, assumed_unit)
        nodes, _ = _step_nodes(assembly, import_id)
        return {"import_id": import_id, "source_units": source_units,
                "unit_assumed": not bool(source_units), "nodes": nodes}
    except GeometryFailure:
        raise
    except Exception as exc:
        raise GeometryFailure(f"step_read_failure: {type(exc).__name__}: {exc}") from exc


def _project_step_sources(project: dict, output_dir: str | Path) -> dict:
    imports = project.get("step_imports", [])
    definitions = {item["definition_id"]: item for item in project.get("part_definitions", [])}
    imported_definitions = {(item["import_id"], item["source_node_id"]): item
                            for item in definitions.values() if item.get("import_id")}
    instances = list(project.get("instances", []))
    instances_by_definition = {}
    for instance in instances:
        instances_by_definition.setdefault(instance["definition_id"], []).append(instance)

    nodes_result, files_result, source_shapes = [], [], {}
    for imported_file in imports:
        path = Path(output_dir) / imported_file["file_name"]
        if path.is_symlink() or not path.is_file() or path.stat().st_size != imported_file["size"]:
            raise GeometryFailure("step_artifact_missing: imported source file is missing or has changed")
        digest = sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != imported_file["sha256"]:
            raise GeometryFailure("step_artifact_hash: imported source file checksum does not match the project")
        assembly, source_units = _read_step_assembly(path, imported_file.get("assumed_unit", "MM"), imported_file.get("original_name"))
        if imported_file.get("source_units") and imported_file["source_units"] != source_units:
            raise GeometryFailure("step_unit_mismatch: source unit metadata changed")
        raw_nodes, node_shapes = _step_nodes(assembly, imported_file["import_id"])
        files_result.append({"import_id": imported_file["import_id"],
                             "source_units": source_units,
                             "unit_assumed": not bool(source_units)})

        node_to_definition, node_to_instance = {}, {}
        for node in raw_nodes:
            key = (node["import_id"], node["source_node_id"])
            definition = imported_definitions.get(key)
            definition_id = definition["definition_id"] if definition else f"d-{key[0]}-{key[1]}"
            instance_id = next((item["instance_id"] for item in instances_by_definition.get(definition_id, [])),
                               f"i-{key[0]}-{key[1]}")
            parent_id = node_to_instance.get(node["parent_source_node_id"])
            if definition is None:
                definition = {"definition_id": definition_id, "name": node["name"], "kind": node["kind"],
                              "import_id": key[0], "source_node_id": key[1],
                              "source_has_geometry": node["source_has_geometry"]}
                definitions[definition_id] = definition
                imported_definitions[key] = definition
                default_instance = {"instance_id": instance_id, "definition_id": definition_id,
                                    "name": node["name"], "pose": node["pose"],
                                    "parent_instance_id": parent_id}
                instances.append(default_instance)
                instances_by_definition.setdefault(definition_id, []).append(default_instance)
            elif ((definition.get("kind") != node["kind"]
                   and not (node["kind"] == "purchased" and definition.get("kind") == "manufactured"
                            and definition.get("manufacturing") is not None))
                  or definition.get("source_has_geometry") != node["source_has_geometry"]):
                raise GeometryFailure("step_source_mismatch: imported part hierarchy differs from the saved source")
            node_to_definition[node["source_node_id"]] = definition_id
            node_to_instance[node["source_node_id"]] = instance_id
            nodes_result.append({**node, "definition_id": definition_id, "instance_id": instance_id,
                                 "parent_instance_id": parent_id})
            if node["source_has_geometry"]:
                source_shapes[definition_id] = node_shapes[node["source_node_id"]]

    if len(instances) > 128:
        raise GeometryFailure("assembly_resource_limit: an assembly can contain at most 128 nodes and instances")
    locations = {}
    pending = {instance["instance_id"]: instance for instance in instances}
    while pending:
        progressed = False
        for instance_id, instance in list(pending.items()):
            parent_id = instance.get("parent_instance_id")
            if parent_id is not None and parent_id not in locations:
                continue
            local = _pose_location(instance.get("pose", {}))
            locations[instance_id] = locations[parent_id] * local if parent_id else local
            del pending[instance_id]
            progressed = True
        if not progressed:
            raise GeometryFailure("invalid_assembly_hierarchy: parent reference is missing or cyclic")
    return {"nodes": nodes_result, "files": files_result, "source_shapes": source_shapes,
            "definitions": definitions, "instances": instances, "locations": locations}


def _cache_put(key: str, shape: cq.Shape) -> None:
    _SHAPES[key] = shape
    _SHAPES.move_to_end(key)
    while len(_SHAPES) > _CACHE_LIMIT:
        _SHAPES.popitem(last=False)


def _measure_pairs(parts: list[dict], shapes: list[cq.Shape]) -> tuple[list[dict], list[dict]]:
    interferences, clearances = [], []
    for (left, a), (right, b) in combinations(zip(parts, shapes), 2):
        pair = {
            "part_ids": [left["part_id"], right["part_id"]],
            "feature_ids": list(dict.fromkeys(left["feature_ids"] + right["feature_ids"])),
        }
        if left["kind"] in ("manufactured", "purchased") and right["kind"] in ("manufactured", "purchased"):
            if any(left["bbox"]["max"][axis] <= right["bbox"]["min"][axis]
                   or right["bbox"]["max"][axis] <= left["bbox"]["min"][axis] for axis in range(3)):
                continue
            common = a.intersect(b)
            overlap = 0 if common.isNull() else common.Volume()
            if overlap > EPS:
                interferences.append({**pair, "volume_mm3": overlap})
            continue
        distance = a.distance(b)
        if not math.isfinite(distance) or distance < 0:
            raise GeometryFailure("distance_failure: OCCT did not return a finite nonnegative distance")
        clearances.append({**pair, "distance_mm": distance})
        if distance <= EPS:
            common = a.intersect(b)
            overlap = 0 if common.isNull() else common.Volume()
            if overlap > EPS:
                interferences.append({**pair, "volume_mm3": overlap})
    return interferences, clearances


def _rotate_point(rotation: list[float], point: list[float]) -> list[float]:
    x, y, z, w = rotation
    q = [x, y, z]
    cross = [q[1] * point[2] - q[2] * point[1],
             q[2] * point[0] - q[0] * point[2],
             q[0] * point[1] - q[1] * point[0]]
    double_cross = [q[1] * cross[2] - q[2] * cross[1],
                    q[2] * cross[0] - q[0] * cross[2],
                    q[0] * cross[1] - q[1] * cross[0]]
    return [point[i] + 2 * (w * cross[i] + double_cross[i]) for i in range(3)]


def _slerp(left: list[float], right: list[float], amount: float) -> list[float]:
    dot = sum(a * b for a, b in zip(left, right))
    if dot < 0:
        right, dot = [-value for value in right], -dot
    dot = max(-1.0, min(1.0, dot))
    if dot > 0.9995:
        values = [left[i] + amount * (right[i] - left[i]) for i in range(4)]
        length = math.hypot(*values)
        return [value / length for value in values]
    angle = math.acos(dot)
    scale = math.sin(angle)
    a, b = math.sin((1 - amount) * angle) / scale, math.sin(amount * angle) / scale
    return [a * left[i] + b * right[i] for i in range(4)]


def _interpolate_states(left: dict, right: dict, amount: float) -> dict:
    return {"instance_id": left["instance_id"],
            "position_m": [left["position_m"][i] + amount * (right["position_m"][i] - left["position_m"][i]) for i in range(3)],
            "rotation_xyzw": _slerp(left["rotation_xyzw"], right["rotation_xyzw"], amount)}


def _surface_motion_bound(left: dict, right: dict, radius_mm: float) -> float:
    translation = 1000 * math.dist(left["position_m"], right["position_m"])
    dot = abs(sum(a * b for a, b in zip(left["rotation_xyzw"], right["rotation_xyzw"])))
    angle = 2 * math.acos(max(-1.0, min(1.0, dot)))
    return translation + radius_mm * angle


def _multiply_quaternions(left: list[float], right: list[float]) -> list[float]:
    x1, y1, z1, w1 = left
    x2, y2, z2, w2 = right
    return [w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2]


def _moved_by_state(shape: cq.Shape, center_mm: list[float], state: dict,
                    initial_rotation: list[float]) -> cq.Shape:
    inverse_initial = [-initial_rotation[0], -initial_rotation[1], -initial_rotation[2], initial_rotation[3]]
    rotation = _multiply_quaternions(state["rotation_xyzw"], inverse_initial)
    rotated_center = _rotate_point(rotation, center_mm)
    position_mm = [value * 1000 for value in state["position_m"]]
    transform = gp_Trsf()
    transform.SetRotation(gp_Quaternion(*rotation))
    transform.SetTranslationPart(gp_Vec(*(position_mm[i] - rotated_center[i] for i in range(3))))
    return shape.moved(cq.Location(transform))


def _box_distance(left: dict, right: dict) -> float:
    gaps = [max(left["min"][i] - right["max"][i], right["min"][i] - left["max"][i], 0) for i in range(3)]
    return math.hypot(*gaps)


def _check_trajectory(parts: list[dict], shapes: list[cq.Shape], samples: list[dict],
                      design_version: int, clearance_threshold_mm: float,
                      max_surface_motion_mm: float) -> dict:
    by_part = {part["part_id"]: (part, shape) for part, shape in zip(parts, shapes)
               if part["kind"] == "manufactured"}
    states = [{item["instance_id"]: item for item in sample["bodies"]} for sample in samples]
    body_ids = set(by_part)
    if not body_ids or any(set(sample) != body_ids for sample in states):
        raise GeometryFailure("trajectory_geometry_mismatch: trajectory bodies do not match current manufactured B-reps")
    centers, radii = {}, {}
    for instance_id, (part, shape) in by_part.items():
        properties = part.get("mass_properties")
        if not properties:
            raise GeometryFailure("trajectory_mass_properties_missing: current B-rep has no center of mass", instance_id)
        center = properties["center_of_mass_mm"]
        box = part["bbox"]
        radii[instance_id] = max(math.dist(center, corner) for corner in product(*[
            (box["min"][axis], box["max"][axis]) for axis in range(3)
        ]))
        centers[instance_id] = center
        initial = states[0][instance_id]
        initial_center_m = [value / 1000 for value in center]
        if math.dist(initial["position_m"], initial_center_m) > 1e-6:
            raise GeometryFailure("trajectory_start_mismatch: Chrono initial position does not match current CAD center of mass", instance_id)

    pair_ids = list(combinations(sorted(body_ids), 2))
    metrics = {}
    initial_time = samples[0]["time_s"]
    last_checked_time = initial_time
    checked_count = 0
    interpolated_count = 0
    pair_check_count = 0
    maximum_surface_step = 0.0
    coverage_complete = True
    pair_budget_exhausted = False

    def check_state(sample_index: int, sample_time: float, state_map: dict):
        nonlocal checked_count, last_checked_time, pair_check_count, coverage_complete, pair_budget_exhausted
        moved = {instance_id: _moved_by_state(by_part[instance_id][1], centers[instance_id], state_map[instance_id],
                                               states[0][instance_id]["rotation_xyzw"])
                 for instance_id in body_ids}
        boxes = {instance_id: _bbox(shape) for instance_id, shape in moved.items()}
        if pair_check_count + len(pair_ids) > _TRAJECTORY_MAX_PAIR_CHECKS:
            coverage_complete = False
            pair_budget_exhausted = True
            return False
        pair_check_count += len(pair_ids)
        checked_count += 1
        last_checked_time = sample_time
        for pair in pair_ids:
            lower_bound = _box_distance(boxes[pair[0]], boxes[pair[1]])
            if lower_bound > clearance_threshold_mm:
                continue
            left, right = moved[pair[0]], moved[pair[1]]
            distance = left.distance(right)
            if not math.isfinite(distance) or distance < 0:
                raise GeometryFailure("trajectory_distance_failure: OCCT returned an invalid B-rep distance")
            volume = 0.0
            if distance <= EPS:
                common = left.intersect(right)
                volume = 0.0 if common.isNull() else common.Volume()
            if distance > clearance_threshold_mm and volume <= EPS:
                continue
            record = metrics.setdefault(pair, {"part_ids": list(pair), "first_sampled_collision_time_s": None,
                "initial_interference_volume_mm3": 0.0, "maximum_interference_volume_mm3": 0.0,
                "minimum_distance_mm": None, "closest_time_s": None})
            if distance <= EPS and volume > EPS:
                if record["first_sampled_collision_time_s"] is None:
                    record["first_sampled_collision_time_s"] = sample_time
                record["maximum_interference_volume_mm3"] = max(record["maximum_interference_volume_mm3"], volume)
                if sample_index == 0:
                    record["initial_interference_volume_mm3"] = volume
            if distance <= clearance_threshold_mm and (record["minimum_distance_mm"] is None
                                                        or distance < record["minimum_distance_mm"]):
                record["minimum_distance_mm"] = distance
                record["closest_time_s"] = sample_time
        return True

    budget_exhausted = not check_state(0, initial_time, states[0])
    for index, (left_sample, right_sample) in enumerate(zip(samples, samples[1:])):
        if budget_exhausted:
            break
        interval_motion = max(_surface_motion_bound(states[index][instance_id], states[index + 1][instance_id], radii[instance_id])
                              for instance_id in body_ids)
        required = max(1, math.ceil(interval_motion / max_surface_motion_mm))
        subdivisions = min(required, _TRAJECTORY_MAX_SUBDIVISIONS)
        if required > subdivisions:
            coverage_complete = False
        remaining = _TRAJECTORY_MAX_CHECKED_SAMPLES - checked_count
        if subdivisions > remaining:
            subdivisions = max(0, remaining)
            coverage_complete = False
        if subdivisions == 0:
            break
        start_states, end_states = states[index], states[index + 1]
        for part_step in range(1, subdivisions + 1):
            amount = part_step / subdivisions
            point_states = {instance_id: _interpolate_states(start_states[instance_id], end_states[instance_id], amount)
                            for instance_id in body_ids}
            time_s = left_sample["time_s"] + amount * (right_sample["time_s"] - left_sample["time_s"])
            if not check_state(index + 1 if part_step == subdivisions else -1, time_s, point_states):
                budget_exhausted = True
                break
            maximum_surface_step = max(maximum_surface_step, interval_motion / subdivisions)
            if part_step < subdivisions:
                interpolated_count += 1
        if budget_exhausted or (checked_count >= _TRAJECTORY_MAX_CHECKED_SAMPLES and index < len(samples) - 2):
            coverage_complete = False
            break

    pair_results = [value for _, value in sorted(metrics.items())]
    collisions = [item for item in pair_results if item["maximum_interference_volume_mm3"] > EPS]
    near_pairs = [item for item in pair_results if item["maximum_interference_volume_mm3"] <= EPS]
    initial = [item for item in collisions if item["initial_interference_volume_mm3"] > EPS]
    diagnostics = []
    if not coverage_complete:
        diagnostics.append(f"轨迹覆盖不完整；最大采样表面运动上界 {maximum_surface_step:.6g} mm")
    if pair_budget_exhausted:
        diagnostics.append(f"轨迹检查达到 {_TRAJECTORY_MAX_PAIR_CHECKS} 对采样上限")
    status = "collision" if collisions else "inconclusive" if not coverage_complete else "near" if near_pairs else "clear"
    return {"status": status, "design_version": design_version,
            "initial_time_s": initial_time, "final_time_s": samples[-1]["time_s"],
            "last_checked_time_s": last_checked_time, "solver_sample_count": len(samples),
            "checked_sample_count": checked_count, "interpolated_sample_count": interpolated_count,
            "pair_count": len(pair_ids), "pair_check_count": pair_check_count,
            "clearance_threshold_mm": clearance_threshold_mm,
            "requested_surface_motion_mm": max_surface_motion_mm,
            "maximum_surface_motion_mm": maximum_surface_step,
            "coverage_complete": coverage_complete, "initial_penetrations": initial,
            "collisions": collisions, "near_pairs": near_pairs, "diagnostics": diagnostics}


def _fdm_print_shape(shape: cq.Shape, orientation: str) -> cq.Shape:
    if orientation == "x_up":
        shape = shape.rotate((0, 0, 0), (0, 1, 0), -90)
    elif orientation == "y_up":
        shape = shape.rotate((0, 0, 0), (1, 0, 0), 90)
    minimum = _bbox(shape)["min"]
    return shape.translate(cq.Vector(-minimum[0], -minimum[1], -minimum[2]))


def _fdm_unsupported_triangles(shape: cq.Shape, max_overhang_degrees: float | None) -> int | None:
    if max_overhang_degrees is None:
        return None
    vertices, triangles = shape.tessellate(0.15, 0.15)
    points = [vertex.toTuple() for vertex in vertices]
    unsupported = 0
    for i, j, k in triangles:
        a, b, c = points[i], points[j], points[k]
        if (a[2] + b[2] + c[2]) / 3 <= EPS:
            continue
        ab, ac = tuple(b[n] - a[n] for n in range(3)), tuple(c[n] - a[n] for n in range(3))
        normal = (ab[1] * ac[2] - ab[2] * ac[1], ab[2] * ac[0] - ab[0] * ac[2],
                  ab[0] * ac[1] - ab[1] * ac[0])
        magnitude = math.sqrt(sum(value * value for value in normal))
        if magnitude <= EPS or normal[2] >= 0:
            continue
        angle = math.degrees(math.asin(min(1.0, -normal[2] / magnitude)))
        if angle > max_overhang_degrees + 1e-7:
            unsupported += 1
    return unsupported


def _export(shape: cq.Shape, output_dir: Path, stl_shape: cq.Shape | None = None) -> None:
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cad-export-", dir=output_dir.parent) as temporary:
        folder = Path(temporary)
        cq.exporters.export(shape, str(folder / "model.step"))
        mesh_shape = stl_shape if stl_shape is not None else shape
        if not mesh_shape.exportStl(str(folder / "model.stl"), tolerance=0.15, angularTolerance=0.15, relative=False):
            raise GeometryFailure("stl_export: OCCT writer failed")
        imported = cq.importers.importStep(str(folder / "model.step")).val()
        _valid(imported, "step_roundtrip", len(shape.Solids()))
        if not math.isclose(imported.Volume(), shape.Volume(), rel_tol=1e-7, abs_tol=1e-4):
            raise GeometryFailure("step_roundtrip: imported volume differs from source")
        for side in ("min", "max"):
            if any(abs(a - b) > 1e-4 for a, b in zip(_bbox(imported)[side], _bbox(shape)[side])):
                raise GeometryFailure("step_roundtrip: imported dimensions differ from source")
        if (folder / "model.stl").stat().st_size < 84:
            raise GeometryFailure("stl_export: empty triangulation")
        output_dir.mkdir(parents=True, exist_ok=True)
        for filename in ("model.step", "model.stl"):
            (folder / filename).replace(output_dir / filename)


def _export_cnc_part(shape: cq.Shape, output_dir: Path, design_version: int,
                     definition_id: str, instance_id: str) -> dict:
    file_name = f"part-cnc-{instance_id}.step"
    with tempfile.TemporaryDirectory(prefix="cad-cnc-part-", dir=output_dir.parent) as temporary:
        path = Path(temporary) / file_name
        cq.exporters.export(shape, str(path))
        content = path.read_bytes()
        if not content or len(content) > 50 * 1024 * 1024:
            raise GeometryFailure("cnc_part_export_limit: STEP is empty or exceeds 50 MiB", instance_id)
        imported = cq.importers.importStep(str(path)).val()
        _valid(imported, "cnc_part_step_roundtrip", len(shape.Solids()))
        if not math.isclose(imported.Volume(), shape.Volume(), rel_tol=1e-7, abs_tol=1e-4):
            raise GeometryFailure("cnc_part_step_roundtrip: imported volume differs from source", instance_id)
        if any(abs(a - b) > 1e-4 for side in ("min", "max")
               for a, b in zip(_bbox(imported)[side], _bbox(shape)[side])):
            raise GeometryFailure("cnc_part_step_roundtrip: imported dimensions differ from source", instance_id)
        (output_dir / file_name).write_bytes(content)
    return {
        "design_version": design_version, "definition_id": definition_id,
        "instance_id": instance_id, "file_name": file_name, "size": len(content),
        "sha256": sha256(content).hexdigest(),
    }


def _export_fdm_part(shape: cq.Shape, output_dir: Path, design_version: int, definition_id: str,
                     instance_id: str, orientation: str, max_overhang_degrees: float | None) -> dict:
    printed = _fdm_print_shape(shape, orientation)
    file_name = f"part-fdm-{instance_id}.stl"
    with tempfile.TemporaryDirectory(prefix="cad-fdm-part-", dir=output_dir.parent) as temporary:
        path = Path(temporary) / file_name
        if not printed.exportStl(str(path), tolerance=0.15, angularTolerance=0.15, relative=False):
            raise GeometryFailure("fdm_part_export: OCCT writer failed", instance_id)
        content = path.read_bytes()
        if len(content) < 84:
            raise GeometryFailure("fdm_part_export: empty triangulation", instance_id)
        if len(content) > 50 * 1024 * 1024:
            raise GeometryFailure("fdm_part_export_limit: STL exceeds 50 MiB", instance_id)
        (output_dir / file_name).write_bytes(content)
    unsupported = _fdm_unsupported_triangles(printed, max_overhang_degrees)
    return {
        "design_version": design_version, "definition_id": definition_id, "instance_id": instance_id,
        "file_name": file_name, "size": len(content), "sha256": sha256(content).hexdigest(),
        "orientation": orientation, "build_bbox": _bbox(printed),
        "support_required": None if unsupported is None else unsupported > 0,
        "unsupported_triangle_count": unsupported,
    }


def build_geometry(project: dict, output_dir: str | Path, *, motion_samples: list[dict] | None = None,
                   clearance_threshold_mm: float = 1.0, max_surface_motion_mm: float = 1.0,
                   mesh_instance_id: str | None = None) -> dict:
    """Build one enclosure; failures return diagnostics and never a fabricated mesh."""
    result = {
        "protocol_version": PROTOCOL_VERSION, "design_version": project.get("current_version"),
        "status": "geometry_failure",
        "kernel": {"name": "OCCT", "version": ".".join(OCP.__version__.split(".")[:3]), "binding": "OCP", "binding_version": version("cadquery-ocp"), "cadquery_version": cq.__version__, "python_version": platform.python_version()},
        "exact": {"format": "B-rep", "valid": False, "solid_count": 0, "volume_mm3": 0},
        "parts": [], "bounding_box": None, "diagnostics": [], "recomputed_feature_ids": [], "sketch_reports": [],
        "imported_nodes": [], "imported_files": [], "part_fdm_exports": [], "part_cnc_exports": [],
        "part_sheet_exports": [],
    }
    active_id = None
    try:
        if project.get("schema_version") != "1.0" or project.get("units") != "mm":
            raise GeometryFailure("protocol_mismatch: expected schema_version 1.0 and units mm")
        if type(project.get("current_version")) is not int or project["current_version"] < 1:
            raise GeometryFailure("protocol_mismatch: current_version must be a positive integer")
        if motion_samples is not None and mesh_instance_id is not None:
            raise GeometryFailure("invalid_analysis_mode: trajectory checks and static mesh export are separate CAD tasks")
        if motion_samples is not None and (not math.isfinite(clearance_threshold_mm) or not 0 <= clearance_threshold_mm <= 50
                                           or not math.isfinite(max_surface_motion_mm) or not 0 < max_surface_motion_mm <= 50):
            raise GeometryFailure("invalid_trajectory_settings: clearance and surface-motion thresholds are outside their limits")
        process = project.get("spec", {}).get("process", "injection_molding")
        step_sources = _project_step_sources(project, output_dir)
        sketches = {}
        for sketch in project.get("sketches", []):
            report, wires = solve_sketch(sketch, return_wires=True)
            result["sketch_reports"].append(report)
            sketches[sketch["sketch_id"]] = (report, wires, report["origin"], sketch)
            if report["status"] in ("contradictory", "invalid_geometry"):
                raise GeometryFailure("sketch constraints could not be solved", f"sketch:{report['sketch_id']}")
        features = _ordered_features(project)
        parameters = {f["feature_id"]: _parameters(f) for f in features}
        shell_feature = next((f for f in features if f["type"] == "shell"), None)
        shell_id = shell_feature["feature_id"] if shell_feature else None
        stock_feature = next((f for f in features if f["type"] == "stock"), None)
        stock_id = stock_feature["feature_id"] if stock_feature else None
        sheet_feature = next((f for f in features if f["type"] == "sheet_blank"
                              and f.get("target_definition_id") is None), None)
        sheet_id = sheet_feature["feature_id"] if sheet_feature else None
        base_id = shell_id or stock_id or sheet_id
        shell = parameters[shell_id] if shell_id else (parameters[stock_id] if stock_id else ({
            "length": parameters[sheet_id]["length"], "width": parameters[sheet_id]["width"],
            "height": parameters[sheet_id]["thickness"], "thickness": parameters[sheet_id]["thickness"],
        } if sheet_id else {
            "length": 1, "width": 1, "height": 1, "wall_thickness": 1,
            "floor_thickness": 1, "corner_radius": 0, "draft_angle": 0,
        }))
        bosses = [parameters[f["feature_id"]] for f in features if f["type"] == "boss"]
        locator_features = [f for f in features if f["type"] == "locator"]
        locators = [{"feature_id": f["feature_id"], "parameters": parameters[f["feature_id"]]} for f in locator_features]
        snap_features = [f for f in features if f["type"] == "snap_fit"]
        snaps = []
        if snap_features:
            lid_parameters = parameters[next(f["feature_id"] for f in features if f["type"] == "lid")]
            for snap in snap_features:
                snap_id = snap["feature_id"]
                clip, window = _snap_fit_geometry(parameters[snap_id], shell, lid_parameters, snap_id)
                snaps.append({"feature_id": snap_id, "parameters": parameters[snap_id], "clip": clip, "window": window})
        connection_data = {
            "locators": locators,
            "snap_fits": [{"feature_id": snap["feature_id"], "parameters": snap["parameters"]} for snap in snaps],
        }
        target_sheet_blanks = {feature["target_definition_id"]: feature for feature in features
                               if feature["type"] == "sheet_blank" and feature.get("target_definition_id")}
        keys, shapes = {}, {}
        invalidated = set(project.get("invalidated_feature_ids", []))
        for feature in features:
            active_id = feature["feature_id"]
            sketch_ids = []
            if feature["type"] in ("extrude", "cut", "hole", "revolve"):
                sketch_ids = [parameters[active_id]["sketch_id"]]
            elif feature["type"] == "sweep":
                sketch_ids = [parameters[active_id]["profile_sketch_id"], parameters[active_id]["path_sketch_id"]]
            elif feature["type"] == "loft":
                sketch_ids = parameters[active_id]["section_sketch_ids"]
            sketch_data = [sketches[sketch_id][3] for sketch_id in sketch_ids if sketch_id in sketches]
            data = [active_id, feature["type"], parameters[active_id], sketch_data,
                    [keys[d] for d in feature.get("depends_on", [])]]
            target_definition_id = feature.get("target_definition_id")
            if target_definition_id:
                data.append(target_definition_id)
                target_shape = step_sources["source_shapes"].get(target_definition_id)
                if target_shape is not None and feature["type"] in ("pocket", "counterbore"):
                    data.append(_bbox(target_shape))
            if feature["type"] == "lid":
                data.append(connection_data)
            key = sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()
            keys[active_id] = key
            if feature["type"] in ("fillet", "chamfer", "hollow", "pattern", "mirror", "locator", "snap_fit"):
                shapes[active_id] = None
                continue
            if key not in _SHAPES or active_id in invalidated:
                target_shape = step_sources["source_shapes"].get(feature.get("target_definition_id"))
                feature_shell = shell
                target_definition_id = feature.get("target_definition_id")
                if target_definition_id and feature["type"] in ("flange", "sheet_cutout"):
                    blank_parameters = parameters[target_sheet_blanks[target_definition_id]["feature_id"]]
                    feature_shell = {"length": blank_parameters["length"], "width": blank_parameters["width"],
                                     "height": blank_parameters["thickness"], "thickness": blank_parameters["thickness"]}
                shape = _make_feature(feature, parameters[active_id], feature_shell, sketches, bosses, locators, snaps,
                                      target_shape=target_shape)
                _cache_put(key, shape)
                result["recomputed_feature_ids"].append(active_id)
            else:
                _SHAPES.move_to_end(key)
            shapes[active_id] = _SHAPES[key]

        body = shapes[base_id] if base_id else None
        modifiers = [f for f in features if f.get("target_definition_id") is None and f["type"] in ("fillet", "chamfer")]
        modifiers.extend(f for f in features if f.get("target_definition_id") is None and f["type"] in (
            "boss", "rib", "opening", "extrude", "cut", "hole", "revolve", "sweep", "loft", "hollow",
            "pattern", "mirror", "pocket", "counterbore", "flange", "sheet_cutout"))
        aggregate_key = "body:" + keys[base_id] if base_id else None
        for feature in modifiers:
            active_id = feature["feature_id"]
            aggregate_key = sha256((aggregate_key + keys[active_id]).encode()).hexdigest()
            if aggregate_key in _SHAPES and active_id not in invalidated:
                body = _SHAPES[aggregate_key]
                _SHAPES.move_to_end(aggregate_key)
                continue
            if feature["type"] in ("fillet", "chamfer"):
                p = parameters[active_id]
                if p["target_feature_id"] != shell_id:
                    raise GeometryFailure("unsupported_edge_target: edge treatments currently target the shell body", active_id)
                edges = body.Edges()
                if not edges:
                    raise GeometryFailure("empty_edge_selection: no edges match the semantic selector", active_id)
                body = body.fillet(p["size"], edges) if feature["type"] == "fillet" else body.chamfer(p["size"], None, edges)
                body = body.clean()
            elif feature["type"] == "hollow":
                p = parameters[active_id]
                source = shapes.get(p["target_feature_id"])
                source_feature = next((item for item in features if item["feature_id"] == p["target_feature_id"]), None)
                if source is None or source_feature is None or source_feature["type"] != "extrude":
                    raise GeometryFailure("unsupported_hollow_target: hollow currently requires an extruded solid", active_id)
                sketch = sketches[parameters[p["target_feature_id"]]["sketch_id"]]
                if sketch[0]["plane"] != "XY" or parameters[p["target_feature_id"]]["reverse"]:
                    raise GeometryFailure("unsupported_hollow_orientation: hollow requires a positive Z extrusion", active_id)
                try:
                    hollowed = cq.Workplane("XY").newObject([source]).faces(">Z").shell(-p["thickness"]).val()
                    _valid(hollowed, active_id)
                    if hollowed.Volume() >= source.Volume() - EPS:
                        raise GeometryFailure("hollow_failure: thickness did not remove interior material", active_id)
                    body = body.cut(source).fuse(hollowed).clean()
                except Exception as exc:
                    if isinstance(exc, GeometryFailure):
                        raise
                    raise GeometryFailure(f"hollow_failure: {type(exc).__name__}: {exc}", active_id) from exc
                if body.Volume() <= 0:
                    raise GeometryFailure("hollow_failure: operation removed all material", active_id)
            elif feature["type"] in ("pattern", "mirror"):
                p = parameters[active_id]
                source = shapes.get(p["target_feature_id"])
                if source is None:
                    raise GeometryFailure("invalid_pattern_source: target must produce a solid feature", active_id)
                before = body.Volume()
                if feature["type"] == "pattern":
                    delta = {"x": cq.Vector(p["spacing"], 0, 0), "y": cq.Vector(0, p["spacing"], 0),
                             "z": cq.Vector(0, 0, p["spacing"])}[p["axis"]]
                    for index in range(1, p["count"]):
                        body = body.fuse(source.translate(delta.multiply(index))).clean()
                else:
                    axis = {"XY": (0, 0, p["offset"]), "XZ": (0, p["offset"], 0),
                            "YZ": (p["offset"], 0, 0)}[p["plane"]]
                    body = body.fuse(source.mirror(p["plane"], axis)).clean()
                if body.Volume() <= before + EPS:
                    raise GeometryFailure("empty_pattern: operation did not add material", active_id)
            elif feature["type"] in ("opening", "cut", "hole", "pocket", "counterbore", "sheet_cutout"):
                before = body.Volume()
                cutter = shapes[active_id]
                if feature["type"] == "cut" and isinstance(cutter, cq.Compound):
                    _require_each_cut_profile_intersects(body, cutter, active_id)
                body = body.cut(cutter).clean()
                if before - body.Volume() <= EPS:
                    raise GeometryFailure("invalid_cut: profile does not remove material", active_id)
            else:
                body = body.fuse(shapes[active_id]).clean()
            _valid(body, active_id)
            _cache_put(aggregate_key, body)
            if active_id not in result["recomputed_feature_ids"]:
                result["recomputed_feature_ids"].append(active_id)

        for feature in modifiers:
            if feature["type"] != "boss":
                continue
            active_id = feature["feature_id"]
            p = parameters[active_id]
            bore = cq.Solid.makeCylinder(p["hole_diameter"] / 2, p["height"], cq.Vector(p["x"], p["y"], shell["floor_thickness"]))
            tolerance = max(EPS, bore.Volume() * 1e-9)
            obstruction = body.intersect(bore).Volume()
            if not math.isfinite(obstruction):
                raise GeometryFailure("boss_hole_check_failed: non-finite material volume inside declared bore", active_id)
            if obstruction > tolerance:
                related = [
                    f["feature_id"] for f in modifiers
                    if f["type"] in ("boss", "rib") and f["feature_id"] != active_id
                    and shapes[f["feature_id"]].intersect(bore).Volume() > tolerance
                ]
                raise GeometryFailure(
                    f"blocked_boss_hole: declared blind bore contains {obstruction:.8g} mm³ of material; "
                    f"related features: {', '.join(related or [shell_id])}; move or resize the conflicting structure",
                    active_id,
                )

        connection_features = [f for f in features if f["type"] in ("locator", "snap_fit")]
        connection_key = aggregate_key
        for feature in connection_features:
            connection_key = sha256((connection_key + keys[feature["feature_id"]]).encode()).hexdigest()
        if connection_features and (connection_key not in _SHAPES
                                    or any(feature["feature_id"] in invalidated for feature in connection_features)):
            cut_features = []
            lid_parameters = parameters[next(f["feature_id"] for f in features if f["type"] == "lid")]
            for locator in locator_features:
                locator_id, p = locator["feature_id"], parameters[locator["feature_id"]]
                x, y = _locator_center(p, shell, locator_id)
                embed = p["pin_length"] - lid_parameters["gap"]
                radius = (p["pin_diameter"] + p["clearance"]) / 2
                cutter = cq.Solid.makeCylinder(radius, embed + EPS, cq.Vector(x, y, shell["height"] - embed))
                if any(cutter.intersect(previous).Volume() > EPS for previous in cut_features):
                    raise GeometryFailure("locator_holes_overlap: locating clearance holes must remain separate", locator_id)
                expected = math.pi * radius * radius * embed
                actual = body.intersect(cutter).Volume()
                if abs(actual - expected) > max(1e-5, expected * 1e-4):
                    raise GeometryFailure("locator_hole_wall: locating hole must pass only through a supported top-wall section", locator_id)
                for feature in modifiers:
                    if feature["type"] in ("boss", "rib") and shapes[feature["feature_id"]].intersect(cutter).Volume() > EPS:
                        raise GeometryFailure("locator_hole_obstructed: locating hole crosses a boss or rib", locator_id)
                body = body.cut(cutter).clean()
                _valid(body, locator_id)
                cut_features.append(cutter)
                if locator_id not in result["recomputed_feature_ids"]:
                    result["recomputed_feature_ids"].append(locator_id)
            for snap in snaps:
                snap_id, window = snap["feature_id"], snap["window"]
                if any(window.intersect(previous).Volume() > EPS for previous in cut_features):
                    raise GeometryFailure("snap_fit_overlap: shell window overlaps another connection cut", snap_id)
                if any(window.intersect(shapes[f["feature_id"]]).Volume() > EPS
                       for f in features if f["type"] == "opening"):
                    raise GeometryFailure("snap_fit_overlaps_opening: clip window conflicts with a side opening", snap_id)
                if body.intersect(window).Volume() <= EPS:
                    raise GeometryFailure("snap_fit_window: shell window does not remove wall material", snap_id)
                for feature in modifiers:
                    if feature["type"] in ("boss", "rib") and shapes[feature["feature_id"]].intersect(window).Volume() > EPS:
                        raise GeometryFailure("snap_fit_obstructed: shell window crosses a boss or rib", snap_id)
                body = body.cut(window).clean()
                _valid(body, snap_id)
                cut_features.append(window)
                if snap_id not in result["recomputed_feature_ids"]:
                    result["recomputed_feature_ids"].append(snap_id)
            _cache_put(connection_key, body)
            aggregate_key = connection_key
        elif connection_features:
            body = _SHAPES[connection_key]
            _SHAPES.move_to_end(connection_key)
            aggregate_key = connection_key

        targeted_features = {}
        for feature in features:
            target_definition_id = feature.get("target_definition_id")
            if target_definition_id:
                targeted_features.setdefault(target_definition_id, []).append(feature)
        imported_bodies = {}
        for definition_id, source_shape in step_sources["source_shapes"].items():
            target_features = targeted_features.get(definition_id, [])
            target_blank = target_sheet_blanks.get(definition_id)
            if target_blank:
                imported_body = shapes[target_blank["feature_id"]].copy()
                for feature in target_features:
                    if feature is target_blank:
                        continue
                    active_id = feature["feature_id"]
                    before = imported_body.Volume()
                    if feature["type"] == "flange":
                        imported_body = imported_body.fuse(shapes[active_id]).clean()
                        if imported_body.Volume() <= before + EPS:
                            raise GeometryFailure("detached_flange: flange must fuse to its target blank", active_id)
                    elif feature["type"] == "sheet_cutout":
                        imported_body = imported_body.cut(shapes[active_id]).clean()
                        if before - imported_body.Volume() <= EPS:
                            raise GeometryFailure("invalid_cut: sheet profile does not remove target material", active_id)
                    _valid(imported_body, active_id)
                    if active_id not in result["recomputed_feature_ids"]:
                        result["recomputed_feature_ids"].append(active_id)
            else:
                imported_body = source_shape.copy()
            for feature in ([] if target_blank else target_features):
                active_id = feature["feature_id"]
                before = imported_body.Volume()
                if feature["type"] == "extrude":
                    imported_body = imported_body.fuse(shapes[active_id]).clean()
                    if imported_body.Volume() <= before + EPS or len(imported_body.Solids()) != len(source_shape.Solids()):
                        raise GeometryFailure("detached_feature: additive feature must fuse to the imported part", active_id)
                else:
                    cutter = shapes[active_id]
                    if feature["type"] == "cut" and isinstance(cutter, cq.Compound):
                        _require_each_cut_profile_intersects(imported_body, cutter, active_id)
                    imported_body = imported_body.cut(cutter).clean()
                    if before - imported_body.Volume() <= EPS:
                        raise GeometryFailure("invalid_cut: sketch profile does not remove imported material", active_id)
                _valid(imported_body, active_id, len(imported_body.Solids()))
                if active_id not in result["recomputed_feature_ids"]:
                    result["recomputed_feature_ids"].append(active_id)
            imported_bodies[definition_id] = imported_body

        base_parts = []
        if shell_id:
            active_id = shell_id
            base_parts.append((shell_id, shell_feature.get("name", "下壳"), "manufactured",
                               [shell_id] + [f["feature_id"] for f in modifiers]
                               + [f["feature_id"] for f in locator_features + snap_features], body))
        elif stock_id:
            active_id = stock_id
            base_parts.append((stock_id, stock_feature.get("name", "CNC 毛坯"), "manufactured",
                               [stock_id] + [f["feature_id"] for f in modifiers], body))
        elif sheet_id:
            active_id = sheet_id
            base_parts.append((sheet_id, sheet_feature.get("name", "钣金毛坯"), "manufactured",
                               [sheet_id] + [f["feature_id"] for f in modifiers], body))
        for feature in features:
            active_id = feature["feature_id"]
            if feature["type"] not in ("lid", "component"):
                continue
            shape = shapes[active_id]
            feature_ids = [active_id]
            if feature["type"] == "lid":
                feature_ids.extend(connection["feature_id"] for connection in locator_features + snap_features)
            kind = "envelope" if feature["type"] == "component" else "manufactured"
            base_parts.append((active_id, feature.get("name", active_id), kind, feature_ids, shape))

        definitions = list(step_sources["definitions"].values())
        instances = step_sources["instances"]
        definition_by_source = {item["source_part_id"]: item for item in definitions if item.get("source_part_id")}
        instances_by_definition = {}
        for instance in instances:
            instances_by_definition.setdefault(instance["definition_id"], []).append(instance)
        parts, part_shapes, physical_shapes = [], [], []
        rendered_faces = 0
        for source_id, name, kind, feature_ids, source_shape in base_parts:
            definition = definition_by_source.get(source_id)
            if definition is None:
                placements = [{"instance_id": source_id, "definition_id": source_id, "name": name,
                               "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}]
                part_kind = kind
                source_features = feature_ids
            else:
                placements = instances_by_definition.get(definition["definition_id"], [])
                part_kind = "envelope" if definition["kind"] == "reference" else "manufactured"
                source_features = feature_ids + [feature["feature_id"] for feature in targeted_features.get(
                    definition["definition_id"], [])]
            for instance in placements:
                active_id = instance["instance_id"]
                # A distinct instance needs independent topology even when it has an identity pose.
                placed = _instance_shape(source_shape.copy(), instance)
                rendered_faces += len(placed.Faces())
                if rendered_faces > _STEP_MAX_FACES:
                    raise GeometryFailure("assembly_resource_limit: preview geometry exceeds 100,000 faces")
                record = _part(placed, instance["instance_id"], instance["name"], part_kind, source_features,
                               project["current_version"])
                record["local_bbox"] = _bbox(source_shape)
                parts.append(record)
                part_shapes.append(placed)
                if part_kind in ("manufactured", "purchased"):
                    physical_shapes.append(placed)
        for definition_id, source_shape in imported_bodies.items():
            definition = step_sources["definitions"][definition_id]
            part_kind = definition["kind"]
            for instance in instances_by_definition.get(definition_id, []):
                active_id = instance["instance_id"]
                placed = source_shape.copy().moved(step_sources["locations"][active_id])
                rendered_faces += len(placed.Faces())
                if rendered_faces > _STEP_MAX_FACES:
                    raise GeometryFailure("assembly_resource_limit: preview geometry exceeds 100,000 faces")
                source_features = [active_id] + [feature["feature_id"] for feature in targeted_features.get(definition_id, [])]
                record = _part(placed, active_id, instance["name"], part_kind, source_features,
                               project["current_version"])
                record["local_bbox"] = _bbox(source_shape)
                parts.append(record)
                part_shapes.append(placed)
                if part_kind in ("manufactured", "purchased"):
                    physical_shapes.append(placed)
        exact = cq.Compound.makeCompound(physical_shapes)
        expected_solids = sum(len(shape.Solids()) for shape in physical_shapes)
        _valid(exact, "assembly", expected_solids)
        active_id = "interference_checks"
        interferences, clearances = _measure_pairs(parts, part_shapes)
        if mesh_instance_id is not None:
            selected = next((index for index, part in enumerate(parts) if part["part_id"] == mesh_instance_id), None)
            if selected is None or parts[selected]["kind"] != "manufactured":
                raise GeometryFailure("static_mesh_source_missing: select a current manufactured instance", mesh_instance_id)
            source_shape = part_shapes[selected]
            static_step = Path(output_dir) / "static-part.step"
            cq.exporters.export(source_shape, str(static_step))
            if static_step.stat().st_size > 100 * 1024 * 1024:
                raise GeometryFailure("static_mesh_source_limit: selected STEP part exceeds 100 MiB", mesh_instance_id)
            restored = cq.importers.importStep(str(static_step)).val()
            _valid(restored, "static_mesh_source", len(source_shape.Solids()))
            if (not math.isclose(restored.Volume(), source_shape.Volume(), rel_tol=1e-7, abs_tol=1e-4)
                    or any(abs(a - b) > 1e-4 for side in ("min", "max")
                           for a, b in zip(_bbox(restored)[side], _bbox(source_shape)[side]))):
                raise GeometryFailure("static_mesh_source_roundtrip: selected B-rep differs after STEP export", mesh_instance_id)
            digest = sha256()
            with static_step.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            result.update({
                "status": "success", "parts": parts, "bounding_box": _bbox(exact),
                "exact": {"format": "B-rep", "valid": True, "solid_count": len(exact.Solids()), "volume_mm3": exact.Volume()},
                "interferences": interferences, "clearances": clearances,
                "mesh_source": {"design_version": project["current_version"],
                                "instance_id": mesh_instance_id, "file_name": static_step.name,
                                "size": static_step.stat().st_size, "sha256": digest.hexdigest()},
            })
            return result
        if motion_samples is not None:
            result.update({
                "status": "success", "parts": parts, "bounding_box": _bbox(exact),
                "exact": {"format": "B-rep", "valid": True, "solid_count": len(exact.Solids()), "volume_mm3": exact.Volume()},
                "interferences": interferences, "clearances": clearances,
                "trajectory": _check_trajectory(parts, part_shapes, motion_samples, project["current_version"],
                                                 clearance_threshold_mm, max_surface_motion_mm),
            })
            return result
        active_id = "export"
        fdm_print = None
        stl_shape = None
        if process == "fdm":
            settings = project.get("spec", {}).get("fdm_print", {})
            orientation = settings.get("orientation", "z_up")
            stl_shape = _fdm_print_shape(exact, orientation)
            unsupported = _fdm_unsupported_triangles(stl_shape, settings.get("max_overhang_from_vertical_degrees"))
            fdm_print = {"design_version": project["current_version"], "orientation": orientation,
                         "build_bbox": _bbox(stl_shape), "support_required": None if unsupported is None else unsupported > 0,
                         "unsupported_triangle_count": unsupported}
        _export(exact, Path(output_dir), stl_shape=stl_shape)
        manufacturing_settings = {item["definition_id"]: item.get("manufacturing")
                                  for item in project.get("part_definitions", [])}
        instance_definitions = {item["instance_id"]: item["definition_id"]
                                for item in project.get("instances", [])}
        fdm_settings = project.get("spec", {}).get("fdm_print", {})
        part_fdm_exports = []
        total_part_fdm_bytes = 0
        for part, part_shape in zip(parts, part_shapes):
            instance_id = part["part_id"]
            definition_id = instance_definitions.get(instance_id)
            manufacturing = manufacturing_settings.get(definition_id) if definition_id else None
            if part["kind"] != "manufactured" or not isinstance(manufacturing, dict) or manufacturing.get("process") != "fdm":
                continue
            exported = _export_fdm_part(
                part_shape, Path(output_dir), project["current_version"], definition_id, instance_id,
                fdm_settings.get("orientation", "z_up"), fdm_settings.get("max_overhang_from_vertical_degrees"),
            )
            total_part_fdm_bytes += exported["size"]
            if total_part_fdm_bytes > 100 * 1024 * 1024:
                raise GeometryFailure("fdm_part_export_limit: project FDM part exports exceed 100 MiB", instance_id)
            part_fdm_exports.append(exported)
        part_cnc_exports = []
        total_part_export_bytes = total_part_fdm_bytes
        for part, part_shape in zip(parts, part_shapes):
            instance_id = part["part_id"]
            definition_id = instance_definitions.get(instance_id)
            manufacturing = manufacturing_settings.get(definition_id) if definition_id else None
            if part["kind"] != "manufactured" or not isinstance(manufacturing, dict) or manufacturing.get("process") != "cnc":
                continue
            exported = _export_cnc_part(part_shape, Path(output_dir), project["current_version"],
                                        definition_id, instance_id)
            total_part_export_bytes += exported["size"]
            if total_part_export_bytes > 100 * 1024 * 1024:
                raise GeometryFailure("part_export_limit: project per-part CAD exports exceed 100 MiB", instance_id)
            part_cnc_exports.append(exported)
        part_sheet_exports = []
        for definition in project.get("part_definitions", []):
            manufacturing = definition.get("manufacturing") or {}
            if manufacturing.get("process") != "sheet_metal" or definition["definition_id"] not in target_sheet_blanks:
                continue
            blank_feature = target_sheet_blanks[definition["definition_id"]]
            target_features = [feature for feature in features
                               if feature.get("target_definition_id") == definition["definition_id"]]
            bend_data = manufacturing.get("sheet_metal_bend_data")
            material_grade = manufacturing["material"]["grade"]
            for instance in instances_by_definition.get(definition["definition_id"], []):
                instance_id = instance["instance_id"]
                pattern = _sheet_flat_pattern(
                    project, blank_feature, target_features, parameters, Path(output_dir),
                    bend_data=bend_data, material_grade=material_grade,
                    file_name=f"part-sheet-{instance_id}.dxf", use_project_source=False,
                )
                if pattern.get("size"):
                    total_part_export_bytes += pattern["size"]
                    if total_part_export_bytes > 100 * 1024 * 1024:
                        raise GeometryFailure("part_export_limit: project per-part CAD exports exceed 100 MiB", instance_id)
                part_sheet_exports.append({
                    "design_version": project["current_version"],
                    "definition_id": definition["definition_id"],
                    "instance_id": instance_id, "flat_pattern": pattern,
                })
        flat_pattern = _sheet_flat_pattern(project, sheet_feature, features, parameters, Path(output_dir)) if sheet_feature else None
        diagnostic = ("B-rep validity and STEP round-trip checked. FDM STL is oriented to the selected build axis and placed on z=0; overhang inspection uses the tessellated surface-normal heuristic. Slicer settings, anisotropy, supports and material/process limits are not validated."
                      if process == "fdm" else
                      "B-rep validity and STEP round-trip checked. Sheet uses constant-thickness 90-degree bends; bend allowance uses the recorded K-factor source when matched. Springback, material suitability and forming limits are not verified."
                      if sheet_id else
                      "B-rep validity and STEP round-trip checked. CNC geometry is cut from the top along +Z; workholding, toolpath collisions, feeds/speeds, surface finish and material cutting data are not verified."
                      if stock_id else
                      "B-rep validity and STEP round-trip checked. Geometric draft and pull checks cover implemented features only; material suitability, moldability, tolerances, threads and strength are not verified.")
        result.update({
            "status": "success", "parts": parts, "bounding_box": _bbox(exact),
            "exact": {"format": "B-rep", "valid": True, "solid_count": len(exact.Solids()), "volume_mm3": exact.Volume()},
            "topology": {"face_count": len(exact.Faces()), "edge_count": len(exact.Edges()),
                         "semantic_references": "version-bound geometric B-rep references; ambiguous matches are nonselectable"},
            "interferences": interferences, "clearances": clearances,
            "imported_nodes": step_sources["nodes"], "imported_files": step_sources["files"],
            "diagnostics": [diagnostic], "flat_pattern": flat_pattern, "part_fdm_exports": part_fdm_exports,
            "part_cnc_exports": part_cnc_exports, "part_sheet_exports": part_sheet_exports,
            "fdm_print": fdm_print,
        })
    except GeometryFailure as error:
        result["diagnostics"] = [str(error)]
        result["failed_feature_id"] = error.feature_id or active_id
    except (ValueError, RuntimeError) as error:
        result["diagnostics"] = [f"kernel_failure at {active_id}: {type(error).__name__}: {error}"]
        result["failed_feature_id"] = active_id
    except Exception as error:
        is_kernel_error = type(error).__module__.startswith("OCP")
        result["status"] = "geometry_failure" if is_kernel_error else "internal_error"
        result["diagnostics"] = [f"{result['status']} at {active_id}: {type(error).__name__}: {error}"]
        result["failed_feature_id"] = active_id
    return result
