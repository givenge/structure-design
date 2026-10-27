"""Fast deterministic tests; the real OCCT/STEP regression suite lives in test_cad.py."""
import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.agent import ConfigPatch, _explicit_component_deletions, run_agent, update_config
from app.domain import Feature, Joint, PreviewMesh, Project, ShellParameters, default_project, dependency_order, invalidated_features
from app.rules import hard_failures, overlap, run_checks
from app.service import ApplyCandidateArguments, ApplyDesignChangesArguments, CandidateArguments, DesignService
from app.store import DesignError, Store


def fake_geometry(project, directory):
    shell = next(f for f in project["features"] if f["type"] == "shell")["parameters"]
    if shell["length"] == 149:
        return {"status": "geometry_failure", "diagnostics": ["deliberate kernel failure"]}
    for extension in ("step", "stl"):
        (Path(directory) / f"model.{extension}").write_text("unit-test artifact; not a real engineering file")
    volume = (2 * shell["length"] * shell["width"] + 2 * shell["height"] * (shell["length"] + shell["width"])) * shell["wall_thickness"]
    definitions = {part["definition_id"]: part for part in project.get("part_definitions", [])}
    instances = project.get("instances", [])
    feature_ids = {feature["feature_id"] for feature in project.get("features", [])}
    sources = [(instance["instance_id"], definitions[instance["definition_id"]]["source_part_id"],
                "envelope" if definitions[instance["definition_id"]]["kind"] == "reference" else "manufactured")
               for instance in instances if instance["definition_id"] in definitions
               and definitions[instance["definition_id"]].get("source_part_id") in feature_ids]
    if not definitions:
        sources = [(feature["feature_id"], feature["feature_id"],
                    "envelope" if feature["type"] == "component" else "manufactured")
                   for feature in project["features"] if feature["type"] in ("shell", "lid", "component")]
    parts = [{"part_id": instance_id, "feature_ids": [source_id], "name": source_id, "kind": kind,
              "bbox": {"min": [0, 0, 0], "max": [1, 1, 1]}, "volume_mm3": 1,
              "mesh": {"vertices": [0, 0, 0, 1, 0, 0, 0, 1, 0], "triangles": [0, 1, 2]}}
             for instance_id, source_id, kind in sources]
    return {"protocol_version": "1", "design_version": project["current_version"], "status": "success", "kernel": {"name": "TEST_DOUBLE"},
            "exact": {"format": "B-rep", "valid": True, "solid_count": 2, "volume_mm3": volume},
            "parts": parts, "bounding_box": {"min": [0, 0, 0], "max": [shell["length"], shell["width"], shell["height"]]},
            "diagnostics": [], "recomputed_feature_ids": project.get("invalidated_feature_ids", [])}


@pytest.fixture
def service(tmp_path):
    return DesignService(Store(tmp_path), build=fake_geometry)


def run(awaitable):
    return asyncio.run(awaitable)


@pytest.mark.parametrize("patch", [{"wall_thickness": 0}, {"height": -1}, {"length": float("nan")}, {"width": float("inf")}, {"height": True}, {"length": "150"}, {"wall_thickness": 60}, {"extra": 3}])
def test_parameters_reject_invalid_or_untyped_values(patch):
    with pytest.raises(ValidationError):
        ShellParameters.model_validate({"length": 150, "width": 100, "height": 40, **patch})


def test_feature_graph_cycles_missing_ids_and_invalidation():
    project = default_project()
    assert dependency_order(project.features)[0] == "shell"
    assert invalidated_features(project.features, {"pcb"}) == ["pcb"]
    assert set(invalidated_features(project.features, {"shell"})) == {f.feature_id for f in project.features}
    broken = project.model_dump()
    broken["features"][0]["depends_on"] = ["lid"]
    with pytest.raises(ValidationError, match="cycle_dependency"):
        Project.model_validate(broken)
    broken["features"][0]["depends_on"] = ["missing"]
    with pytest.raises(ValidationError, match="missing_dependency"):
        Project.model_validate(broken)


