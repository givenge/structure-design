"""Versioned, process-safe CAD worker: semantic parameters -> OCCT solids -> previews."""

from __future__ import annotations

from collections import Counter, OrderedDict
from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
from itertools import combinations, product
import io
import json
import math
from pathlib import Path
import platform
import tempfile
from threading import RLock

import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
import ezdxf
import OCP
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepOffsetAPI import BRepOffsetAPI_DraftAngle
from OCP.IFSelect import IFSelect_RetDone
from OCP.Interface import Interface_Static
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Reader, STEPControl_Writer
from OCP.TColStd import TColStd_SequenceOfAsciiString
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDocStd import TDocStd_Document
from OCP.TDF import TDF_Label
from OCP.TopTools import TopTools_ListOfShape
from OCP.XCAFDoc import XCAFDoc_DocumentTool
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt, gp_Quaternion, gp_Trsf, gp_Vec

from .domain import SOLID_ROOT_TYPES, brep_reference_id
from .sketch_solver import solve_sketch
from . import step_export, topology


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
    "extrude": {"sketch_id", "length", "reverse", "channel_group_id", "channel_port_id", "channel_expected_port_count",
                 "channel_bore_diameter_target_mm", "channel_seat_diameter_target_mm", "channel_seat_length_target_mm"},
    "cut": {"sketch_id", "length", "reverse", "channel_group_id", "channel_port_id", "channel_expected_port_count",
            "channel_bore_diameter_target_mm", "channel_seat_diameter_target_mm", "channel_seat_length_target_mm"},
    "hole": {"sketch_id", "length", "reverse", "channel_group_id", "channel_port_id", "channel_expected_port_count",
             "channel_bore_diameter_target_mm", "channel_seat_diameter_target_mm", "channel_seat_length_target_mm"},
    "revolve": {"sketch_id", "angle_degrees", "axis", "axis_position", "operation", "target_feature_id", "channel_group_id",
                "channel_port_id", "channel_expected_port_count", "channel_bore_diameter_target_mm",
                "channel_seat_diameter_target_mm", "channel_seat_length_target_mm"},
    "fillet": {"target_feature_id", "size", "edge_set", "edge_reference_id", "edge_fingerprint", "edge_part_id", "topology_design_version", "face_reference_id", "face_fingerprint", "face_part_id", "face_topology_design_version"},
    "chamfer": {"target_feature_id", "size", "edge_set", "edge_reference_id", "edge_fingerprint", "edge_part_id", "topology_design_version", "face_reference_id", "face_fingerprint", "face_part_id", "face_topology_design_version"},
    "hollow": {"target_feature_id", "thickness", "direction", "face_reference_id", "face_fingerprint", "face_part_id", "face_topology_design_version"},
    "draft": {"target_feature_id", "angle_degrees", "face_reference_id", "face_fingerprint", "face_part_id", "face_topology_design_version", "axis_datum_id", "neutral_plane_datum_id"},
    "pattern": {"target_feature_id", "count", "spacing", "axis", "mode", "row_count", "row_spacing", "datum_id", "angle_degrees"},
    "mirror": {"target_feature_id", "plane", "offset"},
    "boolean": {"operation", "target_feature_id", "tool_feature_id"},
    "sweep": {"profile_sketch_id", "path_sketch_id", "operation", "target_feature_id", "channel_group_id", "channel_port_id",
              "channel_expected_port_count", "channel_bore_diameter_target_mm", "channel_seat_diameter_target_mm",
              "channel_seat_length_target_mm"},
    "loft": {"section_sketch_ids", "ruled", "operation", "target_feature_id", "channel_group_id", "channel_port_id",
             "channel_expected_port_count", "channel_bore_diameter_target_mm", "channel_seat_diameter_target_mm",
             "channel_seat_length_target_mm"},
}
for _kind in ("fillet", "chamfer", "hollow", "draft"):
    _PARAMETERS[_kind].add("face_source_key")
for _kind in ("fillet", "chamfer"):
    _PARAMETERS[_kind].add("edge_source_key")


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
        if type(feature.get("suppressed", False)) is not bool:
            raise GeometryFailure("invalid_suppression: expected a boolean", fid)
        by_id[fid] = feature
        _parameters(feature)
    for feature in features:
        deps = feature.get("depends_on", [])
        if (not isinstance(deps, list) or any(not isinstance(d, str) for d in deps)
                or len(deps) != len(set(deps)) or any(d not in by_id for d in deps)):
            raise GeometryFailure("invalid_dependencies: missing or repeated dependency", feature["feature_id"])
        if not feature.get("suppressed", False) and any(by_id[d].get("suppressed", False) for d in deps):
            raise GeometryFailure("suppressed_dependency: active features require active sources", feature["feature_id"])
    pending, complete = set(by_id), set()
    while pending:
        ready = {fid for fid in pending if set(by_id[fid].get("depends_on", [])) <= complete}
        if not ready:
            raise GeometryFailure("cyclic_dependency: feature graph must be acyclic")
        complete.update(ready)
        pending.difference_update(ready)
    anchor = project.get("rollback_before_feature_id")
    if anchor is not None:
        if not isinstance(anchor, str) or anchor not in by_id:
            raise GeometryFailure("invalid_rollback_position: anchor must name an existing feature")
        features = features[:next(index for index, item in enumerate(features) if item["feature_id"] == anchor)]
    features = [item for item in features if not item.get("suppressed", False)]
    by_id = {item["feature_id"]: item for item in features}
    shells = [f for f in features if f["type"] == "shell"]
    stocks = [f for f in features if f["type"] == "stock"]
    sheet_blanks = [f for f in features if f["type"] == "sheet_blank" and f.get("target_definition_id") is None]
    solid_roots = [f for f in features if f["type"] in SOLID_ROOT_TYPES
                   and (f.get("parameters") or {}).get("operation", "add") == "add"
                   and f.get("target_definition_id") is None and not f.get("depends_on")]
    if (len(shells) > 1 or len(stocks) > 1 or len(sheet_blanks) > 1 or (shells and stocks)
            or (sheet_blanks and (shells or stocks or project.get("step_imports")))
            or (stocks and project.get("step_imports"))
            or (solid_roots and (stocks or sheet_blanks))
            or (not shells and not stocks and not sheet_blanks and not solid_roots and not project.get("step_imports"))):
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
    solid_root_ids = {feature["feature_id"] for feature in solid_roots}
    consumed_tools = set()
    consumed_roots = set()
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
            raise GeometryFailure("invalid_dependencies: missing, sleeping or repeated dependency", fid)
        if not feature.get("suppressed", False) and any(by_id[d].get("suppressed", False) for d in deps):
            raise GeometryFailure("suppressed_dependency: active features require active sources", fid)
        params = feature.get("parameters")
        target_feature_id = params.get("target_feature_id") if isinstance(params, dict) else None
        channel_group_id = params.get("channel_group_id", "") if isinstance(params, dict) else ""
        if (not isinstance(channel_group_id, str) or len(channel_group_id) > 100
                or any(not (character.isascii() and (character.isalnum() or character in "_-"))
                       for character in channel_group_id)):
            raise GeometryFailure("invalid_channel_group: channel group ID must be ASCII alphanumeric, underscore or dash", fid)
        if channel_group_id and not (
            feature["type"] in ("cut", "hole")
            or feature["type"] in ("revolve", "sweep", "loft") and params.get("operation") == "cut"
        ):
            raise GeometryFailure("invalid_channel_group: only subtractive features can join a channel group", fid)
        if feature["type"] == "boolean" and not isinstance(params, dict):
            raise GeometryFailure("invalid_parameters: Boolean parameters are required", fid)
        if feature["type"] in ("hollow", "draft", "pattern", "mirror") and target_feature_id not in deps:
            raise GeometryFailure("invalid_dependencies: geometric operations must depend on their source feature", fid)
        if (feature["type"] in ("revolve", "sweep", "loft")
                and params.get("operation", "add") == "cut"
                and params.get("target_feature_id") not in deps):
            raise GeometryFailure("invalid_dependencies: subtractive profiles must depend on their target body", fid)
        target_definition_id = feature.get("target_definition_id")
        target = imported_definitions.get(target_definition_id)
        cnc_target = (target is not None and target.get("kind") == "manufactured"
                      and (target.get("manufacturing") or {}).get("process") == "cnc")
        sheet_target = (target is not None and target.get("kind") == "manufactured"
                        and (target.get("manufacturing") or {}).get("process") == "sheet_metal")
        allowed_target_feature = (feature["type"] in ("extrude", "cut", "hole") and not sheet_target) or (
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
            if not solid_root_ids:
                raise GeometryFailure("invalid_target: STEP-only project features must target an imported definition", fid)
        root_dependencies = solid_root_ids.intersection(deps)
        if channel_group_id and (feature.get("target_definition_id") is not None or len(root_dependencies) != 1):
            raise GeometryFailure("invalid_channel_group: channel cuts must belong to one native body", fid)
        if len(root_dependencies) > 1 and feature["type"] != "boolean":
            raise GeometryFailure("invalid_dependencies: a feature cannot depend on multiple freeform roots", fid)
        if feature["type"] == "boolean":
            target_id, tool_id = params.get("target_feature_id"), params.get("tool_feature_id")
            if (target_id not in solid_root_ids or tool_id not in solid_root_ids
                    or target_id == tool_id
                    or not {target_id, tool_id} <= set(deps)
                    or root_dependencies != {target_id, tool_id}):
                raise GeometryFailure("invalid_dependencies: Boolean operands must be independent native roots", fid)
            if target_id in consumed_roots or tool_id in consumed_roots or target_id in consumed_tools or tool_id in consumed_tools:
                raise GeometryFailure("invalid_dependencies: a Boolean operand body is already consumed", fid)
            if any(item is not feature and tool_id in item.get("depends_on", []) for item in features):
                raise GeometryFailure("invalid_dependencies: Boolean tool body has dependent features", fid)
            consumed_tools.add(tool_id)
            if params.get("operation") == "split":
                consumed_roots.add(target_id)
        if feature["type"] != "boolean" and root_dependencies.intersection(consumed_tools | consumed_roots):
            raise GeometryFailure("invalid_dependencies: a consumed Boolean body cannot have dependent features", fid)
        if target_definition_id is not None and root_dependencies:
            raise GeometryFailure("invalid_dependencies: imported-part features cannot depend on freeform roots", fid)
        if root_dependencies and feature["type"] not in (
                SOLID_ROOT_TYPES | {"cut", "hole", "fillet", "chamfer", "hollow", "draft", "pattern", "mirror", "boolean"}):
            raise GeometryFailure("invalid_dependencies: unsupported freeform body operation", fid)
        if (shell_id is not None and feature["type"] != "shell" and fid not in solid_root_ids
                and target_definition_id is None
                and shell_id not in deps and not root_dependencies):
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
        ordered.append(ready[0])
        complete.add(ready[0]["feature_id"])
    ordered_position = {feature["feature_id"]: index for index, feature in enumerate(ordered)}
    for feature in features:
        if feature["type"] != "boolean" or feature["parameters"].get("operation") != "split":
            continue
        target_id = feature["parameters"]["target_feature_id"]
        if any(other["feature_id"] != feature["feature_id"] and target_id in other.get("depends_on", [])
               and ordered_position[other["feature_id"]] > ordered_position[feature["feature_id"]]
               for other in features):
            raise GeometryFailure("invalid_dependencies: split must be the last operation on its target body", feature["feature_id"])
    consumed_roots.update(consumed_tools)
    consumed_definitions = {part["definition_id"] for part in project.get("part_definitions", [])
                            if part.get("source_part_id") in consumed_roots}
    if (any(part.get("datums") for part in project.get("part_definitions", [])
            if part.get("definition_id") in consumed_definitions)
            or any(sketch.get("datum_definition_id") in consumed_definitions for sketch in project.get("sketches", []))):
        raise GeometryFailure("invalid_dependencies: Boolean-consumed parts cannot own local datums or datum-bound sketches")
    instances = {item["instance_id"]: item for item in project.get("instances", [])}
    if any(joint.get("status", "valid") == "valid" and any(
            instances.get(instance_id) and instances[instance_id].get("definition_id") in consumed_definitions
            for instance_id in (joint.get("parent_instance_id"), joint.get("child_instance_id")))
           for joint in project.get("joints", [])):
        raise GeometryFailure("invalid_dependencies: Boolean-consumed parts cannot have valid assembly joints")
    definitions_by_source = {part.get("source_part_id"): part for part in project.get("part_definitions", [])
                             if part.get("source_part_id") in consumed_roots}
    for root_id in consumed_roots:
        definition = definitions_by_source.get(root_id)
        if definition is None:
            continue
        placements = [item for item in project.get("instances", []) if item.get("definition_id") == definition["definition_id"]]
        if (len(placements) != 1 or placements[0].get("parent_instance_id") is not None
                or placements[0].get("pose", {}).get("translation_mm", [0, 0, 0]) != [0, 0, 0]
                or placements[0].get("pose", {}).get("rotation_xyzw", [0, 0, 0, 1]) != [0, 0, 0, 1]):
            raise GeometryFailure("invalid_dependencies: Boolean operands must each have one unplaced native instance", root_id)
    body_owners = {root_id: root_id for root_id in solid_root_ids}
    if shell_id:
        body_owners[shell_id] = shell_id
    for feature in ordered:
        fid = feature["feature_id"]
        if fid in body_owners:
            continue
        deps = feature.get("depends_on", [])
        if feature["type"] == "boolean":
            target_owner = body_owners.get(feature["parameters"]["target_feature_id"])
            tool_owner = body_owners.get(feature["parameters"]["tool_feature_id"])
            dependency_owners = {body_owners[item] for item in deps if item in body_owners}
            if (target_owner not in solid_root_ids or tool_owner not in solid_root_ids or target_owner == tool_owner
                    or dependency_owners != {target_owner, tool_owner}):
                raise GeometryFailure("invalid_dependencies: Boolean operands cannot cross unsupported part bodies", fid)
            body_owners[fid] = target_owner
            continue
        dependency_owners = {body_owners[item] for item in deps if item in body_owners}
        if feature.get("target_definition_id") is not None:
            if dependency_owners:
                raise GeometryFailure("invalid_dependencies: imported-part features cannot depend on native bodies", fid)
            continue
        if len(dependency_owners) > 1:
            raise GeometryFailure("invalid_dependencies: features cannot cross part-body ownership", fid)
        if feature["type"] in ("component", "lid", "locator", "snap_fit"):
            if dependency_owners.intersection(solid_root_ids):
                raise GeometryFailure("invalid_dependencies: separate part features cannot depend on a freeform body", fid)
            if shell_id is None and feature["type"] != "component":
                raise GeometryFailure("invalid_dependencies: this feature requires a shell", fid)
            continue
        owner = next(iter(dependency_owners), None)
        if owner in solid_root_ids:
            if owner not in deps or feature["type"] not in (
                    SOLID_ROOT_TYPES | {"cut", "hole", "fillet", "chamfer", "hollow", "draft", "pattern", "mirror"}):
                raise GeometryFailure("invalid_dependencies: freeform features must name exactly one root body", fid)
            params = feature.get("parameters")
            target = params.get("target_feature_id") if isinstance(params, dict) else None
            if any(body_owners.get(item) != owner for item in deps if item in body_owners):
                raise GeometryFailure("invalid_dependencies: features cannot cross part-body ownership", fid)
            if target and body_owners.get(target) != owner:
                raise GeometryFailure("invalid_dependencies: geometric targets must belong to the same part body", fid)
            body_owners[fid] = owner
        elif shell_id and shell_id in deps:
            body_owners[fid] = shell_id
        elif not solid_root_ids:
            continue
        elif shell_id is None:
            raise GeometryFailure("invalid_dependencies: freeform features must depend on their solid root", fid)
    instances = {item.get("instance_id"): item for item in project.get("instances", [])}
    definitions = {item.get("definition_id"): item for item in project.get("part_definitions", [])}
    for feature in ordered:
        params, kind = feature.get("parameters") or {}, feature["type"]
        origin = feature.get("topology_origin")
        if origin is not None and (not isinstance(origin, dict)
                or set(origin) != {"project_id", "design_version"}
                or not isinstance(origin["project_id"], str) or not 1 <= len(origin["project_id"]) <= 100
                or origin["project_id"] == project.get("id")
                or type(origin["design_version"]) is not int or origin["design_version"] < 1):
            raise GeometryFailure("invalid_topology_reference: invalid origin context", feature["feature_id"])
        binding = None
        if kind in ("fillet", "chamfer") and params.get("edge_set") == "selected":
            binding = ("edge", params.get("edge_reference_id"), params.get("edge_fingerprint"),
                       params.get("edge_part_id"), params.get("topology_design_version"), params.get("target_feature_id"))
        elif ((kind in ("fillet", "chamfer") and params.get("edge_set") == "face")
              or kind == "draft" or kind == "hollow" and params.get("face_reference_id")):
            binding = ("face", params.get("face_reference_id"), params.get("face_fingerprint"),
                       params.get("face_part_id"), params.get("face_topology_design_version"), params.get("target_feature_id"))
        if binding is None:
            if origin is not None:
                raise GeometryFailure("invalid_topology_reference: origin requires a selected edge or face", feature["feature_id"])
            continue
        topology_kind, reference_id, fingerprint, part_id, version, target_id = binding
        source_version = origin["design_version"] if origin else project.get("current_version", 0)
        if (not isinstance(part_id, str) or not isinstance(target_id, str) or type(version) is not int
                or version < 1 or version > source_version
                or reference_id != brep_reference_id(version, part_id, topology_kind, fingerprint)
                or target_id not in feature.get("depends_on", [])):
            raise GeometryFailure("invalid_topology_reference: target must be version-bound to its body", feature["feature_id"])
        instance = instances.get(part_id)
        definition = definitions.get(instance.get("definition_id")) if instance else None
        if definition is None or definition.get("source_part_id") != target_id:
            raise GeometryFailure("invalid_topology_reference: selected topology belongs to another body", feature["feature_id"])
    return ordered


def _parameters(feature: dict) -> dict:
    fid, kind, params = feature["feature_id"], feature["type"], feature.get("parameters")
    if not isinstance(params, dict):
        raise GeometryFailure("invalid_parameters: parameters must be an object", fid)
    legacy = {
        "extrude": ({"sketch_id", "length", "reverse"}, {"channel_group_id": ""}),
        "cut": ({"sketch_id", "length", "reverse"}, {"channel_group_id": ""}),
        "hole": ({"sketch_id", "length", "reverse"}, {"channel_group_id": ""}),
        "revolve": ({"sketch_id", "angle_degrees", "axis", "axis_position"},
                    {"operation": "add", "target_feature_id": "", "channel_group_id": ""}),
        "sweep": ({"profile_sketch_id", "path_sketch_id"},
                   {"operation": "add", "target_feature_id": "", "channel_group_id": ""}),
        "loft": ({"section_sketch_ids", "ruled"},
                  {"operation": "add", "target_feature_id": "", "channel_group_id": ""}),
        "hollow": ({"target_feature_id", "thickness"}, {
            "direction": "inward", "face_reference_id": "", "face_fingerprint": "",
            "face_part_id": "", "face_topology_design_version": 0,
        }),
        "pattern": ({"target_feature_id", "count", "spacing", "axis"}, {
            "mode": "linear", "row_count": 1, "row_spacing": 10, "datum_id": "", "angle_degrees": 360,
        }),
    }
    if kind in legacy and set(params) == legacy[kind][0]:
        params = {**params, **legacy[kind][1]}
    if kind in ("extrude", "cut", "hole", "revolve", "sweep", "loft"):
        for key, value in {"channel_group_id": "", "channel_port_id": "", "channel_expected_port_count": None,
                           "channel_bore_diameter_target_mm": None, "channel_seat_diameter_target_mm": None,
                           "channel_seat_length_target_mm": None}.items():
            params.setdefault(key, value)
    if kind in ("fillet", "chamfer"):
        old = {"target_feature_id", "size", "edge_set"}
        edge = old | {"edge_reference_id", "edge_fingerprint", "edge_part_id", "topology_design_version"}
        face_defaults = {"face_reference_id": "", "face_fingerprint": "", "face_part_id": "",
                         "face_topology_design_version": 0}
        if set(params) == old:
            params = {**params, "edge_reference_id": "", "edge_fingerprint": "", "edge_part_id": "",
                      "topology_design_version": 0, **face_defaults}
        elif set(params) == edge:
            params = {**params, **face_defaults}
    if kind in ("fillet", "chamfer"):
        params.setdefault("edge_source_key", "")
    if kind in ("fillet", "chamfer", "hollow", "draft"):
        params.setdefault("face_source_key", "")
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
            allowed = ("inward", "outward") if kind == "hollow" else ("up", "down")
            if value not in allowed:
                raise GeometryFailure(f"invalid_parameters: direction must be one of {allowed}", fid)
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
            if not isinstance(value, str) or (not value and not (kind in ("revolve", "sweep", "loft") and params["operation"] == "add")):
                raise GeometryFailure("invalid_parameters: target_feature_id must be a nonempty string", fid)
        elif key == "tool_feature_id":
            if not isinstance(value, str) or not value:
                raise GeometryFailure("invalid_parameters: tool_feature_id must be a nonempty string", fid)
        elif key == "operation":
            allowed = ("fuse", "common", "cut", "split") if kind == "boolean" else ("add", "cut")
            if kind not in ("boolean", "revolve", "sweep", "loft") or value not in allowed:
                raise GeometryFailure("invalid_parameters: unsupported operation", fid)
        elif key == "mode":
            if kind != "pattern" or value not in ("linear", "rectangular", "circular"):
                raise GeometryFailure("invalid_parameters: unsupported pattern mode", fid)
        elif key == "edge_set":
            if value not in ("all", "selected", "face"):
                raise GeometryFailure("invalid_parameters: edge_set must be all, selected or face", fid)
        elif key in ("edge_source_key", "face_source_key"):
            if not isinstance(value, str) or value and (len(value) != 69 or not value.startswith("topo_")
                    or any(char not in "0123456789abcdef" for char in value[5:])):
                raise GeometryFailure("invalid_parameters: topology source key must be a semantic SHA-256 identity", fid)
        elif key == "edge_reference_id":
            if not isinstance(value, str) or (value and (not value.startswith("brep_") or len(value) != 69
                    or any(c not in "0123456789abcdef" for c in value[5:]))):
                raise GeometryFailure("invalid_parameters: edge_reference_id must be a B-rep reference ID", fid)
        elif key == "edge_fingerprint":
            if not isinstance(value, str) or (value and (len(value) != 64 or any(c not in "0123456789abcdef" for c in value))):
                raise GeometryFailure("invalid_parameters: edge_fingerprint must be a SHA-256 fingerprint", fid)
        elif key == "edge_part_id":
            if not isinstance(value, str) or len(value) > 100:
                raise GeometryFailure("invalid_parameters: edge_part_id must be a part ID", fid)
        elif key == "face_reference_id":
            if not isinstance(value, str) or value and (len(value) != 69 or not value.startswith("brep_")
                    or any(char not in "0123456789abcdef" for char in value[5:])):
                raise GeometryFailure("invalid_parameters: face_reference_id must be a B-rep reference ID", fid)
        elif key == "face_fingerprint":
            if not isinstance(value, str) or value and (len(value) != 64
                    or any(char not in "0123456789abcdef" for char in value)):
                raise GeometryFailure("invalid_parameters: face_fingerprint must be a SHA-256 fingerprint", fid)
        elif key == "face_part_id":
            if not isinstance(value, str) or len(value) > 100:
                raise GeometryFailure("invalid_parameters: face_part_id must be a part ID", fid)
        elif key in ("axis_datum_id", "neutral_plane_datum_id"):
            if not isinstance(value, str) or not value or len(value) > 100:
                raise GeometryFailure(f"invalid_parameters: {key} must be a datum ID", fid)
        elif key == "datum_id":
            if not isinstance(value, str) or len(value) > 100:
                raise GeometryFailure("invalid_parameters: datum_id must be a datum ID", fid)
        elif key == "topology_design_version":
            if type(value) is not int or value < 0:
                raise GeometryFailure("invalid_parameters: topology_design_version must be a nonnegative integer", fid)
        elif key == "face_topology_design_version":
            if type(value) is not int or value < 0:
                raise GeometryFailure("invalid_parameters: face_topology_design_version must be a nonnegative integer", fid)
        elif key in ("count", "row_count"):
            low = 2 if key == "count" else 1
            if type(value) is not int or not low <= value <= 100:
                raise GeometryFailure(f"invalid_parameters: {key} must be between {low} and 100", fid)
        elif key == "angle_degrees":
            if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
                    or kind == "draft" and (value == 0 or abs(value) >= 10)
                    or kind in ("revolve", "pattern") and not 0 < value <= 360):
                raise GeometryFailure("invalid_parameters: angle_degrees is outside the supported range", fid)
        elif key == "reverse":
            if not isinstance(value, bool):
                raise GeometryFailure("invalid_parameters: reverse must be boolean", fid)
        elif key == "channel_group_id":
            if (not isinstance(value, str) or len(value) > 100
                    or any(not (character.isascii() and (character.isalnum() or character in "_-"))
                           for character in value)):
                raise GeometryFailure("invalid_parameters: channel_group_id is invalid", fid)
        elif key == "channel_port_id":
            if (not isinstance(value, str) or len(value) > 100
                    or any(not (character.isascii() and (character.isalnum() or character in "_-"))
                           for character in value)):
                raise GeometryFailure("invalid_parameters: channel_port_id is invalid", fid)
        elif key == "channel_expected_port_count":
            if value is not None and (type(value) is not int or not 1 <= value <= 100):
                raise GeometryFailure("invalid_parameters: channel_expected_port_count must be 1–100", fid)
        elif key in ("channel_bore_diameter_target_mm", "channel_seat_diameter_target_mm", "channel_seat_length_target_mm"):
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                      or not math.isfinite(value) or not 0 < value <= 10000):
                raise GeometryFailure(f"invalid_parameters: {key} must be positive finite mm", fid)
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
    if kind in ("extrude", "cut", "hole", "revolve", "sweep", "loft"):
        target_dimensions = (params["channel_bore_diameter_target_mm"], params["channel_seat_diameter_target_mm"],
                            params["channel_seat_length_target_mm"])
        has_dimensions = any(value is not None for value in target_dimensions)
        if (not params["channel_group_id"] and (params["channel_port_id"] or params["channel_expected_port_count"] or has_dimensions)
                or bool(params["channel_port_id"]) != has_dimensions
                or (params["channel_seat_diameter_target_mm"] is None) != (params["channel_seat_length_target_mm"] is None)
                or params["channel_bore_diameter_target_mm"] is not None
                and params["channel_seat_diameter_target_mm"] is not None
                and params["channel_seat_diameter_target_mm"] <= params["channel_bore_diameter_target_mm"]):
            raise GeometryFailure("invalid_channel_target: group, port ID and dimensional targets must be consistent", fid)
    if kind in ("fillet", "chamfer"):
        edge_data = (params["edge_reference_id"], params["edge_fingerprint"], params["edge_part_id"])
        face_data = (params["face_reference_id"], params["face_fingerprint"], params["face_part_id"])
        if params["edge_set"] == "selected":
            if (not all(edge_data) or params["topology_design_version"] < 1 or any(face_data)
                    or params["face_topology_design_version"] or params["face_source_key"]):
                raise GeometryFailure("invalid_parameters: selected edge requires a version-bound B-rep reference", fid)
            if params["edge_reference_id"] != brep_reference_id(params["topology_design_version"], params["edge_part_id"], "edge", params["edge_fingerprint"]):
                raise GeometryFailure("invalid_parameters: selected edge ID does not match its reference", fid)
        elif params["edge_set"] == "face":
            if (not all(face_data) or params["face_topology_design_version"] < 1 or any(edge_data)
                    or params["topology_design_version"] or params["edge_source_key"]):
                raise GeometryFailure("invalid_parameters: selected face requires a version-bound B-rep reference", fid)
            if params["face_reference_id"] != brep_reference_id(params["face_topology_design_version"], params["face_part_id"], "face", params["face_fingerprint"]):
                raise GeometryFailure("invalid_parameters: selected face ID does not match its reference", fid)
        elif (any(edge_data) or params["topology_design_version"] or any(face_data) or params["face_topology_design_version"]
              or params["edge_source_key"] or params["face_source_key"]):
            raise GeometryFailure("invalid_parameters: all-edge treatment cannot specify a selected topology target", fid)
    if kind in ("hollow", "draft"):
        face_data = (params["face_reference_id"], params["face_fingerprint"], params["face_part_id"])
        if kind == "draft" or any(face_data) or params["face_topology_design_version"] or params["face_source_key"]:
            if not all(face_data) or params["face_topology_design_version"] < 1:
                raise GeometryFailure("invalid_parameters: selected face requires a version-bound B-rep reference", fid)
            if params["face_reference_id"] != brep_reference_id(params["face_topology_design_version"], params["face_part_id"], "face", params["face_fingerprint"]):
                raise GeometryFailure("invalid_parameters: selected face ID does not match its reference", fid)
    if kind == "pattern" and (
            params["mode"] == "linear" and params["datum_id"]
            or params["mode"] == "rectangular" and (not params["datum_id"] or params["row_count"] < 2)
            or params["mode"] == "circular" and not params["datum_id"]):
        raise GeometryFailure("invalid_parameters: pattern mode requires a matching datum and counts", fid)
    if kind == "pattern" and params["mode"] == "rectangular" and params["count"] * params["row_count"] > 100:
        raise GeometryFailure("invalid_parameters: rectangular pattern is limited to 100 total instances", fid)
    if kind in ("revolve", "sweep", "loft"):
        if params["operation"] == "cut" and not params["target_feature_id"]:
            raise GeometryFailure("invalid_parameters: subtractive profile requires a target feature", fid)
        if params["operation"] == "add" and params["target_feature_id"]:
            raise GeometryFailure("invalid_parameters: additive profile cannot declare a cut target", fid)
    return params


