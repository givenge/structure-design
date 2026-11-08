"""Offline provider protocol coverage; this is not a real model/CAD acceptance."""
import pytest

from app.agent import ConfigPatch, run_agent, update_config
from test_domain_service import run, service


@pytest.mark.parametrize("old_system", [False, True])
def test_provider_receives_shared_section_schema_and_preserves_existing_system_message(service, tmp_path, monkeypatch, old_system):
    project = run(service.create())
    update_config(tmp_path, ConfigPatch(mode="openai_compatible", model="test-model", base_url="https://model.example/v1"))
    requests = []

    class Reply:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"role": "assistant", "content": "待设计", "tool_calls": []}}]}

    class Client:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, *args, **kwargs):
            requests.append(kwargs["json"])
            return Reply()

    monkeypatch.setattr("app.agent.httpx.AsyncClient", Client)
    state = {"messages": [{"role": "system", "content": "历史系统消息"}, {"role": "user", "content": "待设计"}]} if old_system else None
    result = run(run_agent(service, project.id, 1, "待设计", conversation_state=state))
    assert result["tool_calls"] == [] and service.store.load(project.id).current_version == 1
    request = requests[0]
    preview = next(item["function"]["parameters"] for item in request["tools"] if item["function"]["name"] == "preview_sketch")
    loop = preview["$defs"]["SketchSectionLoopRequest"]
    assert loop["additionalProperties"] is False
    assert loop["properties"]["face_references"]["minItems"] == loop["properties"]["face_references"]["maxItems"] == 4
    assert {"definition_id", "source_feature_id", "part_id", "design_version", "constraint_id", "face_references"} == set(loop["required"])
    assert "SketchSectionLoopSource" in preview["$defs"] and "SketchSectionRequest" in preview["$defs"]
    prompt = request["messages"][0]["content"]
    if old_system:
        assert prompt == "历史系统消息"
    else:
        assert "face_references逐项配对entity_id/reference_id/fingerprint" in prompt
        assert "组constraint ID是共同operation" in prompt
        assert "四LINE目标允许斜切但须横截四条实际唯一轴边的严格内部" in prompt
        assert "四LINE交线尚未实现" not in prompt