def test_unknown_feature_rejected():
    with pytest.raises(ValidationError, match="unsupported_feature"):
        Feature(name="复杂卡扣", type="snap", parameters={})


def test_geometry_protocol_rejects_invalid_preview_indices_and_stale_reports():
    with pytest.raises(ValidationError, match="vertex reference"):
        PreviewMesh(vertices=[0, 0, 0, 1, 0, 0, 0, 1, 0], triangles=[0, 1, 3])
    data = default_project().model_dump()
    data["checks"] = [{"rule_id": "test", "design_version": 2}]
    with pytest.raises(ValidationError, match="another design version"):
        Project.model_validate(data)


def test_overlap_boundary_touch_is_not_intersection():
    assert not overlap(([0, 0, 0], [1, 1, 1]), ([1, 0, 0], [2, 1, 1]))
    assert overlap(([0, 0, 0], [1, 1, 1]), ([.5, 0, 0], [2, 1, 1]))


def test_rules_report_component_interference_and_unchecked_simulation(service):
    project = run(service.create())
    assert not hard_failures(project.checks)
    pcb, battery = [f for f in project.features if f.type == "component"]
    battery.parameters.update(x=pcb.parameters["x"], y=pcb.parameters["y"])
    checks = run_checks(project)
    assert any(c["rule_id"] == "component.interference" and c["status"] == "fail" for c in checks)
    assert any(c["category"] == "simulation" and c["status"] == "not_checked" for c in checks)
    assert all(c["design_version"] == project.current_version and c["rule_set_version"] == "1.0" for c in checks)


def test_ai_component_deletion_requires_explicit_current_user_intent(service):
    project = run(service.create())
    assert _explicit_component_deletions(project, ["不需要电池"]) == {"battery"}
    assert _explicit_component_deletions(project, ["不需要电池", "改动这个模型"]) == {"battery"}
    assert _explicit_component_deletions(project, ["不要删除电池"]) == set()
    assert _explicit_component_deletions(project, ["并非不需要电池"]) == set()
    assert _explicit_component_deletions(project, ["我不认为不需要电池"]) == set()
    assert _explicit_component_deletions(project, ["如果不需要电池就删除"]) == set()
    assert _explicit_component_deletions(project, ["为什么不需要电池？"]) == set()
    assert _explicit_component_deletions(project, ["不需要电池", "保留电池"]) == set()


def test_rules_check_draft_and_fastener_geometry_but_not_thread_strength():
    project = default_project()
    project.features.append(Feature(feature_id="test-rib", name="测试筋", type="rib",
                                    parameters={"x": 20, "y": 20, "length": 30, "thickness": 1, "height": 5, "axis": "x"},
                                    depends_on=["shell"]))
    checks = {item["rule_id"]: item for item in run_checks(project)}
    assert checks["molding.draft_angle"]["status"] == "pass"
    assert checks["molding.direct_pull"]["status"] == "pass"
    fastening = [item for item in run_checks(project) if item["rule_id"] == "assembly.fastening_geometry"]
    assert len(fastening) == 4 and all(item["status"] == "pass" for item in fastening)
    assert checks["assembly.fastening_strength"]["status"] == "not_checked"
    locator_checks = [item for item in run_checks(project) if item["rule_id"] == "assembly.locator_fit"]
    assert len(locator_checks) == 2 and all(item["status"] == "not_checked" for item in locator_checks)
    assert checks["assembly.locator_strength"]["status"] == "not_checked"
    assert checks["seal.groove_geometry"]["status"] == "not_checked"

    next(feature for feature in project.features if feature.feature_id == "boss-4").parameters["screw_length"] = 7
    next(feature for feature in project.features if feature.feature_id == "test-rib").parameters["thickness"] = 3
    next(feature for feature in project.features if feature.feature_id == "lid").parameters.update(seal_groove_width=1, seal_groove_depth=0.5)
    project.geometry = {"design_version": project.current_version, "exact": {"valid": True, "solid_count": 1}}
    checks = {item["rule_id"]: item for item in run_checks(project)}
    assert checks["assembly.fastening_geometry"]["status"] == "fail"
    assert checks["rib.wall_thickness_relation"]["status"] == "fail"
    assert checks["seal.groove_geometry"]["status"] == "pass"

    project.features.append(Feature(feature_id="side-hole", name="侧孔", type="opening",
                                    parameters={"x": 20, "z": 10, "width": 10, "height": 5, "side": "front"},
                                    depends_on=["shell"]))
    checks = {item["rule_id"]: item for item in run_checks(project)}
    assert checks["molding.direct_pull"]["status"] == "fail"
    assert checks["molding.side_action"]["status"] == "fail"