def _validate_channel_targets(features: list[dict], parameters: dict[str, dict]) -> None:
    by_id = {feature["feature_id"]: feature for feature in features}
    roots = {feature["feature_id"] for feature in features
             if feature["type"] in ("shell", "stock", "sheet_blank", *SOLID_ROOT_TYPES)
             and (feature.get("parameters") or {}).get("operation", "add") == "add"
             and not feature.get("depends_on")}
    groups = {}
    for feature in features:
        params = parameters[feature["feature_id"]]
        if not params.get("channel_group_id"):
            continue
        pending, visited, found_roots = list(feature.get("depends_on", [])), set(), set()
        while pending:
            source_id = pending.pop()
            if source_id in visited:
                continue
            visited.add(source_id)
            source = by_id.get(source_id)
            if source is None:
                continue
            if source_id in roots:
                found_roots.add(source_id)
            else:
                pending.extend(source.get("depends_on", []))
        if len(found_roots) != 1:
            raise GeometryFailure("invalid_channel_group: channel targets must belong to one native body", feature["feature_id"])
        key = (params["channel_group_id"], next(iter(found_roots)))
        target = groups.setdefault(key, {"ports": set(), "count_declared": False})
        port_id = params["channel_port_id"]
        if port_id in target["ports"]:
            raise GeometryFailure("invalid_channel_target: port IDs must be unique within a group", feature["feature_id"])
        if port_id:
            target["ports"].add(port_id)
        expected_count = params["channel_expected_port_count"]
        if expected_count is not None:
            if target["count_declared"]:
                raise GeometryFailure("invalid_channel_target: expected port count must be declared once per group", feature["feature_id"])
            target["count_declared"] = True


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


def _shell_draft_slope(shell: dict) -> float:
    angle = shell.get("draft_angle", 0)
    return math.tan(math.radians(angle)) if angle > EPS else 0


def _locator_center(p: dict, shell: dict, feature_id: str) -> tuple[float, float]:
    radius = (p["pin_diameter"] + p["clearance"]) / 2
    corner = shell["corner_radius"]
    if p["pin_diameter"] + p["clearance"] >= shell["wall_thickness"]:
        raise GeometryFailure("locator_hole_too_wide: pin clearance hole must leave material on both sides", feature_id)
    if p["side"] in ("front", "back"):
        if not corner + radius <= p["position"] <= shell["length"] - corner - radius:
            raise GeometryFailure("locator_position: pin must lie on a straight top-wall segment", feature_id)
        y = (shell["wall_thickness"] / 2 if p["side"] == "front"
             else shell["width"] - shell["wall_thickness"] / 2)
        return p["position"], y
    if not corner + radius <= p["position"] <= shell["width"] - corner - radius:
        raise GeometryFailure("locator_position: pin must lie on a straight top-wall segment", feature_id)
    x = (shell["wall_thickness"] / 2 if p["side"] == "left"
         else shell["length"] - shell["wall_thickness"] / 2)
    return x, p["position"]


def _locator_pin(p: dict, shell: dict, lid: dict, feature_id: str, source_origin) -> cq.Shape:
    embed = p["pin_length"] - lid["gap"]
    if embed <= EPS or embed > shell["height"] - shell["floor_thickness"]:
        raise GeometryFailure("locator_length: pin must enter the top wall without reaching the floor", feature_id)
    x, y = _locator_center(p, shell, feature_id)
    root_radius = p["pin_diameter"] / 2
    tip_radius = root_radius - p["pin_length"] * _shell_draft_slope(shell)
    if tip_radius <= EPS:
        raise GeometryFailure("locator_draft: draft angle consumes the locating pin", feature_id)
    bottom = shell["height"] + lid["gap"] - p["pin_length"]
    pin = topology.cylinder_or_cone(root_radius if shell["draft_angle"] <= EPS else tip_radius,
                                    root_radius, p["pin_length"], source_origin)
    pin = topology.translated(pin, (x, y, bottom))
    return _valid(pin, feature_id)


def _snap_fit_geometry(p: dict, shell: dict, lid: dict, feature_id: str, source_origin) -> tuple[cq.Shape, cq.Shape]:
    slope = _shell_draft_slope(shell)
    if p["clearance"] <= EPS:
        raise GeometryFailure("invalid_snap_fit: a positive beam and window clearance is required", feature_id)
    z0 = shell["height"] + lid["gap"] - p["beam_length"]
    window_top = z0 + p["hook_height"] + p["clearance"]
    if z0 <= shell["floor_thickness"] or window_top >= shell["height"]:
        raise GeometryFailure("invalid_snap_fit: beam hook and shell window must remain inside the side wall", feature_id)
    wall_inset = (shell["height"] - z0) * slope
    outer_corner = max(shell["corner_radius"], wall_inset)
    cavity_corner = max(shell["corner_radius"] - shell["wall_thickness"], wall_inset)
    half_window = p["beam_width"] / 2 + p["clearance"]
    half_head = p["beam_width"] / 2 + p["hook_overhang"]
    if (p["position"] < outer_corner + half_window
            or p["position"] > shell["length"] - outer_corner - half_window
            or p["position"] < shell["wall_thickness"] + cavity_corner + half_head
            or p["position"] > shell["length"] - shell["wall_thickness"] - cavity_corner - half_head):
        raise GeometryFailure("invalid_snap_fit: hook and shell window must fit on a straight wall segment", feature_id)

    x0 = p["position"] - p["beam_width"] / 2
    head_x = p["position"] - half_head
    neck_z = p["hook_height"]
    if p["side"] == "front":
        outer_y0, outer_yh = wall_inset, 0
        inner_yh = shell["wall_thickness"] + (shell["height"] - z0 - neck_z) * slope
        beam_y0, beam_yh = outer_y0 - p["clearance"] - p["beam_thickness"], outer_yh - p["clearance"] - p["beam_thickness"]
        beam_inner_y0, beam_inner_yh = outer_y0 - p["clearance"], outer_yh - p["clearance"]
        neck_range = (beam_inner_y0 - neck_z * slope - EPS, inner_yh + p["clearance"])
        head_range = (inner_yh + p["clearance"], inner_yh + p["clearance"] + p["hook_depth"])
        window_range = ((shell["height"] - window_top - EPS) * slope - EPS,
                        shell["wall_thickness"] + (shell["height"] - z0 + EPS) * slope + EPS)
        connector_range = (beam_yh, shell["wall_thickness"] / 2)
    else:
        outer_y0, outer_yh = shell["width"] - wall_inset, shell["width"]
        inner_yh = shell["width"] - shell["wall_thickness"] - (shell["height"] - z0 - neck_z) * slope
        beam_y0, beam_yh = outer_y0 + p["clearance"], outer_yh + p["clearance"]
        beam_inner_y0, beam_inner_yh = outer_y0 + p["clearance"], outer_yh + p["clearance"]
        neck_range = (inner_yh - p["clearance"], beam_inner_y0 + neck_z * slope + EPS)
        head_range = (inner_yh - p["clearance"] - p["hook_depth"], inner_yh - p["clearance"])
        window_range = (shell["width"] - shell["wall_thickness"] - (shell["height"] - z0 + EPS) * slope - EPS,
                        shell["width"] - (shell["height"] - window_top - EPS) * slope + EPS)
        connector_range = (shell["width"] - shell["wall_thickness"] / 2, beam_yh + p["beam_thickness"])

    beam_bottom = _rounded_profile(p["beam_width"], p["beam_thickness"], 0, z0, x0, beam_y0)
    beam_top = _rounded_profile(p["beam_width"], p["beam_thickness"], 0, shell["height"], x0, beam_yh)
    beam = topology.template_solid(beam_bottom, beam_top, shell["height"] - z0, [source_origin, "beam"])
    connector = topology.translated(topology.box(p["beam_width"], connector_range[1] - connector_range[0],
                                                 lid["gap"] + EPS, [source_origin, "connector"]),
                                    (x0, connector_range[0], shell["height"]))
    neck = topology.translated(topology.box(p["beam_width"], neck_range[1] - neck_range[0], neck_z,
                                            [source_origin, "neck"]), (x0, neck_range[0], z0))
    head = topology.translated(topology.box(p["beam_width"] + 2 * p["hook_overhang"],
                                            head_range[1] - head_range[0], neck_z, [source_origin, "head"]),
                               (head_x, head_range[0], z0))
    clip = topology.boolean(beam, connector, "fuse", source_origin)
    for part in (neck, head):
        clip = topology.boolean(clip, part, "fuse", source_origin)
    clip = _valid(clip, feature_id)
    window = topology.translated(topology.box(p["beam_width"] + 2 * p["clearance"], window_range[1] - window_range[0],
                                              p["hook_height"] + p["clearance"] + 2 * EPS,
                                              [source_origin, "window"]),
                                 (x0 - p["clearance"], window_range[0], z0 - EPS))
    window = _valid(window, feature_id)
    return clip, window


def _rounded_profile(length, width, radius, z=0, x=0, y=0):
    r = radius if radius > EPS else 0
    sides = {
        "Front": ((r, 0), (length - r, 0)),
        "Right": ((length, r), (length, width - r)),
        "Back": ((length - r, width), (r, width)),
        "Left": ((0, width - r), (0, r)),
    }
    def point(p):
        return cq.Vector(p[0] + x, p[1] + y, z)
    edges = {role: cq.Edge.makeLine(point(start), point(end)) for role, (start, end) in sides.items()}
    if r:
        q = math.sqrt(.5)
        arcs = [
            ("Front", "Right", (length - r + r * q, r - r * q)),
            ("Right", "Back", (length - r + r * q, width - r + r * q)),
            ("Back", "Left", (r - r * q, width - r + r * q)),
            ("Left", "Front", (r - r * q, r - r * q)),
        ]
        for first, second, through in arcs:
            edges[first + second] = cq.Edge.makeThreePointArc(
                point(sides[first][1]), point(through), point(sides[second][0]))
    return edges


