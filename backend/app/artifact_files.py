"""Version-bound file records, also used by the dependency-free backup tool."""

import hashlib
import math
import re


def file_record(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular artifact file")
    with path.open("rb") as stream:
        return {"size": path.stat().st_size, "sha256": hashlib.file_digest(stream, "sha256").hexdigest()}


def snapshot_files(snapshot):
    schema = snapshot.get("schema_version")
    if schema == "1.0":
        files = {} if snapshot.get("geometry") is None else {"model.step": None, "model.stl": None}
        geometry = snapshot.get("geometry")
        if isinstance(geometry, dict) and "flat_pattern" in geometry:
            pattern = geometry["flat_pattern"]
            if not isinstance(pattern, dict) or pattern.get("design_version") != snapshot.get("current_version"):
                raise ValueError("Invalid version-bound flat pattern")
            if pattern.get("status") == "available":
                name, size, digest = pattern.get("file_name"), pattern.get("size"), pattern.get("sha256")
                if (name != "model.dxf" or type(size) is not int or size <= 0
                        or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
                    raise ValueError("Invalid flat pattern file index")
                files[name] = {"size": size, "sha256": digest}
            elif pattern.get("status") not in ("not_checked", "invalid_data", "overlap") or any(
                    pattern.get(key) is not None for key in ("file_name", "size", "sha256")):
                raise ValueError("Invalid unavailable flat pattern file index")
        part_exports = geometry.get("part_fdm_exports", []) if isinstance(geometry, dict) else []
        if not isinstance(part_exports, list) or len(part_exports) > 128:
            raise ValueError("Invalid FDM part export index")
        export_instances = set()
        export_bytes = 0
        for record in part_exports:
            required = {"design_version", "definition_id", "instance_id", "file_name", "size", "sha256",
                        "orientation", "build_bbox"}
            optional = {"support_required", "unsupported_triangle_count"}
            if (not isinstance(record, dict) or not required <= set(record) or set(record) - required - optional
                    or not isinstance(record["instance_id"], str)
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", record["instance_id"])
                    or record["file_name"] != f"part-fdm-{record['instance_id']}.stl"
                    or type(record["design_version"]) is not int or record["design_version"] != snapshot.get("current_version")
                    or record["orientation"] not in ("z_up", "x_up", "y_up")
                    or type(record["size"]) is not int or record["size"] <= 0 or record["size"] > 50 * 1024 * 1024
                    or not isinstance(record["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"])):
                raise ValueError("Invalid FDM part artifact reference")
            bbox = record["build_bbox"]
            if (not isinstance(bbox, dict) or set(bbox) != {"min", "max"}
                    or any(not isinstance(bbox[side], list) or len(bbox[side]) != 3
                           or any(type(value) not in (int, float) or not math.isfinite(value) for value in bbox[side])
                           for side in ("min", "max"))
                    or any(low > high for low, high in zip(bbox["min"], bbox["max"]))):
                raise ValueError("Invalid FDM part artifact bounds")
            support, count = record.get("support_required"), record.get("unsupported_triangle_count")
            if ((support is None) != (count is None)
                    or (support is not None and (type(support) is not bool or type(count) is not int or count < 0 or support != (count > 0)))):
                raise ValueError("Invalid FDM part support result")
            name = record["file_name"]
            if name in files or record["instance_id"] in export_instances:
                raise ValueError("Duplicate FDM part artifact reference")
            files[name] = {"size": record["size"], "sha256": record["sha256"]}
            export_instances.add(record["instance_id"])
            export_bytes += record["size"]
        part_cnc_exports = geometry.get("part_cnc_exports", []) if isinstance(geometry, dict) else []
        if not isinstance(part_cnc_exports, list) or len(part_cnc_exports) > 128:
            raise ValueError("Invalid CNC part export index")
        for record in part_cnc_exports:
            required = {"design_version", "definition_id", "instance_id", "file_name", "size", "sha256"}
            if (not isinstance(record, dict) or set(record) != required
                    or not isinstance(record["instance_id"], str)
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", record["instance_id"])
                    or record["file_name"] != f"part-cnc-{record['instance_id']}.step"
                    or type(record["design_version"]) is not int or record["design_version"] != snapshot.get("current_version")
                    or type(record["size"]) is not int or record["size"] <= 0 or record["size"] > 50 * 1024 * 1024
                    or not isinstance(record["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"])):
                raise ValueError("Invalid CNC part artifact reference")
            name = record["file_name"]
            if name in files or record["instance_id"] in export_instances:
                raise ValueError("Duplicate part artifact reference")
            files[name] = {"size": record["size"], "sha256": record["sha256"]}
            export_instances.add(record["instance_id"])
            export_bytes += record["size"]
        part_sheet_exports = geometry.get("part_sheet_exports", []) if isinstance(geometry, dict) else []
        if not isinstance(part_sheet_exports, list) or len(part_sheet_exports) > 128:
            raise ValueError("Invalid sheet metal part export index")
        for record in part_sheet_exports:
            if (not isinstance(record, dict)
                    or set(record) != {"design_version", "definition_id", "instance_id", "flat_pattern"}
                    or type(record["design_version"]) is not int
                    or record["design_version"] != snapshot.get("current_version")
                    or not isinstance(record["instance_id"], str)
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", record["instance_id"])):
                raise ValueError("Invalid sheet metal part artifact reference")
            pattern = record["flat_pattern"]
            if (not isinstance(pattern, dict) or pattern.get("design_version") != record["design_version"]
                    or pattern.get("status") not in ("available", "not_checked", "invalid_data", "overlap")):
                raise ValueError("Invalid sheet metal part flat pattern")
            if pattern["status"] == "available":
                name, size, digest = pattern.get("file_name"), pattern.get("size"), pattern.get("sha256")
                if (name != f"part-sheet-{record['instance_id']}.dxf" or type(size) is not int
                        or size <= 0 or size > 50 * 1024 * 1024
                        or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
                    raise ValueError("Invalid sheet metal part DXF file index")
                if name in files or record["instance_id"] in export_instances:
                    raise ValueError("Duplicate part artifact reference")
                files[name] = {"size": size, "sha256": digest}
                export_instances.add(record["instance_id"])
                export_bytes += size
            elif any(pattern.get(key) is not None for key in ("file_name", "size", "sha256")):
                raise ValueError("Unavailable sheet metal part pattern cannot reference a file")
        if export_bytes > 100 * 1024 * 1024:
            raise ValueError("Per-part CAD exports exceed the project storage limit")
        imports = snapshot.get("step_imports", [])
        if not isinstance(imports, list) or len(imports) > 8:
            raise ValueError("Invalid STEP import list")
        current_version = snapshot.get("current_version")
        if type(current_version) is not int or current_version < 1:
            raise ValueError("Invalid STEP design version")
        import_ids = set()
        for source in imports:
            if not isinstance(source, dict):
                raise ValueError("Invalid STEP import record")
            import_id, name = source.get("import_id"), source.get("file_name")
            size, digest, source_version = source.get("size"), source.get("sha256"), source.get("source_version")
            original_name, units = source.get("original_name"), source.get("source_units")
            assumed_unit = source.get("assumed_unit")
            unit_assumed = source.get("unit_assumed")
            if (not isinstance(import_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", import_id)
                    or name != f"step-{import_id}.step" or len(name) > 128
                    or type(size) is not int or size <= 0 or size > 50 * 1024 * 1024
                    or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                    or type(source_version) is not int or source_version < 1 or source_version > current_version
                    or not isinstance(original_name, str) or not 1 <= len(original_name) <= 128
                    or any(ord(char) < 32 or ord(char) == 127 or char in "/\\" for char in original_name)
                    or not isinstance(units, list) or len(units) > 8
                    or any(not isinstance(unit, str) or not unit or len(unit) > 40 for unit in units)
                    or len(set(units)) != len(units)
                    or assumed_unit not in ("MM", "CM", "M", "KM", "INCH", "FT", "MI", "UM", "NM")
                    or type(unit_assumed) is not bool or unit_assumed != (not units)):
                raise ValueError("Invalid STEP import file index")
            if name in files or import_id in import_ids:
                raise ValueError("Duplicate imported filename")
            files[name] = {"size": size, "sha256": digest}
            import_ids.add(import_id)
        if sum(record["size"] for record in files.values() if record is not None) > 100 * 1024 * 1024:
            raise ValueError("Imported STEP sources exceed the project storage limit")
        return files
    raise ValueError("Unsupported design schema")