def test_opening_overlap_rule_checks_same_side_positive_area_only():
    project = default_project()
    project.features.extend([
        Feature(feature_id="opening-a", name="开口 A", type="opening",
                parameters={"x": 20, "z": 10, "width": 10, "height": 5, "side": "front"}, depends_on=["shell"]),
        Feature(feature_id="opening-b", name="开口 B", type="opening",
                parameters={"x": 30, "z": 10, "width": 10, "height": 5, "side": "front"}, depends_on=["shell"]),
        Feature(feature_id="opening-c", name="开口 C", type="opening",
                parameters={"x": 25, "z": 12, "width": 10, "height": 5, "side": "back"}, depends_on=["shell"]),
    ])
    check = next(item for item in run_checks(project) if item["rule_id"] == "opening.overlap")
    assert check["status"] == "pass"

    next(feature for feature in project.features if feature.feature_id == "opening-b").parameters["x"] = 29
    check = next(item for item in run_checks(project) if item["rule_id"] == "opening.overlap")
    assert check["status"] == "fail"
    assert check["feature_ids"] == ["opening-a", "opening-b"]


def test_rules_report_snap_undercut_and_check_assembly_geometry():
    project = default_project()
    project.features.append(Feature(feature_id="snap-front", name="前卡扣", type="snap_fit",
                                    parameters={"side": "front", "position": 75, "beam_width": 6,
                                                "beam_thickness": 0.8, "beam_length": 8, "hook_depth": 1,
                                                "hook_height": 1.5, "hook_overhang": 0.5, "clearance": 0.3},
                                    depends_on=["shell", "lid"]))
    checks = {item["rule_id"]: item for item in run_checks(project)}
    assert checks["molding.direct_pull"]["status"] == "fail"
    assert checks["molding.side_action"]["status"] == "fail"
    assert checks["snap.geometry"]["status"] == "not_checked"
    assert checks["snap.retention"]["status"] == "not_checked"

    project.geometry = {"design_version": project.current_version, "exact": {"valid": True, "solid_count": 2}, "interferences": []}
    checks = {item["rule_id"]: item for item in run_checks(project)}
    assert checks["snap.geometry"]["status"] == "pass"
    project.geometry["interferences"] = [{"feature_ids": ["shell", "snap-front"], "volume_mm3": 1}]
    checks = {item["rule_id"]: item for item in run_checks(project)}
    assert checks["snap.geometry"]["status"] == "fail"


def test_save_load_incremental_change_and_restore(service):
    first = run(service.create())
    second, _ = run(service.tool(first.id, "update_feature_parameters", 1, {"feature_id": "pcb", "parameters": {"z": 8}}))
    assert second.current_version == 2
    assert second.geometry["recomputed_feature_ids"] == ["pcb"]
    assert service.store.load(first.id).features[2].parameters["z"] == 8
    restored = run(service.restore(first.id, 2, 1))
    assert restored.current_version == 3
    assert restored.features[2].parameters["z"] == first.features[2].parameters["z"]
    assert restored.geometry["design_version"] == 3
    assert service.store.load(first.id, 2).features[2].parameters["z"] == 8
    assert len(service.store.versions(first.id)) == 3