def _drafted_rounded_box(length: float, width: float, height: float, radius: float, angle: float, feature_id: str,
                         source_origin=None) -> cq.Shape:
    if angle <= EPS:
        if source_origin is not None:
            return topology.template_solid(_rounded_profile(length, width, radius), None, height, source_origin)
        return _rounded_box(length, width, height, radius)
    shrink = height * math.tan(math.radians(angle))
    top_length, top_width = length - 2 * shrink, width - 2 * shrink
    if min(top_length, top_width) <= EPS:
        raise GeometryFailure("draft_angle_consumes_profile: drafted sides collapse before the top", feature_id)
    if source_origin is not None:
        return topology.template_solid(_rounded_profile(length, width, radius),
                                       _rounded_profile(top_length, top_width, max(radius - shrink, 0),
                                                        height, shrink, shrink), height, source_origin)
    bottom = _rounded_wire(length, width, radius, 0)
    top = _rounded_wire(top_length, top_width, max(radius - shrink, 0), height, shrink, shrink)
    return cq.Solid.makeLoft([bottom, top], ruled=True)


def _valid(shape: cq.Shape, feature_id: str, solids: int = 1) -> cq.Shape:
    if shape.isNull() or not shape.isValid() or len(shape.Solids()) != solids:
        raise GeometryFailure("invalid_solid: empty, invalid or disconnected geometry", feature_id)
    try:
        shape, _ = topology.precise_planar_ellipses(shape)
        volume = topology.volume(shape)
    except ValueError as exc:
        raise GeometryFailure(f"invalid_solid: {exc}", feature_id) from exc
    if not math.isfinite(volume) or volume <= EPS:
        raise GeometryFailure("invalid_solid: empty, invalid or disconnected geometry", feature_id)
    return shape


def _split_part_id(feature_id: str, index: int) -> str:
    return f"split_{sha256(feature_id.encode()).hexdigest()[:24]}_{index + 1}"


def _split_solids(shape: cq.Shape, feature_id: str) -> list[cq.Solid]:
    solids = shape.Solids()
    if (len(solids) < 2 or not shape.isValid()
            or any(solid.isNull() or not solid.isValid() or not math.isfinite(topology.volume(solid)) or topology.volume(solid) <= EPS
                   for solid in solids)):
        raise GeometryFailure("invalid_split: operation must produce at least two valid solids", feature_id)
    return sorted(solids, key=lambda solid: tuple(round(value, 6) for side in ("min", "max")
                                                   for value in _bbox(solid)[side]) + (round(topology.volume(solid), 6),))


def _require_each_cut_profile_intersects(body: cq.Shape, cutter: cq.Compound, feature_id: str) -> None:
    for profile in cutter.Solids():
        volume = topology.volume(body.intersect(profile))
        if not math.isfinite(volume) or volume <= EPS:
            raise GeometryFailure("invalid_cut: every polygon must remove target material", feature_id)


def _sketch_plane_axes(plane: str):
    return {
        "XY": ((1, 0, 0), (0, 0, 1)),
        "XZ": ((1, 0, 0), (0, -1, 0)),
        "YZ": ((0, 1, 0), (1, 0, 0)),
    }.get(plane)


def _rotate_by_quaternion(vector, rotation):
    x, y, z, w = rotation
    vx, vy, vz = vector
    dot = x * vx + y * vy + z * vz
    norm = x * x + y * y + z * z
    cross = (y * vz - z * vy, z * vx - x * vz, x * vy - y * vx)
    return tuple(2 * dot * axis + (w * w - norm) * value + 2 * w * cross[index]
                 for index, (axis, value) in enumerate(zip((x, y, z), vector)))


def _datum_sketch_plane_frame(sketch: dict, datum: dict, design_version: int) -> dict:
    axes = _sketch_plane_axes(sketch["plane"])
    source = datum.get("topology_source")
    if (axes is None or datum.get("kind") != "plane"
            or (source is not None and source.get("design_version", design_version) > design_version)):
        raise GeometryFailure("invalid_sketch_datum: expected a valid plane datum", f"sketch:{sketch['sketch_id']}")
    pose = datum.get("pose", {})
    rotation = pose.get("rotation_xyzw", [0, 0, 0, 1])
    translation = pose.get("translation_mm", [0, 0, 0])
    if (len(rotation) != 4 or len(translation) != 3
            or not math.isclose(math.hypot(*rotation), 1, rel_tol=0, abs_tol=1e-8)):
        raise GeometryFailure("invalid_sketch_datum: plane pose is not a finite unit frame", f"sketch:{sketch['sketch_id']}")
    rotation_norm = math.hypot(*rotation)
    rotation = [value / rotation_norm for value in rotation]
    origin_offset = _rotate_by_quaternion(sketch.get("origin", [0, 0, 0]), rotation)
    return {
        "origin_mm": [translation[index] + origin_offset[index] for index in range(3)],
        "x_dir": list(_rotate_by_quaternion(axes[0], rotation)),
        "normal": list(_rotate_by_quaternion(axes[1], rotation)),
    }


def _datum_frame(datum: dict, expected_kind: str, design_version: int, feature_id: str):
    source = datum.get("topology_source")
    pose = datum.get("pose", {})
    rotation = pose.get("rotation_xyzw", [0, 0, 0, 1])
    translation = pose.get("translation_mm", [0, 0, 0])
    if (datum.get("kind") != expected_kind or datum.get("status") != "valid"
            or source is not None and source.get("design_version", design_version) > design_version
            or len(rotation) != 4 or len(translation) != 3
            or any(type(value) not in (int, float) or not math.isfinite(value) for value in (*rotation, *translation))
            or not math.isclose(math.hypot(*rotation), 1, rel_tol=0, abs_tol=1e-8)):
        raise GeometryFailure(f"invalid_datum: expected a current valid {expected_kind} datum", feature_id)
    x_axis = _rotate_by_quaternion((1, 0, 0), rotation)
    y_axis = _rotate_by_quaternion((0, 1, 0), rotation)
    z_axis = _rotate_by_quaternion((0, 0, 1), rotation)
    return cq.Vector(*translation), cq.Vector(*x_axis), cq.Vector(*y_axis), cq.Vector(*z_axis)


def _datum_cache_key(datum: dict | None):
    return None if datum is None else {key: datum.get(key) for key in ("datum_id", "kind", "pose", "status", "invalid_reason")}


def _derived_edge_point_geometry(shape, edge, point_role, endpoint_source_key=None):
    if point_role == "center":
        if edge.geomType() != "CIRCLE" or endpoint_source_key is not None:
            return "missing", None, "来源边不再是圆弧或圆"
        return "unique", cq.Vector(BRepAdaptor_Curve(edge.wrapped).Circle().Location()), None
    if point_role != "endpoint" or edge.IsClosed() or endpoint_source_key is None:
        return "missing", None, "闭合边的参数缝不是端点，端点必须有作者身份"
    status, vertex = topology.resolve(shape, "vertex", endpoint_source_key)
    if status != "unique":
        return status, None, "来源端点已消失或其作者身份不唯一"
    if vertex not in edge.Vertices():
        return "missing", None, "来源端点不再属于该边"
    return "unique", vertex.Center(), None


def _recover_datum(shape, definition_id, datum, project, step_sources):
    source = datum["topology_source"]
    key = source.get("source_key")
    result = {"definition_id": definition_id, "datum_id": datum["datum_id"], "source_key": key,
              "status": "untracked", "reason": "来源未包含可证明的语义身份", "pose": None, "fingerprint": None}
    if not key:
        return result
    kind = source.get("kind", "face")
    if kind not in ("face", "vertex", "edge") or datum["kind"] != ("plane" if kind == "face" else "point"):
        result.update(status="missing", reason="基准类型与几何来源不匹配")
        return result
    label = "面" if kind == "face" else "点" if kind == "vertex" else "边派生点"
    status, face = topology.resolve(shape, kind, key)
    instance = next((item for item in step_sources["instances"] if item["instance_id"] == source["part_id"]
                     and item["definition_id"] == definition_id), None)
    if instance is None:
        status = "missing"
    if status != "unique":
        result.update(status=status, reason=f"来源{label} {key} 已分裂或合并，无法唯一恢复" if status == "ambiguous"
                      else f"来源{label} {key} 已消失或其生成来源改变")
        return result
    if kind in ("vertex", "edge"):
        if kind == "edge":
            status, current_point, reason = _derived_edge_point_geometry(
                shape, face, source.get("point_role"), source.get("endpoint_source_key"))
            if status != "unique":
                result.update(status=status, reason=reason)
                return result
        else:
            current_point = face.Center()
        baseline = datum.setdefault("_source_point_recovery_base", deepcopy({
            "pose": datum["pose"], "source_point_mm": source.get("source_point_mm")}))
        point = _topology_point(current_point)
        pose = baseline["pose"]
        previous = baseline["source_point_mm"]
        if project.get("_initialize_datum_sources") or datum.get("_initialize_datum_source"):
            recovered_pose = deepcopy(pose)
        elif previous is None:
            result.update(status="missing", reason="来源点缺少可信局部位置，必须重新选择")
            return result
        else:
            recovered_pose = {"translation_mm": [origin + current - old for origin, current, old
                                                   in zip(pose["translation_mm"], point, previous)],
                              "rotation_xyzw": list(pose["rotation_xyzw"])}
        definition = step_sources["definitions"].get(definition_id, {})
        placed = (topology.moved(shape, step_sources["locations"][source["part_id"]]) if definition.get("import_id")
                  else _instance_shape(shape, instance))
        _, world_target = topology.resolve(placed, kind, key)
        signature = _edge_topology_signature if kind == "edge" else _vertex_topology_signature
        result.update(status="unique", reason=None, pose=recovered_pose, source_point_mm=point,
                      fingerprint=sha256(signature(world_target)[0].encode()).hexdigest())
        datum["pose"] = recovered_pose
        source["source_point_mm"] = point
        return result
    if face.geomType() != "PLANE":
        result.update(status="missing", reason=f"来源面 {key} 不再是平面")
        return result
    baseline = datum.setdefault("_source_plane_recovery_base", deepcopy({
        "pose": datum["pose"], "source_plane": source.get("source_plane")}))
    pose = baseline["pose"]
    normal = face.normalAt().normalized()
    offset = cq.Vector(topology.surface_properties(face).CentreOfMass()).dot(normal)
    origin = cq.Vector(*pose["translation_mm"])
    old_plane = baseline["source_plane"]
    reason = None
    if project.get("_initialize_datum_sources") or datum.get("_initialize_datum_source"):
        # Uploaded equations cannot move the authored datum while its real source is being established.
        delta = gp_Quaternion(0, 0, 0, 1)
    elif old_plane:
        delta = gp_Quaternion(cq.Vector(*old_plane["normal"]).wrapped, normal.wrapped)
        rotated = _rotate_by_quaternion(origin.toTuple(), [delta.X(), delta.Y(), delta.Z(), delta.W()])
        origin = cq.Vector(*rotated) + normal * (offset - old_plane["offset_mm"])
    else:
        # shortcut: legacy sources lack their attachment plane; reselect them to preserve arbitrary offset and tilt.
        old_normal = cq.Vector(*_rotate_by_quaternion((0, 0, 1), pose["rotation_xyzw"]))
        delta = gp_Quaternion(old_normal.wrapped, normal.wrapped)
        origin = origin + normal * (offset - origin.dot(normal))
        reason = "旧基准缺少来源平面方程，本次仅对齐来源面；请重新确认离面偏移和倾角"
    rotation = delta.Multiplied(gp_Quaternion(*pose["rotation_xyzw"]))
    recovered_pose = {"translation_mm": list(origin.toTuple()),
                      "rotation_xyzw": [rotation.X(), rotation.Y(), rotation.Z(), rotation.W()]}
    definition = step_sources["definitions"].get(definition_id, {})
    placed = (topology.moved(shape, step_sources["locations"][source["part_id"]]) if definition.get("import_id")
              else _instance_shape(shape, instance))
    _, world_face = topology.resolve(placed, "face", key)
    source_plane = {"normal": list(normal.toTuple()), "offset_mm": offset}
    result.update(status="unique", reason=reason, pose=recovered_pose, source_plane=source_plane,
                  fingerprint=sha256(_face_topology_signature(world_face)[0].encode()).hexdigest())
    datum["pose"] = recovered_pose
    source["source_plane"] = source_plane
    return result


def _plane_for_sketch(report: dict, origin) -> cq.Plane:
    frame = report.get("plane_frame")
    if frame is not None:
        return cq.Plane(origin=cq.Vector(*frame["origin_mm"]), xDir=cq.Vector(*frame["x_dir"]),
                        normal=cq.Vector(*frame["normal"]))
    axes = _sketch_plane_axes(report["plane"])
    if axes is None:
        raise GeometryFailure("invalid_sketch_plane: unsupported plane", f"sketch:{report.get('sketch_id', '')}")
    x_dir, normal = axes
    return cq.Plane(origin=cq.Vector(*origin), xDir=cq.Vector(*x_dir), normal=cq.Vector(*normal))


def _profile_wire(sketch_data, feature_id: str, *, closed=True) -> cq.Wire:
    report, wires, origin, raw = sketch_data[:4]
    if report["status"] in ("contradictory", "invalid_geometry"):
        raise GeometryFailure("invalid_sketch: the referenced sketch did not solve", feature_id)
    if len(wires) != 1 or (closed and not wires[0].IsClosed()):
        requirement = "exactly one closed" if closed else "exactly one"
        raise GeometryFailure(f"invalid_profile: operation requires {requirement} nonconstruction wire", feature_id)
    return wires[0].moved(_plane_for_sketch(report, origin).location)


def _authored_edges(sketch_data, *, face_profile=False):
    if len(sketch_data) > 4:
        construction = {entity["entity_id"] for entity in sketch_data[3]["entities"] if entity.get("construction")}
        candidates = {entity["entity_id"]: sketch_data[4][entity["entity_id"]] for entity in sketch_data[3]["entities"]
                      if entity["entity_id"] not in construction and entity["entity_id"] in sketch_data[4]}
        signatures = {_edge_topology_signature(edge)[0] for edge in candidates.values()}
        # shortcut: wire-based shared profiles and solver-only welds need exact solved-wire history.
        if (face_profile or len(signatures) == len(candidates)) and len(candidates) == len(sketch_data[1][0].Edges()):
            try:
                rebuilt, _ = topology._profile_wire(candidates, cq.Location(), copy_inputs=True)
            except ValueError:
                return None
            if rebuilt.IsClosed() == sketch_data[1][0].IsClosed():
                if len(signatures) != len(candidates):
                    try:
                        face, _ = topology._profile_face(candidates, cq.Location(), copy_inputs=True)
                        expected, _ = topology.precise_planar_ellipses(cq.Face.makeFromWires(sketch_data[1][0].copy()))
                        if (not face.isValid() or not expected.isValid() or topology.area(face.cut(expected)) > EPS
                                or topology.area(expected.cut(face)) > EPS):
                            return None
                    except topology.NativePropertiesError:
                        raise
                    except Exception:
                        return None
                return candidates
    return None


def _step_material_reference(shape):
    stream, writer = io.BytesIO(), STEPControl_Writer()
    Interface_Static.SetIVal_s("write.surfacecurve.mode", 1)
    Interface_Static.SetIVal_s("write.precision.mode", 0)
    Interface_Static.SetCVal_s("xstep.cascade.unit", "MM")
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    if writer.Transfer(shape.wrapped, STEPControl_AsIs) != IFSelect_RetDone or writer.WriteStream(stream) != IFSelect_RetDone:
        raise ValueError("sweep material STEP write failed")
    reader = STEPControl_Reader()
    stream.seek(0)
    if reader.ReadStream("sweep-material-mm", stream) != IFSelect_RetDone or reader.TransferRoots() != 1:
        raise ValueError("sweep material STEP read failed")
    return cq.Shape.cast(reader.OneShape())


def _sweep_material_reference(shape):
    # The original shared-profile sweep has duplicate membranes; STEP restores its actual material.
    return _valid(_step_material_reference(shape), "sweep-material")


def _same_loft_material(shape, reference):
    if abs(topology.volume(shape) - topology.volume(reference)) > 1e-8:
        return False
    for left, right in ((shape, reference), (reference, shape)):
        arguments, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
        arguments.Append(left.wrapped)
        tools.Append(right.wrapped)
        operation = BRepAlgoAPI_Cut()
        operation.SetArguments(arguments)
        operation.SetTools(tools)
        operation.SetNonDestructive(True)
        operation.Build()
        if not operation.IsDone() or topology.volume(cq.Shape.cast(operation.Shape())) > 1e-8:
            return False
    return True


