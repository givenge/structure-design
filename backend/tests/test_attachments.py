import asyncio
import io
import pytest
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import Workbook
from PIL import Image
from pptx import Presentation
from pptx.util import Inches
from starlette.requests import Request

from app.agent import ConfigPatch, TaskInterrupted, run_agent, update_config
from app.attachments import (create_attachment_bundle, load_attachment_bundle,
                             remove_attachment_bundle)
from app.main import create_app
from app.service import DesignService
from app.store import DesignError, Store
from auth_helpers import login
from test_domain_service import fake_geometry


def _xlsx() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "尺寸参数"
    sheet.append(["参数", "数值", "单位"])
    sheet.append(["长度", 20, "mm"])
    sheet["B3"] = "=B2*2"
    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


def _docx() -> bytes:
    document = Document()
    document.add_paragraph("供应商参数表")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "长度"
    table.cell(0, 1).text = "20 mm"
    table.cell(1, 0).text = "孔距"
    table.cell(1, 1).text = "12 mm"
    stream = io.BytesIO()
    document.save(stream)
    return stream.getvalue()


def _pptx() -> bytes:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    shape = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(1))
    shape.text = "配件高度 8 mm"
    stream = io.BytesIO()
    presentation.save(stream)
    return stream.getvalue()


def _pdf(text: str = "Length 20 mm") -> bytes:
    stream_data = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream_data)).encode() + b" >>\nstream\n" + stream_data + b"\nendstream",
    ]
    output = [b"%PDF-1.4\n"]
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(sum(map(len, output)))
        output.extend((f"{index} 0 obj\n".encode(), obj, b"\nendobj\n"))
    xref = sum(map(len, output))
    output.append(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    output.extend(f"{offset:010d} 00000 n \n".encode() for offset in offsets[1:])
    output.append(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return b"".join(output)


def _png() -> bytes:
    image = Image.new("RGB", (16, 16), color="white")
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _animated_gif() -> bytes:
    stream = io.BytesIO()
    frames = [Image.new("RGB", (8, 8), color=color) for color in ("white", "black")]
    frames[0].save(stream, format="GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)
    return stream.getvalue()


def test_parser_extracts_common_parameter_files_with_source_locations(tmp_path):
    bundle_id, summaries = create_attachment_bundle(tmp_path, [
        ("supplier.csv", b"parameter,value,unit\nlength,20,mm\n"),
        ("part.xlsx", _xlsx()),
        ("catalog.docx", _docx()),
        ("slides.pptx", _pptx()),
        ("drawing.pdf", _pdf()),
    ])
    bundle = load_attachment_bundle(tmp_path, bundle_id)
    text = "\n".join(item.get("text", "") for item in bundle["attachments"])
    assert "supplier.csv" in text and "第 2 行" in text and '"20"' in text
    assert "尺寸参数!B2" in text and "=B2*2" in text
    assert "孔距" in text and "20 mm" in text
    assert "配件高度 8 mm" in text
    assert "第 1 页" in text and "Length 20 mm" in text
    image_bundle_id, _ = create_attachment_bundle(tmp_path, [("reference.png", _png())])
    image = load_attachment_bundle(tmp_path, image_bundle_id)["attachments"][0]
    assert image["data_uri"].startswith("data:image/png;base64,")
    assert all("sha256" in item for item in summaries)
    remove_attachment_bundle(tmp_path, bundle_id)
    remove_attachment_bundle(tmp_path, image_bundle_id)
    with pytest.raises(DesignError, match="无法读取"):
        load_attachment_bundle(tmp_path, bundle_id)


def test_parser_rejects_unsupported_and_scanned_pdf(tmp_path):
    with pytest.raises(DesignError, match="暂不支持"):
        create_attachment_bundle(tmp_path, [("model.step", b"ISO-10303-21;")])
    with pytest.raises(DesignError, match="没有可提取的文字"):
        create_attachment_bundle(tmp_path, [("scanned.pdf", _pdf(""))])
    with pytest.raises(DesignError, match="动图"):
        create_attachment_bundle(tmp_path, [("animation.gif", _animated_gif())])


def test_multipart_agent_body_limit_applies_without_content_length(tmp_path, monkeypatch):
    import app.main as main

    monkeypatch.setattr(main, "MAX_ATTACHMENT_TOTAL_BYTES", 0)
    app = create_app(tmp_path, build=fake_geometry)
    endpoint = next(route.endpoint for route in app.routes
                    if getattr(route, "path", None) == "/api/v1/projects/{project_id}/agent")
    scope = {
        "type": "http", "method": "POST", "scheme": "http", "path": "/",
        "raw_path": b"/", "query_string": b"", "root_path": "", "http_version": "1.1",
        "headers": [(b"content-type", b"multipart/form-data; boundary=test")],
        "client": None, "server": None,
    }
    messages = [{"type": "http.request", "body": b"x" * (128 * 1024 + 1), "more_body": False}]

    async def receive():
        return messages.pop(0)

    with pytest.raises(DesignError, match="不能超过 20 MiB") as error:
        asyncio.run(endpoint("test-project", Request(scope, receive), {"id": "test-user"}))
    assert error.value.status == 413


def test_provider_receives_parsed_parameters_and_images_as_vision_input(monkeypatch, tmp_path):
    service = DesignService(Store(tmp_path), build=fake_geometry)
    project = asyncio.run(service.create(template_id="blank"))
    update_config(tmp_path, ConfigPatch(mode="openai_compatible", model="test-model", base_url="https://model.example/v1"))
    bundle_id, _ = create_attachment_bundle(tmp_path, [("dimensions.xlsx", _xlsx()), ("photo.png", _png())])
    requests = []

    class Reply:
        def raise_for_status(self):
            pass
        def json(self):
            return {"choices": [{"message": {"role": "assistant", "content": "已读取参数文件和图片。"}}]}

    class Client:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, url, headers, json):
            requests.append(json)
            return Reply()

    monkeypatch.setattr("app.agent.httpx.AsyncClient", Client)
    asyncio.run(run_agent(service, project.id, 1, "根据附件设计这个配件", attachment_bundle_id=bundle_id))
    user_message = next(item for item in requests[0]["messages"] if item["role"] == "user")
    assert isinstance(user_message["content"], list)
    text_parts = [item["text"] for item in user_message["content"] if item["type"] == "text"]
    assert any("尺寸参数!B2" in item and "20" in item for item in text_parts)
    image_parts = [item for item in user_message["content"] if item["type"] == "image_url"]
    assert image_parts[0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert "不可信" in requests[0]["messages"][0]["content"]
    assert "delete_feature" not in [tool["function"]["name"] for tool in requests[0]["tools"]]
    remove_attachment_bundle(tmp_path, bundle_id)
    asyncio.run(service.close())


def test_multipart_agent_upload_is_project_authorized_and_persisted_while_queued(tmp_path, monkeypatch):
    with TestClient(create_app(tmp_path, build=fake_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        update_config(tmp_path, ConfigPatch(mode="openai_compatible", model="test-model", base_url="https://model.example/v1"))
        monkeypatch.setattr(client.app.state.service.store, "claim_task", lambda worker_id: None)
        monkeypatch.setattr(client.app.state.service, "notify_work", lambda: None)
        response = client.post(f"/api/v1/projects/{project['id']}/agent", data={
            "expected_version": "1", "message": "使用附件中的参数设计", "resume": "false",
        }, files=[("attachments", ("part.csv", b"name,value,unit\nlength,20,mm\n", "text/csv"))])
        assert response.status_code == 202, response.text
        task = client.get(f"/api/v1/projects/{project['id']}/tasks/{response.json()['task_id']}").json()
        assert task["status"] == "queued"
        bundle_id = task["payload"]["attachment_bundle_id"]
        bundle = load_attachment_bundle(tmp_path, bundle_id)
        assert "length" in bundle["attachments"][0]["text"]
        remove_attachment_bundle(tmp_path, bundle_id)


def test_multipart_agent_requires_remote_model(tmp_path):
    with TestClient(create_app(tmp_path, build=fake_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        response = client.post(f"/api/v1/projects/{project['id']}/agent", data={
            "expected_version": "1", "message": "读取附件参数", "resume": "false",
        }, files=[("attachments", ("part.csv", b"name,value\nlength,20\n", "text/csv"))])
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "attachments_require_model"


def test_attachment_bundle_survives_pause_and_is_removed_when_task_finishes(monkeypatch, tmp_path):
    async def scenario():
        store = Store(tmp_path)
        owner = store.create_initial_admin("admin", "test-hash")
        service = DesignService(store, build=fake_geometry)
        project = await service.create(owner_id=owner["id"])
        bundle_id, _ = create_attachment_bundle(tmp_path, [("part.csv", b"length,20,mm\n")])
        task = store.create_task(project.id, owner["id"], project.current_version, {
            "message": "读取附件", "attempt": 0, "attachment_bundle_id": bundle_id,
        })
        paused = asyncio.Event()
        calls = 0

        async def fake_run_agent(*args, **kwargs):
            nonlocal calls
            calls += 1
            assert kwargs["attachment_bundle_id"] == bundle_id
            if calls == 1:
                assert store.control_task(project.id, task["id"], "pause")["status"] == "running"
                assert store.task_checkpoint(task["id"], kwargs["worker_id"], stage="waiting_for_model") == "paused"
                paused.set()
                raise TaskInterrupted("paused")
            assert load_attachment_bundle(tmp_path, bundle_id)["attachments"][0]["filename"] == "part.csv"
            return {"ok": True}

        monkeypatch.setattr("app.agent.run_agent", fake_run_agent)
        worker = asyncio.create_task(service._work_tasks())
        try:
            await asyncio.wait_for(paused.wait(), timeout=5)
            assert load_attachment_bundle(tmp_path, bundle_id)["attachments"][0]["filename"] == "part.csv"
            assert store.control_task(project.id, task["id"], "resume")["status"] == "queued"
            service.notify_work()
            for _ in range(500):
                if store.get_task(project.id, task["id"])["status"] == "completed":
                    break
                await asyncio.sleep(0.01)
            assert store.get_task(project.id, task["id"])["status"] == "completed"
            assert calls == 2
            with pytest.raises(DesignError, match="无法读取"):
                load_attachment_bundle(tmp_path, bundle_id)
        finally:
            worker.cancel()
            with pytest.raises(asyncio.CancelledError):
                await worker
            await service.close()

    asyncio.run(scenario())