def test_failed_parameter_and_geometry_changes_roll_back(service):
    first = run(service.create())
    original_artifacts = list(service.store.artifacts.iterdir())
    for patch, exception in [({"wall_thickness": -2}, ValidationError), ({"length": 149}, DesignError)]:
        with pytest.raises(exception):
            run(service.tool(first.id, "update_feature_parameters", 1, {"feature_id": "shell", "parameters": patch}))
        assert service.store.load(first.id).model_dump() == first.model_dump()
        assert list(service.store.artifacts.iterdir()) == original_artifacts
    assert len([log for log in service.store.operations(first.id) if log["status"] == "failed"]) == 2


def test_version_conflicts_and_atomic_compare_and_swap(service):
    first = run(service.create())
    run(service.tool(first.id, "update_feature_parameters", 1, {"feature_id": "shell", "parameters": {"wall_thickness": 2.2}}))
    with pytest.raises(DesignError, match="其他操作修改"):
        run(service.tool(first.id, "recompute_model", 1, {}))
    stale = first.model_copy(deep=True)
    stale.current_version = 2
    with pytest.raises(DesignError, match="旧结果未覆盖"):
        service.store.save(stale, 1, service.store.artifact_dir(first.id, 1), "stale write")
    assert service.store.load(first.id).features[0].parameters["wall_thickness"] == 2.2


def batch_args(key="batch-001", changes=None):
    return {
        "idempotency_key": key,
        "changes": changes or [
            {"tool": "update_design_spec", "arguments": {"patch": {"max_dimensions": {"length": 165}}}},
            {"tool": "update_feature_parameters", "arguments": {"feature_id": "shell", "parameters": {"wall_thickness": 2.4}}},
            {"tool": "update_feature_parameters", "arguments": {"feature_id": "pcb", "parameters": {"z": 8}}},
        ],
    }


def test_batch_design_changes_commit_once_and_idempotent_retry_does_not_recompute(service):
    first = run(service.create())
    builds = []
    original_build = service.build

    def counted_build(project, directory):
        builds.append(project["current_version"])
        return original_build(project, directory)

    service.build = counted_build
    body = batch_args()
    second, result = run(service.tool(first.id, "apply_design_changes", 1, body))
    assert second.current_version == 2 and result == {"changed_feature_ids": ["pcb", "shell"], "version": 2, "replayed": False}
    assert second.spec.max_dimensions.length == 165
    assert second.features[0].parameters["wall_thickness"] == 2.4
    assert second.features[2].parameters["z"] == 8
    assert second.geometry["recomputed_feature_ids"] == [feature.feature_id for feature in second.features]
    assert len(builds) == 1
    assert len(service.store.versions(first.id)) == 2
    event = second.history[-1]
    assert event["tool"] == "apply_design_changes" and event["source_version"] == 1
    assert event["idempotency_key_sha256"] != body["idempotency_key"]
    assert "idempotency_key" not in event

    replayed, replay_result = run(service.tool(first.id, "apply_design_changes", 1, body))
    assert replayed.current_version == 2 and replay_result == {**result, "replayed": True}
    assert len(builds) == 1 and len(service.store.versions(first.id)) == 2

    changed_body = batch_args("batch-001", [
        {"tool": "update_feature_parameters", "arguments": {"feature_id": "shell", "parameters": {"wall_thickness": 2.5}}},
    ])
    with pytest.raises(DesignError, match="幂等键"):
        run(service.tool(first.id, "apply_design_changes", 1, changed_body))
    with pytest.raises(DesignError, match="其他操作修改"):
        run(service.tool(first.id, "apply_design_changes", 1, batch_args("different-key")))
    assert len(builds) == 1 and service.store.load(first.id).current_version == 2