def _sheet_flange(p: dict, blank: dict, feature_id: str, source_origin) -> cq.Solid:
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
    edges = {
        "OuterBend": cq.Edge.makeThreePointArc(p0, outer_mid, p1), "OuterWall": cq.Edge.makeLine(p1, p2),
        "Tip": cq.Edge.makeLine(p2, p3), "InnerWall": cq.Edge.makeLine(p3, p4),
        "InnerBend": cq.Edge.makeThreePointArc(p4, inner_mid, p5), "Root": cq.Edge.makeLine(p5, p0),
    }
    wire = cq.Wire.assembleEdges(list(edges.values()))
    face = cq.Face.makeFromWires(wire)
    if not face.isValid() or topology.area(face) <= EPS:
        raise GeometryFailure("invalid_flange_profile: bent sheet cross-section is not a closed face", feature_id)
    return _valid(topology.template_solid(edges, None, p["length"], source_origin,
                                         cq.Vector(*(value * p["length"] for value in axis))), feature_id)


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
    source_origin = [fid, kind, feature.get("created_at")]
    if kind == "sheet_blank":
        return _valid(topology.box(p["length"], p["width"], p["thickness"], source_origin), fid)
    if kind == "flange":
        return _sheet_flange(p, shell, fid, [source_origin, shell.get("_topology_origin")])
    if kind == "sheet_cutout":
        cutout_origin = [source_origin, shell["_topology_origin"], p["shape"]]
        height = shell["thickness"] + 2 * EPS
        if p["shape"] == "hole":
            radius = p["length"] / 2
            cutter = topology.cylinder_or_cone(radius, radius, height, cutout_origin)
        else:
            cutter = topology.template_solid(_rounded_profile(p["length"], p["width"], p["corner_radius"]),
                                             None, height, cutout_origin)
        return _valid(topology.translated(cutter, (p["x"], p["y"], -EPS)), fid)
    if kind == "stock":
        return _valid(topology.box(p["length"], p["width"], p["height"], source_origin), fid)
    if kind == "pocket":
        bounds = target_shape.BoundingBox() if target_shape is not None else None
        x = (bounds.xmin if bounds is not None else 0) + p["x"]
        y = (bounds.ymin if bounds is not None else 0) + p["y"]
        z = (bounds.zmax if bounds is not None else shell["height"]) - p["depth"]
        cutter = topology.template_solid(_rounded_profile(p["length"], p["width"], p["corner_radius"]),
                                         None, p["depth"] + EPS, [source_origin, shell["_topology_origin"]])
        return _valid(topology.translated(cutter, (x, y, z)), fid)
    if kind == "counterbore":
        bounds = target_shape.BoundingBox() if target_shape is not None else None
        x = (bounds.xmin if bounds is not None else 0) + p["x"]
        y = (bounds.ymin if bounds is not None else 0) + p["y"]
        top = bounds.zmax if bounds is not None else shell["height"]
        radius = p["hole_diameter"] / 2
        machining_origin = [source_origin, shell["_topology_origin"]]
        drill = topology.translated(topology.cylinder_or_cone(radius, radius, p["depth"] + EPS,
                                                             [*machining_origin, "drill"]),
                                    (x, y, top - p["depth"]))
        if p["counterbore_diameter"] > 0:
            counter_radius = p["counterbore_diameter"] / 2
            counter = topology.translated(topology.cylinder_or_cone(counter_radius, counter_radius,
                                                                    p["counterbore_depth"] + EPS,
                                                                    [*machining_origin, "counter"]),
                                          (x, y, top - p["counterbore_depth"]))
            drill = topology.boolean(drill, counter, "fuse", source_origin)
        return _valid(drill, fid)
    length, width, height = shell["length"], shell["width"], shell["height"]
    wall, floor = shell["wall_thickness"], shell["floor_thickness"]
    if kind == "shell":
        if 2 * wall >= min(length, width) or floor >= height:
            raise GeometryFailure("empty_cavity: wall/floor thickness consumes the enclosure", fid)
        if p["corner_radius"] >= min(length, width) / 2:
            raise GeometryFailure("invalid_radius: corner radius must be less than half the shortest side", fid)
        angle = p["draft_angle"]
        slope = _shell_draft_slope(p)
        outer_inset = height * slope
        inner_inset = (height - floor) * slope
        if min(length - 2 * outer_inset, width - 2 * outer_inset,
               length - 2 * wall - 2 * inner_inset, width - 2 * wall - 2 * inner_inset) <= EPS:
            raise GeometryFailure("draft_angle_consumes_profile: drafted sides collapse before the bottom", fid)
        if angle > EPS and (0 < p["corner_radius"] <= outer_inset + EPS
                            or 0 < p["corner_radius"] - wall <= inner_inset + EPS):
            raise GeometryFailure("draft_angle_consumes_corner_radius: outer or cavity corner disappears before the bottom", fid)
        outer_bottom = _rounded_profile(length - 2 * outer_inset, width - 2 * outer_inset,
                                         max(p["corner_radius"] - outer_inset, 0), 0, outer_inset, outer_inset)
        outer_top = (_rounded_profile(length, width, p["corner_radius"], height)
                     if angle > EPS else None)
        outer = topology.template_solid(outer_bottom, outer_top, height, [source_origin, "outer"])
        inner_height = height - floor + (EPS if angle <= EPS else 0)
        inner_bottom = _rounded_profile(length - 2 * wall - 2 * inner_inset,
                                         width - 2 * wall - 2 * inner_inset,
                                         max(p["corner_radius"] - wall - inner_inset, 0),
                                         floor, wall + inner_inset, wall + inner_inset)
        inner_top = (_rounded_profile(length - 2 * wall, width - 2 * wall,
                                       max(p["corner_radius"] - wall, 0), height, wall, wall)
                     if angle > EPS else None)
        inner = topology.template_solid(inner_bottom, inner_top, inner_height, [source_origin, "cavity"])
        return _valid(topology.boolean(outer, inner, "cut", source_origin), fid)
    if kind == "lid":
        lid_origin = [source_origin, shell.get("_topology_origin")]
        thickness, angle = p["thickness"], shell["draft_angle"]
        lid_length, lid_width = length, width
        lid_radius = shell["corner_radius"]
        body = _drafted_rounded_box(lid_length, lid_width, thickness, lid_radius, angle, fid, lid_origin)
        shrink = thickness * _shell_draft_slope(shell)
        holes = []
        bores = []
        if ((p["seal_groove_width"] == 0) != (p["seal_groove_depth"] == 0)
                or p["seal_groove_depth"] >= thickness):
            raise GeometryFailure("invalid_seal_groove: width and depth must be enabled together below lid thickness", fid)
        for boss_feature in bosses:
            boss = boss_feature["parameters"]
            bore_origin = [lid_origin, "bore", [boss_feature["feature_id"], "boss", boss_feature.get("created_at")]]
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
            local_x, local_y = boss["x"], boss["y"]
            if (not _circle_fits_rounded_rect(local_x, local_y, bottom_radius, lid_length, lid_width, lid_radius)
                    or not _circle_fits_rounded_rect(local_x - shrink, local_y - shrink, hole_radius,
                                                     lid_length - 2 * shrink, lid_width - 2 * shrink,
                                                     max(lid_radius - shrink, 0))):
                raise GeometryFailure("invalid_lid_hole: screw clearance hole does not fit the drafted lid", fid)
            if any(math.hypot(boss["x"] - x, boss["y"] - y) < hole_radius + other_radius - EPS for x, y, other_radius in holes):
                raise GeometryFailure("overlapping_lid_holes: screw clearance holes overlap", fid)
            bore = topology.translated(topology.cylinder_or_cone(hole_radius if shrink <= EPS else bottom_radius,
                                                                 hole_radius, thickness, bore_origin),
                                        (local_x, local_y, 0))
            body = topology.boolean(body, bore, "cut", bore_origin)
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
            groove_origin = [lid_origin, "groove"]
            groove = topology.template_ring(_rounded_profile(outer_length, outer_width, outer_radius, 0, inset, inset),
                                             _rounded_profile(inner_length, inner_width, inner_radius, 0,
                                                              inset + groove_width, inset + groove_width),
                                             p["seal_groove_depth"], groove_origin)
            if not face.isValid() or topology.area(face) <= EPS or not groove.isValid():
                raise GeometryFailure("invalid_seal_groove: groove profile is not a valid closed ring", fid)
            if any(topology.volume(groove.intersect(bore)) > EPS for bore in bores):
                raise GeometryFailure("invalid_seal_groove: groove intersects a screw hole", fid)
            body = topology.boolean(body, groove, "cut", groove_origin)
            if not body.isValid() or topology.volume(body) <= EPS:
                raise GeometryFailure("invalid_seal_groove: groove breaks through or disconnects the lid", fid)
        groove_shape = groove if p["seal_groove_width"] > 0 else None
        snap_clips = []
        for locator in locators:
            locator_id, lp = locator["feature_id"], locator["parameters"]
            pin_origin = [lid_origin, "pin", [locator_id, "locator", locator.get("created_at")]]
            pin = topology.translated(_locator_pin(lp, shell, p, locator_id, pin_origin),
                                      (0, 0, -height - p["gap"]))
            if any(topology.volume(pin.intersect(bore)) > EPS for bore in bores):
                raise GeometryFailure("locator_pin_interference: locating pin conflicts with the screw pattern", locator_id)
            if groove_shape is not None and topology.volume(groove_shape.intersect(pin)) > EPS:
                raise GeometryFailure("locator_pin_interference: seal groove removes locating pin support", locator_id)
            body = topology.boolean(body, pin, "fuse", pin_origin)
            if not body.isValid() or len(body.Solids()) != 1:
                raise GeometryFailure("locator_pin_disconnected: locating pin must join the lid", locator_id)
        for snap in snaps:
            snap_id = snap["feature_id"]
            clip = topology.translated(snap["clip"], (0, 0, -height - p["gap"]))
            if groove_shape is not None and topology.volume(groove_shape.intersect(clip)) > EPS:
                raise GeometryFailure("snap_fit_interference: seal groove removes snap clip support", snap_id)
            if any(topology.volume(clip.intersect(previous)) > EPS for previous in snap_clips):
                raise GeometryFailure("snap_fit_overlap: lid clips must remain separate", snap_id)
            body = topology.boolean(body, clip, "fuse", snap["source_origin"])
            if not body.isValid() or len(body.Solids()) != 1:
                raise GeometryFailure("snap_fit_disconnected: clip must join the lid", snap_id)
            snap_clips.append(clip)
        return _valid(topology.translated(topology.clean(body), (0, 0, height + p["gap"])), fid)
    if kind == "component":
        return _valid(cq.Solid.makeBox(p["length"], p["width"], p["height"], cq.Vector(p["x"], p["y"], p["z"])), fid)
    if kind == "sweep":
        profile, path = sketches.get(p["profile_sketch_id"]), sketches.get(p["path_sketch_id"])
        if profile is None or path is None:
            raise GeometryFailure("missing_sketch: sweep profile or path does not exist", fid)
        profile_wire = _profile_wire(profile, fid)
        path_wire = _profile_wire(path, fid, closed=False)
        path_entities = [entity for entity in path[3]["entities"] if not entity.get("construction")]
        # shortcut: welded sweep sources cover shared-arc and near-Z Circle sections; extend after CAD/STEP acceptance.
        if (len(path) > 4 and path[0]["plane"] == "XZ" and not path_wire.IsClosed()
                and len(path_entities) == 2 and all(entity["type"] == "line" for entity in path_entities)):
            path_authors = {entity["entity_id"]: path[4][entity["entity_id"]] for entity in path_entities
                            if entity["entity_id"] in path[4]}
            requires_weld = len(path_authors) != 2
            if not requires_weld:
                try:
                    topology._profile_wire(path_authors, cq.Location(), copy_inputs=True)
                except ValueError:
                    requires_weld = True
            if requires_weld:
                legacy = _valid(cq.Solid.sweep(profile_wire.copy(), [], path_wire.copy(), True, False), fid)
                profile_entities = [entity for entity in profile[3]["entities"] if not entity.get("construction")]
                profile_types = Counter(entity["type"] for entity in profile_entities)
                circle_profile = profile_types == {"circle": 1}
                if (len(path_authors) == 2 and len(profile) > 4 and profile[0]["plane"] == "XY"
                        and profile[0].get("plane_frame") is None and path[0].get("plane_frame") is None
                        and profile_types in ({"line": 3, "arc": 3}, {"circle": 1})
                        and all(entity["entity_id"] in profile[4] for entity in profile_entities)):
                    profile_authors = {entity["entity_id"]: profile[4][entity["entity_id"]] for entity in profile_entities}
                    generation = [feature.get("created_at"), profile[3].get("created_at"), path[3].get("created_at")]
                    if not all(isinstance(value, str) and value for value in generation):
                        return legacy
                    try:
                        if circle_profile:
                            first, second = (path_authors[entity["entity_id"]] for entity in path_entities)
                            start, joint = first.startPoint(), first.endPoint()
                            gap, end = second.startPoint(), second.endPoint()
                            if not (start.x == joint.x == end.x == start.y == 0
                                    and start.z == joint.z == gap.z == end.z == 0
                                    and gap.y == joint.y and 0 < joint.y < end.y and abs(gap.x) <= EPS):
                                return legacy
                        if len({_edge_topology_signature(edge)[0] for edge in profile_authors.values()}) != (1 if circle_profile else 5):
                            return legacy
                        if _authored_edges(profile, face_profile=True) is None:
                            return legacy
                        face, actual = topology._profile_face(profile_authors, cq.Location(), copy_inputs=True)
                        if face.innerWires() or Counter(edge.geomType() for item in actual.values() for edge in item.Edges()) != (
                                {"CIRCLE": 1} if circle_profile else {"LINE": 3, "CIRCLE": 1}):
                            return legacy
                        reference = _sweep_material_reference(legacy)
                        candidate = _valid(topology.sweep(
                            profile_authors, _plane_for_sketch(profile[0], profile[2]).location,
                            path_authors, _plane_for_sketch(path[0], path[2]).location,
                            fid, p["profile_sketch_id"], p["path_sketch_id"], generation if any(generation) else None,
                            solver_path_wire=path[1][0]), fid)
                        if (topology.volume(candidate.cut(reference)) <= EPS and topology.volume(reference.cut(candidate)) <= EPS
                                and (not circle_profile or abs(topology.volume(candidate) - topology.volume(legacy)) <= EPS)):
                            return candidate
                    except Exception as exc:
                        if isinstance(exc, topology.NativePropertiesError) or isinstance(exc.__cause__, topology.NativePropertiesError):
                            raise
                        pass
                return legacy
        profile_edges, path_edges = _authored_edges(profile, face_profile=True), _authored_edges(path)
        # shortcut: sweep inner loops need a material-preserving builder before authored tracing.
        if profile_edges is not None and topology._profile_face(profile_edges, cq.Location())[0].innerWires():
            profile_edges = None
        if profile_edges is not None and path_edges is not None:
            generation = [feature.get("created_at"), profile[3].get("created_at"), path[3].get("created_at")]
            return _valid(topology.sweep(profile_edges, _plane_for_sketch(profile[0], profile[2]).location,
                                        path_edges, _plane_for_sketch(path[0], path[2]).location,
                                        fid, p["profile_sketch_id"], p["path_sketch_id"],
                                        generation if any(generation) else None), fid)
        return _valid(cq.Solid.sweep(profile_wire, [], path_wire, True, False), fid)
    if kind == "loft":
        sections = [sketches.get(sketch_id) for sketch_id in p["section_sketch_ids"]]
        if any(section is None for section in sections):
            raise GeometryFailure("missing_sketch: one or more loft sections do not exist", fid)
        wires = [_profile_wire(section, fid) for section in sections]
        entities = [[entity for entity in section[3]["entities"] if not entity.get("construction")]
                    for section in sections]
        # shortcut: welded loft sources cover four-LINE sections; other profiles need independent history/material acceptance.
        if (len(sections) >= 2 and all(len(section) > 4 for section in sections)
                and all(len(profile) == 4 and all(entity["type"] == "line" for entity in profile)
                        for profile in entities)):
            authors, requires_weld = [], []
            for section, profile in zip(sections, entities):
                edges = {entity["entity_id"]: section[4][entity["entity_id"]] for entity in profile
                         if entity["entity_id"] in section[4]}
                authors.append(edges)
                if len(edges) != 4:
                    requires_weld.append(True)
                    continue
                try:
                    rebuilt, _ = topology._profile_wire(edges, cq.Location(), copy_inputs=True)
                    requires_weld.append(not rebuilt.IsClosed())
                except ValueError:
                    requires_weld.append(True)
            if any(requires_weld):
                legacy = _valid(cq.Solid.makeLoft([wire.copy() for wire in wires], p["ruled"]), fid)
                finite_loft = len(sections) in (3, 4) and step_export.native_history_available()
                if (len(sections) == 2 or finite_loft) and all(requires_weld) and all(len(edges) == 4 for edges in authors):
                    generation = [feature.get("created_at"), *[section[3].get("created_at") for section in sections]]
                    try:
                        welded = _valid(topology.loft(
                            authors, [_plane_for_sketch(section[0], section[2]).location for section in sections],
                            fid, p["section_sketch_ids"], p["ruled"], generation if any(generation) else None,
                            solver_wires=[section[1][0] for section in sections], welded_profiles=[True] * len(sections)), fid)
                        if finite_loft:
                            step_export.native_plan(welded)
                            if _same_loft_material(welded, legacy):
                                welded._requires_finite_loft_step = True
                                return welded
                        elif (topology.volume(welded.cut(legacy)) <= EPS and topology.volume(legacy.cut(welded)) <= EPS
                                and abs(topology.volume(welded) - topology.volume(legacy)) <= EPS):
                            return welded
                    except Exception as exc:
                        if isinstance(exc, topology.NativePropertiesError) or isinstance(exc.__cause__, topology.NativePropertiesError):
                            raise
                        pass
                return legacy
        section_edges = [_authored_edges(section) for section in sections]
        shared_profiles = [edges is None for edges in section_edges]
        section_edges = [edges if edges is not None else _authored_edges(section, face_profile=True)
                         for edges, section in zip(section_edges, sections)]
        if all(edges is not None for edges in section_edges):
            generation = [feature.get("created_at"), *[section[3].get("created_at") for section in sections]]
            try:
                shape = topology.loft(section_edges, [_plane_for_sketch(section[0], section[2]).location
                                                      for section in sections], fid, p["section_sketch_ids"], p["ruled"],
                                      generation if any(generation) else None, shared_profiles=shared_profiles,
                                      solver_wires=[section[1][0] for section in sections])
            except topology.NativePropertiesError:
                raise
            except ValueError:
                if not any(shared_profiles):
                    raise
            else:
                return _valid(shape, fid)
        fallback = _valid(cq.Solid.makeLoft(wires, p["ruled"]), fid)
        if any(shared_profiles):
            from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
            if not BRepAlgoAPI_Check(fallback.wrapped, False, True).IsValid():
                raise GeometryFailure("invalid_solid: shared loft fallback has self-intersections", fid)
        return fallback
    if kind in ("extrude", "cut", "hole", "revolve"):
        item = sketches.get(p["sketch_id"])
        if item is None:
            raise GeometryFailure("missing_sketch: the referenced sketch does not exist", fid)
        profile_entities = [entity for entity in item[3]["entities"] if not entity.get("construction")]
        if kind == "hole" and (len(profile_entities) != 1 or profile_entities[0].get("type") != "circle"):
            raise GeometryFailure("invalid_hole: a hole requires one complete circle", fid)
        if kind in ("extrude", "cut") and len(item[1]) > 1:
            # shortcut: multiwire prisms support disjoint line/circular profiles without authored sources; extend after curve/history acceptance.
            profile_types = {entity.get("type") for entity in profile_entities}
            if (item[0]["plane"] not in ("XY", "XZ", "YZ") or not profile_entities
                    or not profile_types <= {"line", "arc", "circle"}
                    or item[0]["closed_wire_count"] != len(item[1])):
                raise GeometryFailure(f"invalid_profile: multiple {kind} wires require closed XY/XZ/YZ lines, arcs or circles", fid)
            plane = _plane_for_sketch(item[0], item[2])
            wires = [wire.moved(plane.location) for wire in item[1]]
            try:
                faces = [cq.Face.makeFromWires(wire) for wire in wires]
                if any(not face.isValid() or topology.area(face) <= EPS for face in faces):
                    raise ValueError("profile does not enclose a finite area")
                if any(topology.area(faces[index].intersect(faces[other])) > EPS
                       for index in range(len(faces)) for other in range(index + 1, len(faces))):
                    raise ValueError(f"multiple {kind} polygons must be disjoint and cannot nest")
            except Exception as exc:
                if isinstance(exc, GeometryFailure):
                    raise
                raise GeometryFailure(f"invalid_profile: {exc}", fid) from exc
            distance = -p["length"] if p["reverse"] else p["length"]
            solids = [_valid(cq.Solid.extrudeLinear(wire, [], plane.zDir * distance), fid)
                       for wire in wires]
            return _valid(cq.Compound.makeCompound(solids), fid, solids=len(solids))
        world_wire = _profile_wire(item, fid)
        plane = _plane_for_sketch(item[0], item[2])
        profile_edges = None
        try:
            face, _ = topology.precise_planar_ellipses(cq.Face.makeFromWires(world_wire.copy()))
            if not face.isValid():
                profile_edges = _authored_edges(item, face_profile=True)
                if profile_edges is None:
                    raise ValueError("profile has no proven repair authors")
                repaired, actual = topology._profile_face(profile_edges, plane.location)
                if (not repaired.isValid() or repaired.innerWires()
                        or not any(len(descendant.Edges()) > 1 for descendant in actual.values())):
                    raise ValueError("profile has no valid native multisegment repair")
                reference = _step_material_reference(face)
                if (not reference.isValid() or reference.Solids() or not reference.Faces()
                        or any(member.geomType() != "PLANE" for member in reference.Faces())):
                    raise ValueError("profile has no valid planar STEP material reference")
                removed, added = repaired.cut(reference), reference.cut(repaired)
                if (not removed.isValid() or not added.isValid()
                        or abs(topology.area(repaired) - topology.area(reference)) > EPS
                        or topology.area(removed) > EPS or topology.area(added) > EPS):
                    raise ValueError("profile repair changes STEP material")
                face = repaired
            if not face.isValid() or topology.area(face) <= EPS:
                raise ValueError("profile does not enclose a finite area")
        except Exception as exc:
            raise GeometryFailure(f"invalid_profile: {exc}", fid) from exc
        generation = [feature.get("created_at"), item[3].get("created_at")]
        if (kind in ("extrude", "cut") and len(item) > 4 and len(profile_entities) == 4
                and all(entity["type"] == "line" for entity in profile_entities)
                and all(entity["entity_id"] in item[4] for entity in profile_entities)):
            authors = {entity["entity_id"]: item[4][entity["entity_id"]] for entity in profile_entities}
            try:
                rebuilt, _ = topology._profile_wire(authors, cq.Location(), copy_inputs=True)
                requires_weld = not rebuilt.IsClosed()
            except ValueError:
                requires_weld = True
            if requires_weld:
                distance = -p["length"] if p["reverse"] else p["length"]
                legacy = _valid(cq.Solid.extrudeLinear(world_wire, [], plane.zDir * distance), fid)
                try:
                    welded = _valid(topology.prism(authors, plane.location, plane.zDir * distance, fid, p["sketch_id"],
                                                    generation if any(generation) else None, solver_wire=item[1][0]), fid)
                    if topology.volume(welded.cut(legacy)) <= EPS and topology.volume(legacy.cut(welded)) <= EPS:
                        return welded
                except Exception as exc:
                    if isinstance(exc, topology.NativePropertiesError) or isinstance(exc.__cause__, topology.NativePropertiesError):
                        raise
                    pass
                # Unknown construction history keeps the original valid solver material without sources.
                return legacy
        if profile_edges is None:
            profile_edges = _authored_edges(item, face_profile=True)
        if kind == "revolve":
            if p["axis"] == "x":
                local_start, local_end = (0, p["axis_position"]), (1, p["axis_position"])
            else:
                local_start, local_end = (p["axis_position"], 0), (p["axis_position"], 1)
            axis_start, axis_end = plane.toWorldCoords(local_start), plane.toWorldCoords(local_end)
            if profile_edges is not None:
                return _valid(topology.revolve(profile_edges, plane.location, axis_start, axis_end,
                                              p["angle_degrees"], fid, p["sketch_id"],
                                              generation if any(generation) else None), fid)
            return _valid(cq.Solid.revolve(world_wire, [], p["angle_degrees"], axis_start, axis_end), fid)
        distance = -p["length"] if p["reverse"] else p["length"]
        if profile_edges is not None:
            return _valid(topology.prism(profile_edges, plane.location, plane.zDir * distance, fid, p["sketch_id"],
                                        generation if any(generation) else None), fid)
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
        boss_origin = [source_origin, shell.get("_topology_origin")]
        outer = topology.cylinder_or_cone(r, r if taper <= EPS else outer_top, p["height"], [boss_origin, "outer"])
        bore = topology.cylinder_or_cone(inner_bottom, inner_bottom if taper <= EPS else inner_top,
                                        p["height"], [boss_origin, "bore"])
        body = topology.boolean(outer, bore, "cut", boss_origin)
        return _valid(topology.translated(body, (p["x"], p["y"], floor)), fid)
    if kind == "rib":
        dx, dy = (p["length"], p["thickness"]) if p["axis"] == "x" else (p["thickness"], p["length"])
        if p["x"] < wall or p["y"] < wall or p["x"] + dx > length - wall or p["y"] + dy > width - wall or floor + p["height"] > height:
            raise GeometryFailure("invalid_rib: rib must remain inside the cavity", fid)
        body = _drafted_rounded_box(dx, dy, p["height"], 0, shell["draft_angle"], fid,
                                    [source_origin, shell.get("_topology_origin")])
        return _valid(topology.translated(body, (p["x"], p["y"], floor)), fid)
    if p["x"] < 0 or p["x"] + p["width"] > length or p["z"] < floor or p["z"] + p["height"] > height:
        raise GeometryFailure("invalid_opening: opening must lie on the selected wall above the floor", fid)
    draft = _shell_draft_slope(shell)
    if p["side"] == "front":
        bottom, top = wall + (height - p["z"]) * draft + EPS, wall + (height - p["z"] - p["height"]) * draft + EPS
        points = ((-EPS, p["z"]), (bottom, p["z"]), (top, p["z"] + p["height"]),
                  (-EPS, p["z"] + p["height"]))
    else:
        bottom = width - wall - (height - p["z"]) * draft - EPS
        top = width - wall - (height - p["z"] - p["height"]) * draft - EPS
        points = ((bottom, p["z"]), (width + EPS, p["z"]),
                  (width + EPS, p["z"] + p["height"]), (top, p["z"] + p["height"]))
    roles = ("Lower", "Inner", "Upper", "Outer") if p["side"] == "front" else ("Lower", "Outer", "Upper", "Inner")
    edges = {role: cq.Edge.makeLine(cq.Vector(0, *start), cq.Vector(0, *end))
             for role, start, end in zip(roles, points, points[1:] + points[:1])}
    cutter = topology.template_solid(edges, None, p["width"], [source_origin, shell.get("_topology_origin")],
                                     cq.Vector(p["width"], 0, 0))
    return _valid(topology.translated(cutter, (p["x"], 0, 0)), fid)