def test_failed_batch_preserves_version_and_artifacts(service):
    first = run(service.create())
    original_artifacts = list(service.store.artifacts.iterdir())
    changes = [
        {"tool": "update_feature_parameters", "arguments": {"feature_id": "shell", "parameters": {"wall_thickness": 2.4}}},
        {"tool": "update_feature_parameters", "arguments": {"feature_id": "shell", "parameters": {"length": 149}}},
    ]
    with pytest.raises(DesignError, match="CAD 计算失败"):
        run(service.tool(first.id, "apply_design_changes", 1, batch_args("failed-batch", changes)))
    assert service.store.load(first.id).model_dump() == first.model_dump()
    assert list(service.store.artifacts.iterdir()) == original_artifacts
    assert not any("idempotency_key_sha256" in event for event in service.store.load(first.id).history)


def test_concurrent_identical_batch_loser_replays_the_committed_version(service):
    project = run(service.create())
    original_compute = service.compute
    arrived = 0
    both_arrived = asyncio.Event()

    async def synchronized_compute(candidate, dirty, input_files=None):
        nonlocal arrived
        arrived += 1
        if arrived == 2:
            both_arrived.set()
        await both_arrived.wait()
        return await original_compute(candidate, dirty, input_files=input_files)

    service.compute = synchronized_compute
    request = batch_args("concurrent-batch")

    async def apply_twice():
        return await asyncio.gather(
            service.tool(project.id, "apply_design_changes", 1, request),
            service.tool(project.id, "apply_design_changes", 1, request),
        )

    first, second = run(apply_twice())
    results = [first[1], second[1]]
    assert sorted(result["replayed"] for result in results) == [False, True]
    assert service.store.load(project.id).current_version == 2
    assert len(service.store.versions(project.id)) == 2


def test_worker_version_mismatch_cannot_be_committed(service):
    first = run(service.create())
    def stale_builder(project, directory):
        result = fake_geometry(project, directory)
        result["design_version"] -= 1
        return result
    service.build = stale_builder
    with pytest.raises(DesignError, match="版本不一致"):
        run(service.tool(first.id, "recompute_model", 1, {}))
    assert service.store.load(first.id).current_version == 1


def test_delete_requires_confirmation_and_ai_cannot_supply_it(service):
    project = run(service.create())
    with pytest.raises(ValidationError):
        run(service.tool(project.id, "delete_feature", 1, {"feature_id": "pcb"}))
    with pytest.raises(DesignError, match="AI 不可"):
        run(service.tool(project.id, "delete_feature", 1, {"feature_id": "pcb", "confirm": True}, actor="ai"))
    with pytest.raises(DesignError, match="依赖"):
        run(service.tool(project.id, "delete_feature", 1, {"feature_id": "shell", "confirm": True}))
    with pytest.raises(DesignError, match="AI 不可"):
        run(service.tool(project.id, "apply_design_changes", 1, batch_args("ai-delete", [
            {"tool": "delete_feature", "arguments": {"feature_id": "pcb", "confirm": True}},
        ]), actor="ai"))
    assert service.store.load(project.id).current_version == 1
    removed, _ = run(service.tool(project.id, "apply_design_changes", 1, batch_args("explicit-ai-delete", [
        {"tool": "delete_feature", "arguments": {"feature_id": "battery", "confirm": True}},
    ]), actor="ai", ai_authorized_component_deletions={"battery"}))
    assert removed.current_version == 2
    assert "battery" not in {feature.feature_id for feature in removed.features}


def test_optimization_is_seeded_reproducible_and_never_scores_infeasible(service):
    project = run(service.create())
    first = run(service.optimize(project, 42, 6))
    second = run(service.optimize(project, 42, 6))
    assert {"shell.length", "shell.wall_thickness", "pcb.x", "boss-1.x"} <= set(first["variables"])
    assert first["objective_definitions"]["complexity"] == (
        "非 component 参数化特征数量；本轮不搜索特征增删，候选间此项相同，不代表制造难度或关节复杂度"
    )
    assert [c["parameters"] for c in first["candidates"]] == [c["parameters"] for c in second["candidates"]]
    assert [c["variable_values"] for c in first["candidates"]] == [c["variable_values"] for c in second["candidates"]]
    assert [c["score"] for c in first["candidates"]] == [c["score"] for c in second["candidates"]]
    for candidate in first["candidates"]:
        assert candidate["project"]["spec"] == project.spec.model_dump()
        if candidate["feasible"]:
            assert candidate["score"] is not None
            assert not hard_failures(candidate["checks"])
            assert set(candidate["objectives"]) == {"mass_g", "cost", "space_utilization", "complexity"}
        else:
            assert candidate["score"] is None
            assert candidate["failures"]
    assert service.store.load(project.id).current_version == 1
    assert len(list(service.store.artifacts.iterdir())) == 1


def test_optimization_with_smaller_maximum_keeps_ordered_bounds_and_filters_failures(service):
    project = run(service.create())
    project, _ = run(service.tool(project.id, "update_design_spec", 1, {"patch": {"max_dimensions": {"length": 130}}}))
    result = run(service.optimize(project, 7, 2))
    assert all(low <= high for low, high in result["variables"].values())
    assert all(not c["feasible"] and c["score"] is None for c in result["candidates"])


def test_optimization_clamps_floor_search_to_the_user_configured_wall_range(service):
    project = run(service.create())
    project, _ = run(service.apply_design_changes(project.id, 1, ApplyDesignChangesArguments(
        idempotency_key="floor-search-range",
        changes=[
            {"tool": "update_design_spec", "arguments": {"patch": {"wall_range": {"min": 8, "max": 10}}}},
            {"tool": "update_feature_parameters", "arguments": {
                "feature_id": "shell", "parameters": {"wall_thickness": 8, "floor_thickness": 8},
            }},
        ],
    )))
    result = run(service.optimize(project, 11, 2))
    assert result["variables"]["shell.floor_thickness"] == [8, 10]
    assert all(8 <= candidate["variable_values"]["shell.floor_thickness"] <= 10
               for candidate in result["candidates"])


def test_optimization_searches_and_applies_joint_drive_only_with_a_selected_dynamics_run(service, monkeypatch):
    monkeypatch.setattr("app.service.hard_failures", lambda _: [])
    project = run(service.create())
    for definition_id, datum_id in (("shell", "search-axis"), ("lid", "search-axis")):
        project, _ = run(service.tool(project.id, "create_datum", project.current_version, {
            "definition_id": definition_id,
            "datum": {"datum_id": datum_id, "name": datum_id, "kind": "axis"},
        }))
    joint = Joint(
        joint_id="search-hinge", name="Search hinge", kind="revolute",
        parent_instance_id="shell", child_instance_id="lid",
        parent_datum_id="search-axis", child_datum_id="search-axis",
        limits={"lower": -90, "upper": 90}, drive={"mode": "position", "value": 30},
    )
    project, _ = run(service.tool(project.id, "create_joint", project.current_version, {"joint": joint.model_dump()}))

    unconstrained = run(service.optimize(project, 17, 2))
    assert not any(path.startswith("joint.") for path in unconstrained["variables"])

    source_id = "6a6e1446-7bc2-4a1a-90c8-57371f0a1a11"
    source = SimpleNamespace(run_id=source_id, user_id="test-user")
    monkeypatch.setattr(service, "_candidate_analysis_sources", lambda *_: (source, None, None))

    async def clear_candidate(project, source, deadline):
        return None, None, {
            "source_run_id": source.run_id, "input_sha256": "a" * 64,
            "status": "clear", "trajectory_status": "clear", "coverage_complete": True,
            "checked_sample_count": 2, "final_time_s": 0.01,
        }

    monkeypatch.setattr(service, "_run_candidate_dynamics", clear_candidate)
    arguments = CandidateArguments(seed=17, count=2, dynamics_run_id=source_id)
    result = run(service.optimize(project, 17, 2, arguments=arguments))
    path = "joint.search-hinge.drive.value"
    assert result["variables"][path] == [25, 35]
    candidate = next(item for item in result["candidates"] if item["candidate_id"] == "candidate-2")
    assert candidate["variable_values"][path] != 30
    assert candidate["analysis_results"]["dynamics"]["status"] == "clear"

    applied, outcome = run(service.apply_candidate(
        project.id, project.current_version,
        ApplyCandidateArguments(run_id=result["run_id"], candidate_id=candidate["candidate_id"]),
    ))
    assert outcome["replayed"] is False
    assert outcome["changed_joint_ids"] == ["search-hinge"]
    assert next(item for item in applied.joints if item.joint_id == "search-hinge").drive.value == candidate["variable_values"][path]
    assert applied.current_version == project.current_version + 1