def _bbox(shape: cq.Shape) -> dict:
    # BoundingBox() can include mesh deflection, so measure analytic geometry for version/export checks.
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape.wrapped, box, False, False)
    values = box.Get()
    return {"min": list(values[:3]), "max": list(values[3:])}


def _channel_port_openings(channel, boundary, final_body):
    bounds = _bbox(boundary)
    ray_length = math.sqrt(sum((bounds["max"][axis] - bounds["min"][axis]) ** 2 for axis in range(3))) + 10
    openings = []
    for boundary_face in boundary.Faces():
        try:
            patches = channel.intersect(boundary_face)
            normal = boundary_face.normalAt().toTuple()
        except Exception:
            continue
        for patch in patches.Faces():
            properties = topology.surface_properties(patch)
            if properties.Mass() <= EPS:
                continue
            center = properties.CentreOfMass().Coord()
            plus = cq.Vector(*(center[axis] + normal[axis] * 0.02 for axis in range(3)))
            minus = cq.Vector(*(center[axis] - normal[axis] * 0.02 for axis in range(3)))
            try:
                plus_inside, minus_inside = boundary.isInside(plus, 1e-5), boundary.isInside(minus, 1e-5)
            except Exception:
                continue
            if plus_inside == minus_inside:
                continue
            outward = normal if not plus_inside else tuple(-value for value in normal)
            ray = cq.Solid.makeCylinder(0.005, ray_length,
                                        cq.Vector(*(center[axis] + outward[axis] * 0.02 for axis in range(3))),
                                        cq.Vector(*outward))
            try:
                if topology.volume(final_body.intersect(ray)) > EPS:
                    continue
            except topology.NativePropertiesError:
                raise
            except Exception:
                continue
            circular_edges = []
            for edge in patch.Edges():
                if edge.geomType() != "CIRCLE":
                    continue
                try:
                    circle = edge._geomAdaptor().Circle()
                    if math.isclose(edge.Length(), 2 * math.pi * circle.Radius(), rel_tol=1e-6, abs_tol=1e-5):
                        location = circle.Location()
                        circular_edges.append((circle.Radius(), (location.X(), location.Y(), location.Z())))
                except Exception:
                    continue
            opening_center = max(circular_edges, key=lambda item: item[0])[1] if circular_edges else center
            diameter = 2 * max((item[0] for item in circular_edges), default=0) or None
            touching_axes, all_axes = [], []
            for solid in channel.Solids():
                try:
                    if topology.area(solid.intersect(boundary_face)) <= EPS:
                        continue
                except topology.NativePropertiesError:
                    raise
                except Exception:
                    continue
                for face in solid.Faces():
                    if face.geomType() != "CYLINDER":
                        continue
                    try:
                        cylinder = face._geomAdaptor().Cylinder()
                        direction = cylinder.Axis().Direction()
                        axis = (direction.X(), direction.Y(), direction.Z())
                        location = cylinder.Axis().Location()
                        axis_location = (location.X(), location.Y(), location.Z())
                        alignment = abs(sum(axis[index] * outward[index] for index in range(3)))
                        relative = tuple(opening_center[index] - axis_location[index] for index in range(3))
                        radial_squared = (sum(relative[index] ** 2 for index in range(3))
                                          - sum(relative[index] * axis[index] for index in range(3)) ** 2)
                        radial_distance = math.sqrt(max(0.0, radial_squared))
                        if alignment < 1 - 1e-6 or radial_distance > 0.05:
                            continue
                        projections = [sum((vertex.Center().toTuple()[index] - axis_location[index]) * axis[index]
                                           for index in range(3)) for vertex in face.Vertices()]
                        if len(projections) < 2:
                            continue
                        plane_position = sum(relative[index] * axis[index] for index in range(3))
                        low, high = min(projections), max(projections)
                        radius, length = cylinder.Radius(), abs(high - low)
                        all_axes.append(radius)
                        if min(abs(plane_position - low), abs(plane_position - high)) <= 0.05:
                            touching_axes.append((radius, length))
                    except Exception:
                        continue
            bore_diameter = min((radius * 2 for radius in all_axes), default=None)
            seat_diameter = max((radius * 2 for radius, _ in touching_axes), default=None)
            seat_length = max((length for radius, length in touching_axes
                               if seat_diameter is not None and math.isclose(radius * 2, seat_diameter,
                                                                            rel_tol=1e-6, abs_tol=1e-4)), default=None)
            candidate = {"center_mm": list(opening_center), "outward_normal": list(outward),
                         "opening_diameter_mm": diameter, "bore_diameter_mm": bore_diameter,
                         "seat_diameter_mm": seat_diameter, "seat_length_mm": seat_length}
            if not any(math.dist(candidate["center_mm"], item["center_mm"]) <= 0.05
                       and sum(a * b for a, b in zip(candidate["outward_normal"], item["outward_normal"])) >= 1 - 1e-5
                       for item in openings):
                openings.append(candidate)
    return openings if len(openings) <= 100 else None


# shortcut: six-decimal geometric signatures are revision-local; keep duplicate signatures unselectable and upgrade to canonical OCCT subshape serialization before cross-revision rebinding.
def _topology_coordinates(values) -> list[float]:
    return [0.0 if abs(value) < 5e-7 else round(float(value), 6) for value in values]


def _topology_signature_coordinates(values) -> list[float]:
    coordinates = _topology_coordinates(values)
    for index, value in enumerate(values):
        value = float(value)
        scaled = value * 1_000_000
        if not math.isfinite(scaled):
            continue
        envelope = math.ulp(value) * 1_000_000 + math.ulp(scaled) / 2
        if envelope < 0.5:
            half_bin = math.floor(scaled) + 0.5
            # STEP can differ by one ULP at a six-decimal tie; actual Datum coordinates keep their policy.
            if abs(scaled - half_bin) <= envelope:
                coordinates[index] = round(half_bin) / 1_000_000 or 0.0
    return coordinates


def _topology_point(point) -> list[float]:
    return _topology_coordinates(point.toTuple())