def test_candidate_solver_constraints_limit_search_to_two_candidates():
    with pytest.raises(ValidationError, match="two candidates"):
        CandidateArguments(count=3, dynamics_run_id="6a6e1446-7bc2-4a1a-90c8-57371f0a1a11")


@pytest.mark.parametrize("analysis,expected_status", [("dynamics", "near"), ("static", "over_limit")])
def test_solver_constraint_failures_keep_candidates_unscored(service, monkeypatch, analysis, expected_status):
    monkeypatch.setattr("app.service.hard_failures", lambda _: [])
    project = run(service.create())
    source_id = "6a6e1446-7bc2-4a1a-90c8-57371f0a1a11"
    source = SimpleNamespace(run_id=source_id, user_id="test-user")
    arguments = CandidateArguments(
        seed=8, count=2,
        dynamics_run_id=source_id if analysis == "dynamics" else None,
        static_run_id=source_id if analysis == "static" else None,
        static_max_von_mises_mpa=10 if analysis == "static" else None,
    )
    monkeypatch.setattr(service, "_candidate_analysis_sources", lambda *_: (
        (source, None, None) if analysis == "dynamics" else (None, None, source)
    ))

    async def dynamics_result(project, source, deadline):
        return None, None, {
            "source_run_id": source.run_id, "input_sha256": "a" * 64,
            "status": "near", "trajectory_status": "near", "coverage_complete": True,
            "checked_sample_count": 2, "final_time_s": 0.01,
        }

    async def static_result(project, source, dynamics_run, dynamics_prepared, deadline):
        return None, {
            "source_run_id": source.run_id, "input_sha256": "b" * 64,
            "maximum_von_mises_mpa": 11, "limit_mpa": None,
            "force_balance_relative_error": 0.001, "moment_balance_relative_error": 0.001,
        }

    monkeypatch.setattr(service, "_run_candidate_dynamics", dynamics_result)
    monkeypatch.setattr(service, "_run_candidate_static", static_result)
    result = run(service.optimize(project, arguments.seed, arguments.count, arguments=arguments))
    assert result["analysis_constraints"]["budget_s"] == 300
    for candidate in result["candidates"]:
        assert candidate["feasible"] is False
        assert candidate["score"] is None
        assert candidate["analysis_results"][analysis]["status"] == expected_status


@pytest.mark.parametrize("message", ["壁厚改为2米", "壁厚改为-2mm", "不要修改壁厚到3mm", "壁厚改为2cm", "壁厚改为2mm吗？", "壁厚改为2–3mm", "壁厚改为2mm，同时删除PCB"])
def test_local_parser_never_guesses_ambiguous_or_unsafe_commands(service, message):
    project = run(service.create())
    response = run(run_agent(service, project.id, 1, message))
    assert response["tool_calls"] == []
    assert response["project"]["current_version"] == 1
    assert service.store.load(project.id).current_version == 1