def _edge_topology_signature(edge) -> tuple[str, dict]:
    length = float(edge.Length())
    try:
        # CadQuery's length mode expects a fraction of the edge's arc length.
        samples = [_topology_signature_coordinates(edge.positionAt(ratio, mode="length").toTuple())
                   for ratio in (0, 0.25, 0.5, 0.75, 1)]
    except Exception:
        point = _topology_signature_coordinates(edge.Center().toTuple())
        samples = [point, point, point, point, point]
    canonical = min(samples, list(reversed(samples)))
    bounds = _bbox(edge)
    descriptor = {
        "geometry_type": edge.geomType(), "length_mm": _topology_signature_coordinates([length])[0],
        "points": canonical,
        "bbox": {key: _topology_signature_coordinates(value) for key, value in bounds.items()},
    }
    signature = json.dumps(descriptor, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return signature, descriptor


def _face_topology_signature(face) -> tuple[str, dict]:
    bounds = _bbox(face)
    properties = topology.surface_properties(face)
    try:
        normal = _topology_point(face.normalAt())
    except Exception:
        normal = None
    descriptor = {
        "geometry_type": face.geomType(), "area_mm2": round(float(properties.Mass()), 6),
        "point_mm": _topology_point(cq.Vector(properties.CentreOfMass())), "normal": normal,
        "bbox": {key: _topology_signature_coordinates(values) for key, values in bounds.items()},
        "edges": sorted(_edge_topology_signature(edge)[0] for edge in face.Edges()),
    }
    signature = json.dumps(descriptor, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return signature, descriptor


def _vertex_topology_signature(vertex) -> tuple[str, dict]:
    descriptor = {"geometry_type": "VERTEX", "point_mm": _topology_point(vertex.Center())}
    return json.dumps(descriptor, sort_keys=True, separators=(",", ":"), allow_nan=False), descriptor


def _selected_topology(shape, kind, parameters, feature_id):
    key = parameters.get(f"{kind}_source_key")
    if key:
        status, selected = topology.resolve(shape, kind, key)
        if status != "unique":
            raise GeometryFailure(f"{status}_{kind}_reference: selected B-rep {kind} source cannot be restored uniquely", feature_id)
        return selected
    signature = _face_topology_signature if kind == "face" else _edge_topology_signature
    matches = [item for item in (shape.Faces() if kind == "face" else shape.Edges())
               if sha256(signature(item)[0].encode()).hexdigest() == parameters[f"{kind}_fingerprint"]]
    if len(matches) != 1:
        raise GeometryFailure(f"stale_{kind}_reference: selected B-rep {kind} cannot be restored uniquely", feature_id)
    return matches[0]


def _import_topology(shape, imported_file, node_id):
    # A fingerprint names topology only inside this checksum-verified immutable STEP source.
    sources = {}
    for kind, members, signature in (("face", shape.Faces(), _face_topology_signature),
                                     ("edge", shape.Edges(), _edge_topology_signature),
                                     ("vertex", shape.Vertices(), _vertex_topology_signature)):
        for item in members:
            key = topology.source_key("step", imported_file["sha256"], imported_file["import_id"],
                                      imported_file.get("assumed_unit", "MM"), node_id, kind, signature(item)[0])
            sources[item] = ({key}, False)
    return topology.attach(shape, sources)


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
            keys = sorted(set(edge_reference[signature]["source_keys"]) | set(topology.describe(shape, edge)["source_keys"]))
            edge_reference[signature].update(source_keys=keys, source_status="ambiguous" if keys else "untracked")
            continue
        try:
            point = _topology_point(edge.positionAt(0.5, mode="length"))
        except Exception:
            point = _topology_point(edge.Center())
        edge_reference[signature] = {
            "reference_id": edge_ids[signature], "fingerprint": edge_fingerprints[signature],
            "design_version": design_version, "kind": "edge",
            "geometry_type": descriptor["geometry_type"],
            "point_mm": point,
            "normal": None, "area_mm2": None, "length_mm": descriptor["length_mm"],
            "selectable": edge_counts[signature] == 1,
            **topology.describe(shape, edge),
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
    for face, signature, descriptor in face_records:
        if signature in face_reference:
            keys = sorted(set(face_reference[signature]["source_keys"]) | set(topology.describe(shape, face)["source_keys"]))
            face_reference[signature].update(source_keys=keys, source_status="ambiguous" if keys else "untracked")
            continue
        face_reference.setdefault(signature, {
            "reference_id": face_ids[signature], "fingerprint": face_fingerprints[signature],
            "design_version": design_version, "kind": "face",
            "geometry_type": descriptor["geometry_type"],
            "point_mm": descriptor["point_mm"], "normal": descriptor["normal"],
            "area_mm2": descriptor["area_mm2"], "length_mm": None,
            "selectable": face_counts[signature] == 1,
            **topology.describe(shape, face),
        })

    vertex_records = [(vertex, *_vertex_topology_signature(vertex)) for vertex in shape.Vertices()]
    vertex_counts = Counter(signature for _, signature, _ in vertex_records)
    vertex_reference = {}
    for vertex, signature, descriptor in vertex_records:
        if signature in vertex_reference:
            keys = sorted(set(vertex_reference[signature]["source_keys"]) | set(topology.describe(shape, vertex)["source_keys"]))
            vertex_reference[signature].update(source_keys=keys, source_status="ambiguous" if keys else "untracked")
            continue
        fingerprint = sha256(signature.encode()).hexdigest()
        vertex_reference[signature] = {
            "reference_id": brep_reference_id(design_version, fid, "vertex", fingerprint), "fingerprint": fingerprint,
            "design_version": design_version, "kind": "vertex", **descriptor,
            "normal": None, "area_mm2": None, "length_mm": None,
            "selectable": vertex_counts[signature] == 1, **topology.describe(shape, vertex),
        }

    for edge, signature, _, _ in edge_records:
        reference = edge_reference[signature]
        if not reference["selectable"]:
            reference["derived_points"] = []
            continue
        points = []
        if not edge.IsClosed():
            for vertex in edge.Vertices():
                vertex_signature = _vertex_topology_signature(vertex)[0]
                vertex_source = vertex_reference[vertex_signature]
                keys = vertex_source["source_keys"]
                status = reference["source_status"] if reference["source_status"] != "unique" else vertex_source["source_status"]
                points.append({"point_role": "endpoint", "point_mm": _topology_point(vertex.Center()),
                               "endpoint_source_key": keys[0] if vertex_source["source_status"] == "unique" and len(keys) == 1 else None,
                               "source_status": status})
        if edge.geomType() == "CIRCLE":
            _, center, _ = _derived_edge_point_geometry(shape, edge, "center")
            points.append({"point_role": "center", "point_mm": _topology_point(center),
                           "endpoint_source_key": None, "source_status": reference["source_status"]})
        reference["derived_points"] = points

    reference_maps = {"edge": edge_reference, "face": face_reference, "vertex": vertex_reference}
    reference_keys = [(kind, signature) for kind, records in reference_maps.items() for signature in records]
    reference_keys.sort(key=lambda key: reference_maps[key[0]][key[1]]["reference_id"])
    reference_indices = {key: index for index, key in enumerate(reference_keys)}
    references = [reference_maps[kind][signature] for kind, signature in reference_keys]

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
    try:
        properties = topology.volume_properties(shape)
    except ValueError as exc:
        raise GeometryFailure(f"mass_properties_failure: {exc}", fid) from exc
    volume = properties.Mass()
    center = properties.CentreOfMass().Coord()
    matrix = properties.MatrixOfInertia()
    inertia = [[matrix.Value(row, column) for column in range(1, 4)] for row in range(1, 4)]
    if not volume > EPS or any(not math.isfinite(value) for value in center + tuple(value for row in inertia for value in row)):
        raise GeometryFailure("mass_properties_failure: exact shape has invalid center or inertia", fid)
    return {
        "part_id": fid, "feature_ids": feature_ids, "name": name, "kind": kind,
        "bbox": _bbox(shape), "volume_mm3": volume,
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
    local = topology.moved(shape, cq.Location(cq.Vector(-origin[0], -origin[1], -origin[2])))
    transform = gp_Trsf()
    transform.SetRotation(gp_Quaternion(*quaternion))
    transform.SetTranslationPart(gp_Vec(*translation))
    placed = topology.moved(local, cq.Location(transform))
    return topology.moved(placed, cq.Location(cq.Vector(*origin)))


def _instance_bbox(shape: cq.Shape, instance: dict, origin: tuple[float, float, float]) -> dict:
    bounds = _bbox(shape)
    pose = instance.get("pose", {})
    translation = pose.get("translation_mm", [0, 0, 0])
    rotation = pose.get("rotation_xyzw", [0, 0, 0, 1])
    points = []
    for x in (bounds["min"][0], bounds["max"][0]):
        for y in (bounds["min"][1], bounds["max"][1]):
            for z in (bounds["min"][2], bounds["max"][2]):
                local = tuple(value - pivot for value, pivot in zip((x, y, z), origin))
                points.append(tuple(pivot + rotated + offset for pivot, rotated, offset in zip(
                    origin, _rotate_by_quaternion(local, rotation), translation)))
    return {side: [min(point[axis] for point in points) if side == "min"
                   else max(point[axis] for point in points) for axis in range(3)]
            for side in ("min", "max")}


def _pose_location(pose: dict) -> cq.Location:
    transform = gp_Trsf()
    transform.SetRotation(gp_Quaternion(*pose.get("rotation_xyzw", [0, 0, 0, 1])))
    transform.SetTranslationPart(gp_Vec(*pose.get("translation_mm", [0, 0, 0])))
    return cq.Location(transform)


def _read_step_assembly(path: str | Path, assumed_unit: str, source_name: str | None = None):
    # Keep OCCT's process-wide options scoped to import. See .agents/notes/implemented/cad/2026-11-25-scope-step-reader-settings.md.
    with _STEP_IMPORT_LOCK:
        STEPCAFControl_Reader()  # Initialize OCCT's shared STEP parameter registry.
        previous = {
            "read.precision.mode": ("int", Interface_Static.IVal_s("read.precision.mode")),
            "read.precision.val": ("real", Interface_Static.RVal_s("read.precision.val")),
            "read.surfacecurve.mode": ("int", Interface_Static.IVal_s("read.surfacecurve.mode")),
            "read.stepcaf.subshapes.name": ("int", Interface_Static.IVal_s("read.stepcaf.subshapes.name")),
            "xstep.cascade.unit": ("string", Interface_Static.CVal_s("xstep.cascade.unit")),
        }
        setters = {"int": Interface_Static.SetIVal_s, "real": Interface_Static.SetRVal_s,
                   "string": Interface_Static.SetCVal_s}
        try:
            for name, kind, value in (
                    ("read.precision.mode", "int", 1),
                    ("read.precision.val", "real", 1e-12),
                    ("read.surfacecurve.mode", "int", 3),
                    ("read.stepcaf.subshapes.name", "int", 1)):
                if not setters[kind](name, value):
                    raise GeometryFailure("step_reader_settings: OCCT rejected strict STEP reader options")
            return _read_step_assembly_with_settings(path, assumed_unit, source_name)
        finally:
            failed = [name for name, (kind, value) in previous.items()
                      if not setters[kind](name, value)]
            if failed:
                raise RuntimeError(f"Could not restore OCCT STEP settings: {', '.join(failed)}")


def _read_step_assembly_with_settings(path: str | Path, assumed_unit: str, source_name: str | None = None):
    from cadquery.occ_impl.importers import assembly as step_assembly_importer

    step_reader = STEPCAFControl_Reader()
    step_reader.SetColorMode(True)
    step_reader.SetNameMode(True)
    step_reader.SetLayerMode(True)
    step_reader.SetSHUOMode(True)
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
    if not Interface_Static.SetCVal_s("xstep.cascade.unit", import_unit):
        raise GeometryFailure("step_reader_settings: OCCT rejected the STEP length unit")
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
            if not shape.isValid() or not shape.Solids():
                raise GeometryFailure("step_invalid_solid: every imported physical item must contain valid solids", node_id)
            face_count += len(shape.Faces())
            if face_count > _STEP_MAX_FACES:
                raise GeometryFailure("step_resource_limit: STEP face count exceeds 100,000")
            shape = _valid(shape, node_id, len(shape.Solids()))
            if any(not math.isfinite(topology.volume(solid)) or topology.volume(solid) <= EPS for solid in shape.Solids()):
                raise GeometryFailure("step_invalid_solid: every imported physical item must contain valid solids", node_id)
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

    nodes_result, files_result, source_shapes, source_origins = [], [], {}, {}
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
                source_shapes[definition_id] = _import_topology(node_shapes[node["source_node_id"]], imported_file,
                                                               node["source_node_id"])
                source_origins[definition_id] = ["step", imported_file["sha256"], imported_file["import_id"],
                                                 imported_file.get("assumed_unit", "MM"), node["source_node_id"]]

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
    return {"nodes": nodes_result, "files": files_result, "source_shapes": source_shapes, "source_origins": source_origins,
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
            overlap = 0 if common.isNull() else topology.volume(common)
            if overlap > EPS:
                interferences.append({**pair, "volume_mm3": overlap})
            continue
        distance = a.distance(b)
        if not math.isfinite(distance) or distance < 0:
            raise GeometryFailure("distance_failure: OCCT did not return a finite nonnegative distance")
        clearances.append({**pair, "distance_mm": distance})
        if distance <= EPS:
            common = a.intersect(b)
            overlap = 0 if common.isNull() else topology.volume(common)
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
                volume = 0.0 if common.isNull() else topology.volume(common)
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


def _export(shape: cq.Shape, output_dir: Path, stl_shape: cq.Shape | None = None, *, required_parts=()) -> None:
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cad-export-", dir=output_dir.parent) as temporary:
        folder = Path(temporary)
        step_export.write_step(shape, folder / "model.step", required_parts=required_parts)
        mesh_shape = stl_shape if stl_shape is not None else shape
        if not mesh_shape.exportStl(str(folder / "model.stl"), tolerance=0.15, angularTolerance=0.15, relative=False):
            raise GeometryFailure("stl_export: OCCT writer failed")
        imported = cq.importers.importStep(str(folder / "model.step")).val()
        imported = _valid(imported, "step_roundtrip", len(shape.Solids()))
        if not math.isclose(topology.volume(imported), topology.volume(shape), rel_tol=1e-7, abs_tol=1e-4):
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
                     definition_id: str, instance_id: str, *, required_parts=()) -> dict:
    file_name = f"part-cnc-{instance_id}.step"
    with tempfile.TemporaryDirectory(prefix="cad-cnc-part-", dir=output_dir.parent) as temporary:
        path = Path(temporary) / file_name
        step_export.write_step(shape, path, required_parts=required_parts)
        content = path.read_bytes()
        if not content or len(content) > 50 * 1024 * 1024:
            raise GeometryFailure("cnc_part_export_limit: STEP is empty or exceeds 50 MiB", instance_id)
        imported = cq.importers.importStep(str(path)).val()
        imported = _valid(imported, "cnc_part_step_roundtrip", len(shape.Solids()))
        if not math.isclose(topology.volume(imported), topology.volume(shape), rel_tol=1e-7, abs_tol=1e-4):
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
                   mesh_instance_id: str | None = None, projection_context: dict | None = None) -> dict:
    """Build versioned parametric bodies; failures return diagnostics, never fabricated geometry."""
    result = {
        "protocol_version": PROTOCOL_VERSION, "design_version": project.get("current_version"),
        "status": "geometry_failure",
        "kernel": {"name": "OCCT", "version": ".".join(OCP.__version__.split(".")[:3]), "binding": "OCP", "binding_version": version("cadquery-ocp"), "cadquery_version": cq.__version__, "python_version": platform.python_version()},
        "exact": {"format": "B-rep", "valid": False, "solid_count": 0, "volume_mm3": 0},
        "parts": [], "bounding_box": None, "diagnostics": [], "recomputed_feature_ids": [], "sketch_reports": [], "projection_sketches": [],
        "imported_nodes": [], "imported_files": [], "part_fdm_exports": [], "part_cnc_exports": [],
        "part_sheet_exports": [], "feature_bounds": [], "channel_checks": [], "datum_recoveries": [],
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
        features = _ordered_features(project)
        from .sketch_projection import derived_constraints, resolve_projected_sketch
        sketch_consumers = set()
        for feature in features:
            sketch_consumers.update(feature.get("parameters", {}).get(key)
                                    for key in ("sketch_id", "profile_sketch_id", "path_sketch_id")
                                    if isinstance(feature.get("parameters", {}).get(key), str))
            sketch_consumers.update(value for value in feature.get("parameters", {}).get("section_sketch_ids", [])
                                    if isinstance(value, str))
        evaluated_sketches = [item for item in project.get("sketches", [])
                             if project.get("rollback_before_feature_id") is None
                             or item["sketch_id"] in sketch_consumers
                             or (item.get("datum_definition_id") is None and item.get("datum_id") is None
                                 and not derived_constraints(item))]
        project = {**project, "features": features, "sketches": evaluated_sketches}
        process = project.get("spec", {}).get("process", "injection_molding")
        step_sources = _project_step_sources(project, output_dir)
        sketches = {}
        linked_sketches = {item["sketch_id"]: item for item in evaluated_sketches if derived_constraints(item)}
        unused_invalid_datum_sketches = set()
        datums = {(definition.get("definition_id"), datum.get("datum_id")): datum
                  for definition in project.get("part_definitions", [])
                  for datum in definition.get("datums", [])}
        for datum in datums.values():
            source = datum.get("topology_source")
            datum["_initialize_datum_source"] = False
            if source and source.get("topology_origin") is not None:
                from .domain import TopologyOrigin
                origin = TopologyOrigin.model_validate(source["topology_origin"])
                if (origin.project_id == project.get("id")
                        or type(source.get("design_version")) is not int
                        or source["design_version"] != origin.design_version):
                    raise GeometryFailure("invalid_datum_origin: expected a foreign saved source revision", datum["datum_id"])
                # Imported attachment equations are untrusted until a real source is recovered.
                datum["_initialize_datum_source"] = True
                source["design_version"] = project["current_version"]
            # Intermediate descendants use one original attachment throughout the build.
            geometry_key = "source_plane" if (source or {}).get("kind", "face") == "face" else "source_point_mm"
            baseline_key = "_source_point_recovery_base" if geometry_key == "source_point_mm" else "_source_plane_recovery_base"
            datum[baseline_key] = deepcopy({"pose": datum["pose"], geometry_key: (source or {}).get(geometry_key)})
            if source and project.get("_initialize_datum_sources"):
                source["design_version"] = project["current_version"]
        for sketch in project.get("sketches", []):
            if sketch["sketch_id"] in linked_sketches:
                continue
            report, wires, entity_edges = solve_sketch(sketch, return_entity_edges=True)
            datum_definition_id = sketch.get("datum_definition_id")
            datum_id = sketch.get("datum_id")
            if datum_definition_id is not None or datum_id is not None:
                datum = datums.get((datum_definition_id, datum_id))
                try:
                    if datum is None:
                        raise GeometryFailure("invalid_sketch_datum: referenced local plane does not exist",
                                              f"sketch:{sketch['sketch_id']}")
                    report["plane_frame"] = _datum_sketch_plane_frame(sketch, datum, project["current_version"])
                    report["datum_definition_id"] = datum_definition_id
                    report["datum_id"] = datum_id
                    if datum.get("status") != "valid":
                        report["diagnostics"].append(datum.get("invalid_reason") or "局部基准来源失效；当前特征保留其原始平面位姿")
                except GeometryFailure as exc:
                    if sketch["sketch_id"] in sketch_consumers:
                        raise
                    unused_invalid_datum_sketches.add(sketch["sketch_id"])
                    report["status"] = "invalid_geometry"
                    report["reference_dimensions"] = []
                    report["diagnostics"].append(str(exc))
            result["sketch_reports"].append(report)
            sketches[sketch["sketch_id"]] = (report, wires, report["origin"], sketch, entity_edges)
            if report["status"] in ("contradictory", "invalid_geometry") and sketch["sketch_id"] not in unused_invalid_datum_sketches:
                raise GeometryFailure("sketch constraints could not be solved", f"sketch:{report['sketch_id']}")
        feature_origins = {feature["feature_id"]: [feature["feature_id"], feature["created_at"]]
                           if feature.get("created_at") else feature["feature_id"] for feature in features}
        parameters = {f["feature_id"]: _parameters(f) for f in features}
        _validate_channel_targets(features, parameters)
        shell_feature = next((f for f in features if f["type"] == "shell"), None)
        shell_id = shell_feature["feature_id"] if shell_feature else None
        stock_feature = next((f for f in features if f["type"] == "stock"), None)
        stock_id = stock_feature["feature_id"] if stock_feature else None
        sheet_feature = next((f for f in features if f["type"] == "sheet_blank"
                              and f.get("target_definition_id") is None), None)
        sheet_id = sheet_feature["feature_id"] if sheet_feature else None
        solid_roots = [f for f in features if f["type"] in SOLID_ROOT_TYPES
                       and parameters[f["feature_id"]].get("operation", "add") == "add"
                       and f.get("target_definition_id") is None and not f.get("depends_on")]
        solid_root_ids = {feature["feature_id"] for feature in solid_roots}
        definitions_by_source = {item.get("source_part_id"): item for item in project.get("part_definitions", [])
                                if item.get("source_part_id")}
        datums_by_source = {
            source_id: {datum.get("datum_id"): datum for datum in definition.get("datums", [])}
            for source_id, definition in definitions_by_source.items()
        }
        base_features = ([shell_feature] if shell_feature else []) + ([stock_feature] if stock_feature else [])
        base_features += ([sheet_feature] if sheet_feature else []) + solid_roots
        shell = parameters[shell_id] if shell_id else (parameters[stock_id] if stock_id else ({
            "length": parameters[sheet_id]["length"], "width": parameters[sheet_id]["width"],
            "height": parameters[sheet_id]["thickness"], "thickness": parameters[sheet_id]["thickness"],
        } if sheet_id else {
            "length": 1, "width": 1, "height": 1, "wall_thickness": 1,
            "floor_thickness": 1, "corner_radius": 0, "draft_angle": 0,
        }))
        shell = {**shell, "_topology_origin": [shell_id, "shell", shell_feature.get("created_at")] if shell_feature else None}
        bosses = [{"feature_id": f["feature_id"], "created_at": f.get("created_at"),
                   "parameters": parameters[f["feature_id"]]} for f in features if f["type"] == "boss"]
        locator_features = [f for f in features if f["type"] == "locator"]
        locators = [{"feature_id": f["feature_id"], "created_at": f.get("created_at"),
                     "parameters": parameters[f["feature_id"]]} for f in locator_features]
        snap_features = [f for f in features if f["type"] == "snap_fit"]
        snaps = []
        if snap_features:
            lid_feature = next(f for f in features if f["type"] == "lid")
            lid_parameters = parameters[lid_feature["feature_id"]]
            for snap in snap_features:
                snap_id = snap["feature_id"]
                snap_origin = [shell["_topology_origin"],
                               [lid_feature["feature_id"], "lid", lid_feature.get("created_at")],
                               [snap_id, "snap_fit", snap.get("created_at")]]
                clip, window = _snap_fit_geometry(parameters[snap_id], shell, lid_parameters, snap_id, snap_origin)
                snaps.append({"feature_id": snap_id, "created_at": snap.get("created_at"),
                              "parameters": parameters[snap_id], "source_origin": snap_origin,
                              "clip": clip, "window": window})
        connection_data = {
            "bosses": bosses,
            "locators": locators,
            "snap_fits": [{"feature_id": snap["feature_id"], "created_at": snap.get("created_at"),
                           "parameters": snap["parameters"]} for snap in snaps],
        }
        target_sheet_blanks = {feature["target_definition_id"]: feature for feature in features
                               if feature["type"] == "sheet_blank" and feature.get("target_definition_id")}
        keys, shapes = {}, {}
        invalidated = set(project.get("invalidated_feature_ids", []))

        def ensure_projection_sketch(sketch_id):
            if sketch_id not in linked_sketches or sketch_id in sketches:
                return
            raw = resolve_projected_sketch(project, linked_sketches[sketch_id], shapes, datums, step_sources)
            report, wires, entity_edges = solve_sketch(raw, return_entity_edges=True)
            report.update(plane_frame=raw.plane_frame, datum_definition_id=raw["datum_definition_id"], datum_id=raw["datum_id"])
            if report["status"] in ("contradictory", "invalid_geometry"):
                raise GeometryFailure("projected sketch constraints could not be solved: " + "; ".join(report["diagnostics"]), f"sketch:{sketch_id}")
            sketches[sketch_id] = (report, wires, report["origin"], raw, entity_edges)
            result["sketch_reports"].append(report)
            result["projection_sketches"].append(dict(raw))

        for feature in features:
            active_id = feature["feature_id"]
            sketch_ids = []
            if feature["type"] in ("extrude", "cut", "hole", "revolve"):
                sketch_ids = [parameters[active_id]["sketch_id"]]
            elif feature["type"] == "sweep":
                sketch_ids = [parameters[active_id]["profile_sketch_id"], parameters[active_id]["path_sketch_id"]]
            elif feature["type"] == "loft":
                sketch_ids = parameters[active_id]["section_sketch_ids"]
            for sketch_id in sketch_ids:
                ensure_projection_sketch(sketch_id)
            sketch_data = [sketches[sketch_id][3] for sketch_id in sketch_ids if sketch_id in sketches]
            datum_snapshots = [_datum_cache_key(datums.get((sketch.get("datum_definition_id"), sketch.get("datum_id"))))
                               for sketch in sketch_data if sketch.get("datum_id")]
            data = [feature_origins[active_id], feature["type"], parameters[active_id], sketch_data,
                    [keys[d] for d in feature.get("depends_on", [])]]
            if datum_snapshots:
                data.append(datum_snapshots)
            target_parameters = parameters[active_id]
            if feature["type"] in ("pattern", "draft"):
                target_root = (target_parameters.get("target_feature_id") if feature["type"] == "draft"
                               else next((dependency for dependency in feature.get("depends_on", [])
                                          if dependency in solid_root_ids or dependency == shell_id), None))
                target_datums = datums_by_source.get(target_root, {})
                datum_ids = ([target_parameters["datum_id"]] if feature["type"] == "pattern"
                             and target_parameters["datum_id"] else
                             [target_parameters["axis_datum_id"], target_parameters["neutral_plane_datum_id"]]
                             if feature["type"] == "draft" else [])
                data.append([_datum_cache_key(target_datums.get(datum_id)) for datum_id in datum_ids])
            target_definition_id = feature.get("target_definition_id")
            target_shape = step_sources["source_shapes"].get(target_definition_id)
            feature_shell = shell
            if feature["type"] in ("pocket", "counterbore"):
                if target_definition_id:
                    if target_shape is None:
                        raise GeometryFailure("invalid_target: CNC cuts require a physical imported source", active_id)
                    target_origin = step_sources["source_origins"][target_definition_id]
                else:
                    if stock_feature is None:
                        raise GeometryFailure("invalid_target: CNC cuts require a stock or physical imported source", active_id)
                    target_origin = [stock_id, "stock", stock_feature.get("created_at")]
                feature_shell = {**shell, "_topology_origin": target_origin}
                data.append(target_origin)
            if feature["type"] in ("sheet_blank", "flange", "sheet_cutout"):
                if target_definition_id and target_shape is None:
                    raise GeometryFailure("invalid_target: sheet features require a physical imported source", active_id)
                if feature["type"] != "sheet_blank" and not target_definition_id and sheet_feature is None:
                    raise GeometryFailure("invalid_target: sheet features require an actual sheet blank", active_id)
            if target_definition_id:
                data.append(target_definition_id)
                if target_shape is not None and feature["type"] in ("pocket", "counterbore"):
                    data.append(_bbox(target_shape))
            if feature["type"] == "lid":
                data.append(connection_data)
            key = sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()
            keys[active_id] = key
            if feature["type"] in ("fillet", "chamfer", "hollow", "draft", "pattern", "mirror", "boolean", "locator", "snap_fit"):
                shapes[active_id] = None
                continue
            if key not in _SHAPES or active_id in invalidated:
                if feature["type"] in ("flange", "sheet_cutout"):
                    blank_feature = target_sheet_blanks[target_definition_id] if target_definition_id else sheet_feature
                    blank_parameters = parameters[blank_feature["feature_id"]]
                    feature_shell = {"length": blank_parameters["length"], "width": blank_parameters["width"],
                                     "height": blank_parameters["thickness"], "thickness": blank_parameters["thickness"],
                                     "_topology_origin": [blank_feature["feature_id"], "sheet_blank", blank_feature.get("created_at")]}
                shape = _make_feature(feature, parameters[active_id], feature_shell, sketches, bosses, locators, snaps,
                                      target_shape=target_shape)
                _cache_put(key, shape)
                result["recomputed_feature_ids"].append(active_id)
            else:
                _SHAPES.move_to_end(key)
            shapes[active_id] = _SHAPES[key]

        for sketch_id in linked_sketches:
            ensure_projection_sketch(sketch_id)

        body_root_ids = {feature["feature_id"] for feature in base_features}
        modifier_types = {"fillet", "chamfer", "boss", "rib", "opening", "extrude", "cut", "hole", "revolve",
                          "sweep", "loft", "hollow", "pattern", "mirror", "boolean", "pocket", "counterbore", "flange", "sheet_cutout"}
        modifier_types.add("draft")
        modifiers_by_root = {root_id: [] for root_id in body_root_ids}
        for feature in features:
            if (feature["feature_id"] in body_root_ids or feature.get("target_definition_id") is not None
                    or feature["type"] not in modifier_types):
                continue
            if feature["type"] == "boolean":
                target_id = parameters[feature["feature_id"]]["target_feature_id"]
                if target_id not in solid_root_ids:
                    raise GeometryFailure("invalid_dependencies: Boolean target must be a native solid root", feature["feature_id"])
                modifiers_by_root[target_id].append(feature)
                continue
            owners = body_root_ids.intersection(feature.get("depends_on", []))
            if len(owners) != 1:
                raise GeometryFailure("invalid_dependencies: body features must identify exactly one part root", feature["feature_id"])
            modifiers_by_root[next(iter(owners))].append(feature)
        bodies, aggregate_keys = {}, {}
        channel_cutters_by_root = {}
        channel_boundaries_by_root = {}
        channel_boundary_unsupported_roots = set()

        def restore_feature_datums(feature, current_body):
            fid = feature["feature_id"]
            p = parameters[fid]
            sketch_ids = [p[key] for key in ("sketch_id", "profile_sketch_id", "path_sketch_id") if key in p]
            sketch_ids.extend(p.get("section_sketch_ids", []))
            frames = []
            for sketch_id in sketch_ids:
                item = sketches.get(sketch_id)
                if not item:
                    continue
                raw = item[3]
                # Linked geometry and its plane belong to the declared root output stage.
                if sketch_id in linked_sketches:
                    continue
                definition_id, datum_id = raw.get("datum_definition_id"), raw.get("datum_id")
                datum = datums.get((definition_id, datum_id))
                if not datum or not (datum.get("topology_source") or {}).get("source_key"):
                    continue
                recovered = _recover_datum(current_body, definition_id, datum, project, step_sources)
                if recovered["status"] != "unique":
                    raise GeometryFailure(f"{recovered['status']}_sketch_datum: definition {definition_id}, "
                                          f"datum {datum_id}, sketch {sketch_id}: {recovered['reason']}", fid)
                item[0]["plane_frame"] = _datum_sketch_plane_frame(raw, datum, project["current_version"])
                frames.append(item[0]["plane_frame"])
            if frames:
                key = sha256((keys[fid] + json.dumps(frames, sort_keys=True, allow_nan=False)).encode()).hexdigest()
                keys[fid] = key
                if key not in _SHAPES or fid in invalidated:
                    shape = _make_feature(feature, p, shell, sketches, bosses, locators, snaps,
                                          target_shape=step_sources["source_shapes"].get(feature.get("target_definition_id")))
                    _cache_put(key, shape)
                    if fid not in result["recomputed_feature_ids"]:
                        result["recomputed_feature_ids"].append(fid)
                shapes[fid] = _SHAPES[key]
            if feature["type"] in ("draft", "pattern"):
                owner = next((root for root in body_root_ids if root in feature.get("depends_on", [])), None)
                definition = definitions_by_source.get(owner)
                for parameter in ("datum_id", "axis_datum_id", "neutral_plane_datum_id"):
                    datum = datums_by_source.get(owner, {}).get(p.get(parameter))
                    if not definition or not datum or not (datum.get("topology_source") or {}).get("source_key"):
                        continue
                    recovered = _recover_datum(current_body, definition["definition_id"], datum, project, step_sources)
                    if recovered["status"] != "unique":
                        raise GeometryFailure(f"{recovered['status']}_datum: definition {definition['definition_id']}, "
                                              f"datum {datum['datum_id']}: {recovered['reason']}", fid)
                    keys[fid] = sha256((keys[fid] + json.dumps(recovered["pose"], sort_keys=True)).encode()).hexdigest()

        def build_body(root_id, modifiers):
            body = shapes[root_id]
            channel_boundary = shapes[root_id]
            has_channel_group = any(parameters[feature["feature_id"]].get("channel_group_id")
                                    for feature in modifiers)
            channel_boundary_supported = True
            aggregate_key = "body:" + keys[root_id]
            for feature in modifiers:
                active_id = feature["feature_id"]
                restore_feature_datums(feature, body)
                aggregate_key = sha256((aggregate_key + keys[active_id]).encode()).hexdigest()
                channel_group_id = parameters[active_id].get("channel_group_id", "")
                if aggregate_key in _SHAPES and active_id not in invalidated and not has_channel_group:
                    body = _SHAPES[aggregate_key]
                    _SHAPES.move_to_end(aggregate_key)
                    continue
                if feature["type"] == "boolean":
                    p = parameters[active_id]
                    if p["target_feature_id"] != root_id:
                        raise GeometryFailure("invalid_boolean_target: operation must modify its declared target body", active_id)
                    tool = shapes.get(p["tool_feature_id"])
                    if tool is None:
                        raise GeometryFailure("invalid_boolean_tool: tool must produce a native solid", active_id)
                    before = topology.volume(body)
                    if p["operation"] == "fuse":
                        body = topology.boolean(body, tool, "fuse", feature_origins[active_id])
                        channel_boundary = channel_boundary.fuse(tool).clean()
                        if topology.volume(body) <= before + EPS:
                            raise GeometryFailure("empty_fuse: tool did not add material to the target", active_id)
                    elif p["operation"] == "common":
                        channel_boundary_supported = False
                        body = topology.boolean(body, tool, "common", feature_origins[active_id])
                        if body.isNull() or topology.volume(body) <= EPS:
                            raise GeometryFailure("empty_common: bodies do not produce a nonempty intersection", active_id)
                    else:
                        channel_boundary_supported = False
                        body = topology.boolean(body, tool, "cut", feature_origins[active_id])
                        if body.isNull() or before - topology.volume(body) <= EPS:
                            raise GeometryFailure("empty_cut: tool did not remove target material", active_id)
                        if p["operation"] == "split":
                            body = topology.subset(cq.Compound.makeCompound(_split_solids(body, active_id)), body)
                    if body.isNull() or not body.isValid() or not math.isfinite(topology.volume(body)) or topology.volume(body) <= EPS:
                        raise GeometryFailure("invalid_boolean_result: operation produced an invalid or empty body", active_id)
                elif feature["type"] in ("fillet", "chamfer"):
                    channel_boundary_supported = False
                    p = parameters[active_id]
                    if p["target_feature_id"] != root_id:
                        raise GeometryFailure("unsupported_edge_target: edge treatments must target the current part root", active_id)
                    edges = body.Edges()
                    if p["edge_set"] == "selected":
                        edges = [_selected_topology(body, "edge", p, active_id)]
                    elif p["edge_set"] == "face":
                        faces = [_selected_topology(body, "face", p, active_id)]
                        edges = list({
                            _edge_topology_signature(edge)[0]: edge for edge in faces[0].Edges()
                        }.values())
                    if not edges:
                        raise GeometryFailure("empty_edge_selection: no edges match the semantic selector", active_id)
                    body = topology.edge_treatment(body, edges, p["size"], feature["type"], feature_origins[active_id])
                elif feature["type"] == "hollow":
                    channel_boundary_supported = False
                    p = parameters[active_id]
                    selected_face = bool(p["face_reference_id"])
                    if selected_face:
                        if p["target_feature_id"] != root_id:
                            raise GeometryFailure("invalid_hollow_target: opening face must belong to its target body", active_id)
                        source = body
                        opening_faces = [_selected_topology(source, "face", p, active_id)]
                    else:
                        source = shapes.get(p["target_feature_id"])
                        source_feature = next((item for item in features if item["feature_id"] == p["target_feature_id"]), None)
                        if source is None or source_feature is None or source_feature["type"] != "extrude":
                            raise GeometryFailure("unsupported_hollow_target: legacy hollow requires an extruded solid", active_id)
                        sketch = sketches[parameters[p["target_feature_id"]]["sketch_id"]]
                        if sketch[0]["plane"] != "XY" or parameters[p["target_feature_id"]]["reverse"]:
                            raise GeometryFailure("unsupported_hollow_orientation: legacy hollow requires a positive Z extrusion", active_id)
                        opening_faces = cq.Workplane("XY").newObject([source]).faces(">Z").vals()
                    if len(source.Solids()) != 1:
                        raise GeometryFailure("unsupported_hollow_target: hollow requires one solid body", active_id)
                    try:
                        signed_thickness = p["thickness"] * (1 if p["direction"] == "outward" else -1)
                        before = topology.volume(source)
                        hollowed = topology.hollow(source, opening_faces, signed_thickness, feature_origins[active_id])
                        hollowed = _valid(hollowed, active_id)
                        volume_change = topology.volume(hollowed) - before
                        if abs(volume_change) <= EPS:
                            raise GeometryFailure("hollow_failure: thickness did not change the target solid", active_id)
                        if p["direction"] == "outward":
                            old_box, new_box = source.BoundingBox(), hollowed.BoundingBox()
                            if not any(new < old - EPS for new, old in ((new_box.xmin, old_box.xmin),
                                    (new_box.ymin, old_box.ymin), (new_box.zmin, old_box.zmin))) and not any(
                                    new > old + EPS for new, old in ((new_box.xmax, old_box.xmax),
                                    (new_box.ymax, old_box.ymax), (new_box.zmax, old_box.zmax))):
                                raise GeometryFailure("hollow_failure: outward thickness did not expand the target", active_id)
                        if selected_face or body.isSame(source):
                            body = hollowed
                        else:
                            remainder = topology.boolean(body, source, "cut", feature_origins[active_id])
                            body = topology.boolean(remainder, hollowed, "fuse", feature_origins[active_id])
                    except Exception as exc:
                        if isinstance(exc, GeometryFailure):
                            raise
                        raise GeometryFailure(f"hollow_failure: {type(exc).__name__}: {exc}", active_id) from exc
                    if topology.volume(body) <= 0:
                        raise GeometryFailure("hollow_failure: operation removed all material", active_id)
                elif feature["type"] == "draft":
                    channel_boundary_supported = False
                    p = parameters[active_id]
                    if p["target_feature_id"] != root_id:
                        raise GeometryFailure("invalid_draft_target: selected face must belong to the target body", active_id)
                    faces = [_selected_topology(body, "face", p, active_id)]
                    target_datums = datums_by_source.get(root_id, {})
                    axis_datum = target_datums.get(p["axis_datum_id"])
                    neutral_datum = target_datums.get(p["neutral_plane_datum_id"])
                    if axis_datum is None or neutral_datum is None:
                        raise GeometryFailure("invalid_datum: draft axis or neutral plane does not exist", active_id)
                    _, _, _, pull_direction = _datum_frame(axis_datum, "axis", project["current_version"], active_id)
                    neutral_origin, _, _, neutral_normal = _datum_frame(
                        neutral_datum, "plane", project["current_version"], active_id)
                    before = topology.volume(body)
                    try:
                        operation = BRepOffsetAPI_DraftAngle()
                        operation.Init(body.wrapped)
                        operation.Add(faces[0].wrapped, gp_Dir(*pull_direction.toTuple()),
                                      math.radians(p["angle_degrees"]),
                                      gp_Pln(gp_Pnt(*neutral_origin.toTuple()), gp_Dir(*neutral_normal.toTuple())), True)
                        if not operation.AddDone():
                            raise GeometryFailure("draft_failure: OCCT could not apply the selected-face draft", active_id)
                        operation.Build()
                        if not operation.IsDone():
                            raise GeometryFailure("draft_failure: OCCT did not build a drafted solid", active_id)
                        body = _valid(topology.clean(topology.history(cq.Shape.cast(operation.Shape()), [body], operation, feature_origins[active_id])), active_id)
                    except Exception as exc:
                        if isinstance(exc, GeometryFailure):
                            raise
                        raise GeometryFailure(f"draft_failure: {type(exc).__name__}: {exc}", active_id) from exc
                    if abs(topology.volume(body) - before) <= EPS:
                        raise GeometryFailure("draft_failure: draft did not change the target solid", active_id)
                elif feature["type"] in ("pattern", "mirror"):
                    p = parameters[active_id]
                    source = shapes.get(p["target_feature_id"])
                    if source is None:
                        raise GeometryFailure("invalid_pattern_source: target must produce a solid feature", active_id)
                    before = topology.volume(body)
                    source_feature = next(item for item in features if item["feature_id"] == p["target_feature_id"])
                    source_is_cut = (source_feature["type"] in ("opening", "cut", "hole", "pocket", "counterbore", "sheet_cutout")
                                     or source_feature["type"] in ("revolve", "sweep", "loft")
                                     and parameters[source_feature["feature_id"]]["operation"] == "cut")
                    if source_is_cut and parameters[source_feature["feature_id"]].get("channel_group_id"):
                        channel_boundary_supported = False

                    def apply_pattern_copy(copy):
                        nonlocal body, channel_boundary
                        previous = topology.volume(body)
                        body = topology.boolean(body, copy, "cut" if source_is_cut else "fuse", feature_origins[active_id])
                        if not source_is_cut:
                            channel_boundary = channel_boundary.fuse(copy).clean()
                        changed = previous - topology.volume(body) if source_is_cut else topology.volume(body) - previous
                        if changed <= EPS:
                            raise GeometryFailure("empty_pattern: repeated feature did not change the target body", active_id)

                    if feature["type"] == "pattern":
                        if p["mode"] == "linear":
                            delta = {"x": cq.Vector(p["spacing"], 0, 0), "y": cq.Vector(0, p["spacing"], 0),
                                     "z": cq.Vector(0, 0, p["spacing"])}[p["axis"]]
                            for index in range(1, p["count"]):
                                apply_pattern_copy(topology.translated(source, delta.multiply(index)))
                        elif p["mode"] == "rectangular":
                            datum = datums_by_source.get(root_id, {}).get(p["datum_id"])
                            if datum is None:
                                raise GeometryFailure("invalid_datum: rectangular pattern plane does not exist", active_id)
                            origin, x_axis, y_axis, _ = _datum_frame(datum, "plane", project["current_version"], active_id)
                            for column in range(p["count"]):
                                for row in range(p["row_count"]):
                                    if column == row == 0:
                                        continue
                                    delta = x_axis.multiply(column * p["spacing"]) + y_axis.multiply(row * p["row_spacing"])
                                    apply_pattern_copy(topology.translated(source, delta))
                        else:
                            datum = datums_by_source.get(root_id, {}).get(p["datum_id"])
                            if datum is None:
                                raise GeometryFailure("invalid_datum: circular pattern axis does not exist", active_id)
                            origin, _, _, axis = _datum_frame(datum, "axis", project["current_version"], active_id)
                            denominator = p["count"] if math.isclose(p["angle_degrees"], 360) else p["count"] - 1
                            for index in range(1, p["count"]):
                                angle = p["angle_degrees"] * index / denominator
                                apply_pattern_copy(topology.rotated(source, origin, axis, angle))
                    else:
                        axis = {"XY": (0, 0, p["offset"]), "XZ": (0, p["offset"], 0),
                                "YZ": (p["offset"], 0, 0)}[p["plane"]]
                        apply_pattern_copy(topology.mirrored(source, p["plane"], axis))
                    if (source_is_cut and before - topology.volume(body) <= EPS
                            or not source_is_cut and topology.volume(body) <= before + EPS):
                        raise GeometryFailure("empty_pattern: operation did not change the target body", active_id)
                elif (feature["type"] in ("opening", "cut", "hole", "pocket", "counterbore", "sheet_cutout")
                      or feature["type"] in ("revolve", "sweep", "loft") and parameters[active_id]["operation"] == "cut"):
                    before = topology.volume(body)
                    if (feature["type"] in ("revolve", "sweep", "loft")
                            and parameters[active_id]["target_feature_id"] != root_id):
                        raise GeometryFailure("invalid_cut_target: profile must cut its declared target body", active_id)
                    cutter = shapes[active_id]
                    if feature["type"] == "cut" and isinstance(cutter, cq.Compound):
                        _require_each_cut_profile_intersects(body, cutter, active_id)
                    removed = body.intersect(cutter) if channel_group_id else None
                    body = topology.boolean(body, cutter, "cut", feature_origins[active_id],
                                            preserve_support=getattr(shapes[root_id], "_requires_finite_loft_step", False))
                    if before - topology.volume(body) <= EPS:
                        raise GeometryFailure("invalid_cut: profile does not remove material", active_id)
                    if channel_group_id and removed is not None:
                        channel_cutters_by_root.setdefault(root_id, {}).setdefault(channel_group_id, []).append(
                            (active_id, removed))
                else:
                    body = topology.boolean(body, shapes[active_id], "fuse", feature_origins[active_id])
                    channel_boundary = channel_boundary.fuse(shapes[active_id]).clean()
                body = _valid(body, active_id, len(body.Solids()) if feature["type"] == "boolean" else 1)
                _cache_put(aggregate_key, body)
                if active_id not in result["recomputed_feature_ids"]:
                    result["recomputed_feature_ids"].append(active_id)

            if root_id == shell_id:
                for feature in modifiers:
                    if feature["type"] != "boss":
                        continue
                    active_id = feature["feature_id"]
                    p = parameters[active_id]
                    bore = cq.Solid.makeCylinder(p["hole_diameter"] / 2, p["height"],
                                                 cq.Vector(p["x"], p["y"], shell["floor_thickness"]))
                    tolerance = max(EPS, topology.volume(bore) * 1e-9)
                    obstruction = topology.volume(body.intersect(bore))
                    if not math.isfinite(obstruction):
                        raise GeometryFailure("boss_hole_check_failed: non-finite material volume inside declared bore", active_id)
                    if obstruction > tolerance:
                        related = [f["feature_id"] for f in modifiers
                                   if f["type"] in ("boss", "rib") and f["feature_id"] != active_id
                                   and topology.volume(shapes[f["feature_id"]].intersect(bore)) > tolerance]
                        raise GeometryFailure(
                            f"blocked_boss_hole: declared blind bore contains {obstruction:.8g} mm³ of material; "
                            f"related features: {', '.join(related or [root_id])}; move or resize the conflicting structure",
                            active_id,
                        )
            channel_boundaries_by_root[root_id] = channel_boundary
            if not channel_boundary_supported:
                channel_boundary_unsupported_roots.add(root_id)
            return body, aggregate_key

        for root in base_features:
            root_id = root["feature_id"]
            bodies[root_id], aggregate_keys[root_id] = build_body(root_id, modifiers_by_root[root_id])
        body = bodies.get(shell_id)
        shell_modifiers = modifiers_by_root.get(shell_id, [])
        aggregate_key = aggregate_keys.get(shell_id)

        connection_features = [f for f in features if f["type"] in ("locator", "snap_fit")]
        connection_key = aggregate_key
        for feature in connection_features:
            connection_key = sha256((connection_key + keys[feature["feature_id"]]).encode()).hexdigest()
        if connection_features and (connection_key not in _SHAPES
                                    or any(feature["feature_id"] in invalidated for feature in connection_features)):
            cut_features = []
            lid_feature = next(f for f in features if f["type"] == "lid")
            lid_parameters = parameters[lid_feature["feature_id"]]
            for locator in locator_features:
                locator_id, p = locator["feature_id"], parameters[locator["feature_id"]]
                x, y = _locator_center(p, shell, locator_id)
                embed = p["pin_length"] - lid_parameters["gap"]
                radius = (p["pin_diameter"] + p["clearance"]) / 2
                hole_origin = [shell["_topology_origin"],
                               [lid_feature["feature_id"], "lid", lid_feature.get("created_at")],
                               [locator_id, "locator", locator.get("created_at")], "hole"]
                cutter = topology.translated(topology.cylinder_or_cone(radius, radius, embed + EPS, hole_origin),
                                              (x, y, shell["height"] - embed))
                if any(topology.volume(cutter.intersect(previous)) > EPS for previous in cut_features):
                    raise GeometryFailure("locator_holes_overlap: locating clearance holes must remain separate", locator_id)
                expected = math.pi * radius * radius * embed
                actual = topology.volume(body.intersect(cutter))
                if abs(actual - expected) > max(1e-5, expected * 1e-4):
                    raise GeometryFailure("locator_hole_wall: locating hole must pass only through a supported top-wall section", locator_id)
                for feature in shell_modifiers:
                    if feature["type"] in ("boss", "rib") and topology.volume(shapes[feature["feature_id"]].intersect(cutter)) > EPS:
                        raise GeometryFailure("locator_hole_obstructed: locating hole crosses a boss or rib", locator_id)
                body = topology.boolean(body, cutter, "cut", feature_origins[locator_id])
                body = _valid(body, locator_id)
                cut_features.append(cutter)
                if locator_id not in result["recomputed_feature_ids"]:
                    result["recomputed_feature_ids"].append(locator_id)
            for snap in snaps:
                snap_id, window = snap["feature_id"], snap["window"]
                if any(topology.volume(window.intersect(previous)) > EPS for previous in cut_features):
                    raise GeometryFailure("snap_fit_overlap: shell window overlaps another connection cut", snap_id)
                if any(topology.volume(window.intersect(shapes[f["feature_id"]])) > EPS
                       for f in features if f["type"] == "opening"):
                    raise GeometryFailure("snap_fit_overlaps_opening: clip window conflicts with a side opening", snap_id)
                if topology.volume(body.intersect(window)) <= EPS:
                    raise GeometryFailure("snap_fit_window: shell window does not remove wall material", snap_id)
                for feature in shell_modifiers:
                    if feature["type"] in ("boss", "rib") and topology.volume(shapes[feature["feature_id"]].intersect(window)) > EPS:
                        raise GeometryFailure("snap_fit_obstructed: shell window crosses a boss or rib", snap_id)
                body = topology.boolean(body, window, "cut", feature_origins[snap_id])
                body = _valid(body, snap_id)
                cut_features.append(window)
                if snap_id not in result["recomputed_feature_ids"]:
                    result["recomputed_feature_ids"].append(snap_id)
            _cache_put(connection_key, body)
            aggregate_key = connection_key
        elif connection_features:
            body = _SHAPES[connection_key]
            _SHAPES.move_to_end(connection_key)
            aggregate_key = connection_key
        if shell_id:
            bodies[shell_id] = body
            aggregate_keys[shell_id] = aggregate_key

        for root_id, groups in channel_cutters_by_root.items():
            for channel_group_id, records in groups.items():
                solids = [solid for _, removed in records for solid in removed.Solids()]
                channel_volume = None
                for solid in solids:
                    channel_volume = solid if channel_volume is None else channel_volume.fuse(solid).clean()
                component_count = len(channel_volume.Solids()) if channel_volume is not None else None
                boundary = channel_boundaries_by_root.get(root_id)
                final_body = bodies.get(root_id)
                boundary_supported = (root_id not in channel_boundary_unsupported_roots
                                      and boundary is not None and final_body is not None)
                openings = (_channel_port_openings(channel_volume, boundary, final_body)
                            if boundary_supported and channel_volume is not None else None)
                expected_counts = {parameters[feature_id].get("channel_expected_port_count")
                                   for feature_id, _ in records
                                   if parameters[feature_id].get("channel_expected_port_count") is not None}
                expected_port_count = next(iter(expected_counts)) if len(expected_counts) == 1 else None
                port_measurements, claimed_ports = [], set()
                for feature_id, removed in records:
                    p = parameters[feature_id]
                    if not p.get("channel_port_id"):
                        continue
                    expected = {"bore_diameter_mm": p.get("channel_bore_diameter_target_mm"),
                                "seat_diameter_mm": p.get("channel_seat_diameter_target_mm"),
                                "seat_length_mm": p.get("channel_seat_length_target_mm")}
                    measurement = {"port_id": p["channel_port_id"], "source_feature_id": feature_id,
                                   "source_index": f"{feature_id}/{p.get('sketch_id') or p.get('profile_sketch_id') or p.get('path_sketch_id') or ''}".rstrip("/"),
                                   "center_mm": None, "outward_normal": None,
                                   "opening_diameter_mm": None, "bore_diameter_mm": None,
                                   "seat_diameter_mm": None, "seat_length_mm": None,
                                   "target_bore_diameter_mm": expected["bore_diameter_mm"],
                                   "target_seat_diameter_mm": expected["seat_diameter_mm"],
                                   "target_seat_length_mm": expected["seat_length_mm"], "status": "not_checked"}
                    if openings is not None:
                        sources = _channel_port_openings(removed, boundary, final_body)
                        matches = [(index, opening) for index, opening in enumerate(openings)
                                   if any(math.dist(opening["center_mm"], source["center_mm"]) <= 0.05
                                          and sum(a * b for a, b in zip(opening["outward_normal"],
                                                                       source["outward_normal"])) >= 1 - 1e-5
                                          for source in sources)]
                        if len(sources) == 1 and len(matches) == 1 and matches[0][0] not in claimed_ports:
                            index, actual = matches[0]
                            claimed_ports.add(index)
                            measurement.update({key: actual[key] for key in (
                                "center_mm", "outward_normal", "opening_diameter_mm", "bore_diameter_mm",
                                "seat_diameter_mm", "seat_length_mm")})
                            measured = {"bore_diameter_mm": actual["bore_diameter_mm"],
                                        "seat_diameter_mm": actual["seat_diameter_mm"],
                                        "seat_length_mm": actual["seat_length_mm"]}
                            mismatches = [key for key, value in expected.items()
                                          if value is not None and measured[key] is not None
                                          and abs(measured[key] - value) > max(1e-4, value * 1e-7)]
                            missing = [key for key, value in expected.items()
                                       if value is not None and measured[key] is None]
                            measurement["status"] = "fail" if mismatches else "not_checked" if missing else "pass"
                    port_measurements.append(measurement)
                result["channel_checks"].append({
                    "channel_group_id": channel_group_id,
                    "part_id": root_id,
                    "feature_ids": [feature_id for feature_id, _ in records],
                    "connected_component_count": component_count,
                    "status": "not_checked" if component_count is None else "connected" if component_count == 1 else "disconnected",
                    "external_port_count": None if openings is None else len(openings),
                    "expected_port_count": expected_port_count,
                    "port_measurements": port_measurements,
                })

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
                imported_body = topology.copy(shapes[target_blank["feature_id"]])
                for feature in target_features:
                    if feature is target_blank:
                        continue
                    active_id = feature["feature_id"]
                    before = topology.volume(imported_body)
                    if feature["type"] == "flange":
                        imported_body = topology.boolean(imported_body, shapes[active_id], "fuse", feature_origins[active_id])
                        if topology.volume(imported_body) <= before + EPS:
                            raise GeometryFailure("detached_flange: flange must fuse to its target blank", active_id)
                    elif feature["type"] == "sheet_cutout":
                        imported_body = topology.boolean(imported_body, shapes[active_id], "cut", feature_origins[active_id])
                        if before - topology.volume(imported_body) <= EPS:
                            raise GeometryFailure("invalid_cut: sheet profile does not remove target material", active_id)
                    imported_body = _valid(imported_body, active_id)
                    if active_id not in result["recomputed_feature_ids"]:
                        result["recomputed_feature_ids"].append(active_id)
            else:
                imported_body = topology.copy(source_shape)
            for feature in ([] if target_blank else target_features):
                active_id = feature["feature_id"]
                restore_feature_datums(feature, imported_body)
                before = topology.volume(imported_body)
                if feature["type"] == "extrude":
                    imported_body = topology.boolean(imported_body, shapes[active_id], "fuse", feature_origins[active_id])
                    if topology.volume(imported_body) <= before + EPS or len(imported_body.Solids()) != len(source_shape.Solids()):
                        raise GeometryFailure("detached_feature: additive feature must fuse to the imported part", active_id)
                else:
                    cutter = shapes[active_id]
                    if feature["type"] == "cut" and isinstance(cutter, cq.Compound):
                        _require_each_cut_profile_intersects(imported_body, cutter, active_id)
                    imported_body = topology.boolean(imported_body, cutter, "cut", feature_origins[active_id])
                    if before - topology.volume(imported_body) <= EPS:
                        raise GeometryFailure("invalid_cut: sketch profile does not remove imported material", active_id)
                imported_body = _valid(imported_body, active_id, len(imported_body.Solids()))
                if active_id not in result["recomputed_feature_ids"]:
                    result["recomputed_feature_ids"].append(active_id)
            imported_bodies[definition_id] = imported_body

        lid_shapes = {feature["feature_id"]: shapes[feature["feature_id"]]
                      for feature in features if feature["type"] == "lid"}
        for definition in project.get("part_definitions", []):
            definition_id = definition["definition_id"]
            source_id = definition.get("source_part_id")
            source_body = bodies.get(source_id, lid_shapes.get(source_id))
            if source_body is None:
                source_body = imported_bodies.get(definition_id)
            for datum in definition.get("datums", []):
                if not datum.get("topology_source"):
                    continue
                if source_body is None:
                    result["datum_recoveries"].append({
                        "definition_id": definition_id, "datum_id": datum["datum_id"],
                        "source_key": datum["topology_source"].get("source_key"), "status": "missing",
                        "reason": "来源零件已消失或被拆分", "pose": None, "fingerprint": None})
                else:
                    recovered = _recover_datum(source_body, definition_id, datum, project, step_sources)
                    result["datum_recoveries"].append(recovered)
                    if recovered["status"] == "unique" and datum.get("status") == "valid":
                        for sketch_id, (report, _, _, raw, _) in sketches.items():
                            if (sketch_id not in sketch_consumers and sketch_id not in linked_sketches and sketch_id not in unused_invalid_datum_sketches
                                    and raw.get("datum_definition_id") == definition_id
                                    and raw.get("datum_id") == datum["datum_id"]):
                                report["plane_frame"] = _datum_sketch_plane_frame(raw, datum, project["current_version"])

        for sketch_id in linked_sketches:
            report, _, _, raw, _ = sketches[sketch_id]
            datum = datums[(raw["datum_definition_id"], raw["datum_id"])]
            current_frame = _datum_sketch_plane_frame(raw, datum, project["current_version"])
            if any(math.dist(report["plane_frame"][key], current_frame[key]) > 1e-9
                   for key in ("origin_mm", "x_dir", "normal")):
                raise GeometryFailure("unsupported_projection_datum_stage: final modifiers changed the root target plane", f"sketch:{sketch_id}")

        if projection_context is not None:
            projection_context.update(shapes=shapes, bodies=bodies, datums=datums, step_sources=step_sources)
            result["status"] = "success"
            return result

        base_parts = []
        required_step_sources = set()
        split_part_ids = set()
        consumed_tools = {parameters[feature["feature_id"]]["tool_feature_id"]
                          for feature in features if feature["type"] == "boolean"}
        split_by_target = {parameters[feature["feature_id"]]["target_feature_id"]: feature
                          for feature in features if feature["type"] == "boolean"
                          and parameters[feature["feature_id"]]["operation"] == "split"}
        for root in base_features:
            root_id = root["feature_id"]
            feature_ids = [root_id] + [feature["feature_id"] for feature in modifiers_by_root[root_id]]
            feature_ids.extend(parameters[feature["feature_id"]]["tool_feature_id"]
                               for feature in modifiers_by_root[root_id] if feature["type"] == "boolean")
            if root_id in consumed_tools:
                continue
            required_step = any(getattr(shapes.get(fid), "_requires_finite_loft_step", False)
                                for fid in feature_ids)
            if required_step:
                required_step_sources.add(root_id)
            if root_id in split_by_target:
                split_feature = split_by_target[root_id]
                for index, solid in enumerate(_split_solids(bodies[root_id], split_feature["feature_id"])):
                    source_id = _split_part_id(split_feature["feature_id"], index)
                    split_part_ids.add(source_id)
                    if required_step:
                        required_step_sources.add(source_id)
                    base_parts.append((source_id, f"{split_feature.get('name', '拆分零件')} · {index + 1}",
                                       "manufactured", [split_feature["feature_id"]], topology.subset(solid, bodies[root_id])))
                continue
            if root_id == shell_id:
                feature_ids.extend(feature["feature_id"] for feature in locator_features + snap_features)
            base_parts.append((root_id, root.get("name", "参数化零件"), "manufactured", feature_ids, bodies[root_id]))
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
        parts, part_shapes, physical_shapes, required_step_parts = [], [], [], []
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
                placed = _instance_shape(topology.copy(source_shape), instance)
                rendered_faces += len(placed.Faces())
                if rendered_faces > _STEP_MAX_FACES:
                    raise GeometryFailure("assembly_resource_limit: preview geometry exceeds 100,000 faces")
                record = _part(placed, instance["instance_id"], instance["name"], part_kind, source_features,
                               project["current_version"])
                record["local_bbox"] = _bbox(source_shape)
                parts.append(record)
                part_shapes.append(placed)
                origin = tuple(record["local_bbox"]["min"])
                for feature_id in source_features:
                    feature_shape = shapes.get(feature_id)
                    if feature_shape is not None and not feature_shape.isNull():
                        result["feature_bounds"].append({
                            "feature_id": feature_id,
                            "part_id": active_id,
                            "bbox": _instance_bbox(feature_shape, instance, origin),
                        })
                if part_kind in ("manufactured", "purchased"):
                    physical_shapes.append(placed)
                    if (source_id in required_step_sources
                            or any(getattr(shapes.get(fid), "_requires_finite_loft_step", False)
                                   for fid in source_features)):
                        required_step_parts.append(placed)
        for definition_id, source_shape in imported_bodies.items():
            definition = step_sources["definitions"][definition_id]
            part_kind = definition["kind"]
            for instance in instances_by_definition.get(definition_id, []):
                active_id = instance["instance_id"]
                placed = topology.moved(topology.copy(source_shape), step_sources["locations"][active_id])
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
                    if any(getattr(shapes.get(fid), "_requires_finite_loft_step", False) for fid in source_features):
                        required_step_parts.append(placed)
        exact = cq.Compound.makeCompound(physical_shapes)
        expected_solids = sum(len(shape.Solids()) for shape in physical_shapes)
        exact = _valid(exact, "assembly", expected_solids)
        active_id = "interference_checks"
        interferences, clearances = _measure_pairs(parts, part_shapes)
        if mesh_instance_id is not None:
            selected = next((index for index, part in enumerate(parts) if part["part_id"] == mesh_instance_id), None)
            if selected is None or parts[selected]["kind"] != "manufactured":
                raise GeometryFailure("static_mesh_source_missing: select a current manufactured instance", mesh_instance_id)
            source_shape = part_shapes[selected]
            static_step = Path(output_dir) / "static-part.step"
            step_export.write_step(source_shape, static_step,
                                   required_parts=[source_shape] if source_shape in required_step_parts else [])
            if static_step.stat().st_size > 100 * 1024 * 1024:
                raise GeometryFailure("static_mesh_source_limit: selected STEP part exceeds 100 MiB", mesh_instance_id)
            restored = cq.importers.importStep(str(static_step)).val()
            restored = _valid(restored, "static_mesh_source", len(source_shape.Solids()))
            if (not math.isclose(topology.volume(restored), topology.volume(source_shape), rel_tol=1e-7, abs_tol=1e-4)
                    or any(abs(a - b) > 1e-4 for side in ("min", "max")
                           for a, b in zip(_bbox(restored)[side], _bbox(source_shape)[side]))):
                raise GeometryFailure("static_mesh_source_roundtrip: selected B-rep differs after STEP export", mesh_instance_id)
            digest = sha256()
            with static_step.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            result.update({
                "status": "success", "parts": parts, "bounding_box": _bbox(exact),
                "exact": {"format": "B-rep", "valid": True, "solid_count": len(exact.Solids()), "volume_mm3": topology.volume(exact)},
                "interferences": interferences, "clearances": clearances,
                "mesh_source": {"design_version": project["current_version"],
                                "instance_id": mesh_instance_id, "file_name": static_step.name,
                                "size": static_step.stat().st_size, "sha256": digest.hexdigest()},
            })
            return result
        if motion_samples is not None:
            result.update({
                "status": "success", "parts": parts, "bounding_box": _bbox(exact),
                "exact": {"format": "B-rep", "valid": True, "solid_count": len(exact.Solids()), "volume_mm3": topology.volume(exact)},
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
        _export(exact, Path(output_dir), stl_shape=stl_shape, required_parts=required_step_parts)
        manufacturing_settings = {item["definition_id"]: item.get("manufacturing")
                                  for item in project.get("part_definitions", [])}
        instance_definitions = {item["instance_id"]: item["definition_id"]
                                for item in project.get("instances", [])}
        fdm_settings = project.get("spec", {}).get("fdm_print", {})
        default_fdm_split_material = False
        if split_part_ids and process == "fdm":
            material_name = project.get("spec", {}).get("material", {}).get("name", "")
            material_name = material_name.strip().casefold() if isinstance(material_name, str) else ""
            if material_name:
                from .materials import material_catalog
                default_fdm_split_material = any(
                    item.process == "fdm" and material_name in (item.grade.casefold(), item.family.casefold())
                    for item in material_catalog()
                )
        part_fdm_exports = []
        total_part_fdm_bytes = 0
        for part, part_shape in zip(parts, part_shapes):
            instance_id = part["part_id"]
            definition_id = instance_definitions.get(instance_id)
            manufacturing = manufacturing_settings.get(definition_id) if definition_id else None
            if definition_id is None and instance_id in split_part_ids and default_fdm_split_material:
                definition_id, manufacturing = instance_id, {"process": "fdm"}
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
                                        definition_id, instance_id,
                                        required_parts=[part_shape] if part_shape in required_step_parts else [])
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
            "exact": {"format": "B-rep", "valid": True, "solid_count": len(exact.Solids()), "volume_mm3": topology.volume(exact)},
            "topology": {"face_count": len(exact.Faces()), "edge_count": len(exact.Edges()),
                         "semantic_references": "version-bound geometric B-rep references; ambiguous matches are nonselectable"},
            "interferences": interferences, "clearances": clearances,
            "imported_nodes": step_sources["nodes"], "imported_files": step_sources["files"],
            "diagnostics": [diagnostic], "flat_pattern": flat_pattern, "part_fdm_exports": part_fdm_exports,
            "part_cnc_exports": part_cnc_exports, "part_sheet_exports": part_sheet_exports,
            "fdm_print": fdm_print, "feature_bounds": result["feature_bounds"],
            "channel_checks": result["channel_checks"],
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
    finally:
        for definition in project.get("part_definitions", []):
            for datum in definition.get("datums", []):
                if datum.pop("_initialize_datum_source", False):
                    datum["topology_source"]["design_version"] = datum["topology_source"]["topology_origin"]["design_version"]
                datum.pop("_source_plane_recovery_base", None)
                datum.pop("_source_point_recovery_base", None)
    return result