def test_local_agent_uses_real_tool_path(service):
    project = run(service.create())
    response = run(run_agent(service, project.id, 1, "壁厚改为 2.4 mm"))
    assert response["project"]["current_version"] == 2
    assert response["project"]["features"][0]["parameters"]["wall_thickness"] == 2.4
    assert response["tool_calls"][0]["tool"] == "update_feature_parameters"
    assert service.store.load(project.id).history[-1]["actor"] == "ai"


def test_parameter_locks_pause_ai_and_resume_from_current_version(service):
    project = run(service.create())
    locked, result = run(service.tool(project.id, "set_parameter_locks", 1, {
        "feature_id": "shell", "parameters": ["wall_thickness"], "locked": True,
    }))
    assert result["locked_parameters"] == ["shell.wall_thickness"]
    assert locked.current_version == 2 and locked.geometry["design_version"] == 2
    assert locked.ai_paused is True
    with pytest.raises(DesignError, match="人工接管"):
        run(run_agent(service, project.id, 2, "检查"))

    resumed = run(service.resume_ai(project.id, 2))
    assert resumed.current_version == 3 and resumed.ai_paused is False
    with pytest.raises(DesignError, match="锁定"):
        run(service.tool(project.id, "update_feature_parameters", 3,
                         {"feature_id": "shell", "parameters": {"wall_thickness": 2.4}}, actor="ai"))
    with pytest.raises(DesignError, match="锁定"):
        run(service.tool(project.id, "apply_design_changes", 3, batch_args("locked-batch", [
            {"tool": "update_feature_parameters", "arguments": {"feature_id": "shell", "parameters": {"wall_thickness": 2.4}}},
        ]), actor="ai"))
    assert service.store.load(project.id).current_version == 3

    edited, _ = run(service.tool(project.id, "update_feature_parameters", 3,
                                 {"feature_id": "shell", "parameters": {"wall_thickness": 2.4}}))
    assert edited.current_version == 4 and edited.ai_paused is True
    assert edited.locked_parameters == ["shell.wall_thickness"]
    with pytest.raises(DesignError, match="人工接管"):
        run(run_agent(service, project.id, 4, "检查"))

    response = run(run_agent(service, project.id, 4, "检查", resume=True))
    assert response["project"]["current_version"] == 5
    assert response["project"]["ai_paused"] is False


def test_manual_takeover_rejects_an_inflight_stale_model_reply(service, monkeypatch, tmp_path):
    project = run(service.create())
    update_config(tmp_path, ConfigPatch(mode="openai_compatible", model="test-model", base_url="https://model.example/v1"))

    class Reply:
        def raise_for_status(self):
            pass
        def json(self):
            return {"choices": [{"message": {"role": "assistant", "content": "旧版本答复", "tool_calls": []}}]}

    class Client:
        def __init__(self, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        async def post(self, *args, **kwargs):
            await service.tool(project.id, "update_feature_parameters", 1,
                               {"feature_id": "shell", "parameters": {"wall_thickness": 2.4}})
            return Reply()

    monkeypatch.setattr("app.agent.httpx.AsyncClient", Client)
    with pytest.raises(DesignError, match="人工接管期间"):
        run(run_agent(service, project.id, 1, "调整壁厚"))
    latest = service.store.load(project.id)
    assert latest.current_version == 2 and latest.ai_paused is True
    assert latest.features[0].parameters["wall_thickness"] == 2.4


def test_parameter_lock_rejects_unknown_feature_parameter(service):
    project = run(service.create())
    with pytest.raises(DesignError, match="当前存在的参数"):
        run(service.tool(project.id, "set_parameter_locks", 1, {
            "feature_id": "shell", "parameters": ["unlisted_parameter"], "locked": True,
        }))
    assert service.store.load(project.id).current_version == 1
