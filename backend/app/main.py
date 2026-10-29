from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Header, Request, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import Field, ValidationError

from .agent import ConfigPatch, load_config, public_config, update_config
from .attachments import (MAX_ATTACHMENT_BYTES, MAX_ATTACHMENT_COUNT, MAX_ATTACHMENT_TOTAL_BYTES,
                          create_attachment_bundle, remove_attachment_bundle)
from .auth import AuthService
from .domain import DrawingAnnotation, FlatPattern, StrictModel
from .drawing import _same_version_analysis, create_drawing_pdf
from .dynamics import DynamicsRequest
from .artifact_files import file_record
from .bom import build_bom
from .materials import material_catalog, process_catalog
from .project_document import export_project_document
from .static_analysis import StaticAnalysisRequest
from .service import DesignService
from .store import DesignError, Store


class CreateRequest(StrictModel):
    name: str = Field(default="新结构设计", min_length=1, max_length=100)
    template_id: Literal["blank", "enclosure"] = "blank"
    request_text: str = Field(default="", max_length=12000)


class ToolRequest(StrictModel):
    tool: str
    expected_version: int = Field(ge=1)
    arguments: dict = Field(default_factory=dict)


class RestoreRequest(StrictModel):
    expected_version: int = Field(ge=1)
    version: int = Field(ge=1)


class DrawingAnnotationRequest(StrictModel):
    expected_version: int = Field(ge=1)
    annotation: DrawingAnnotation


class DrawingApprovalRequest(StrictModel):
    drawing_sha256: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    tolerance_mm: float | None = Field(default=None, gt=0, le=100)
    confirmed: Literal[True]


class AgentRequest(StrictModel):
    expected_version: int = Field(ge=1)
    message: str = Field(min_length=1, max_length=12000)
    resume: bool = False


class Credentials(StrictModel):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=256)


class LoginRequest(StrictModel):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=1, max_length=256)


class ProjectMemberRequest(StrictModel):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$")
    role: Literal["editor", "viewer"]


class ProjectArchiveRequest(StrictModel):
    archived: bool


class ResetPasswordRequest(StrictModel):
    password: str = Field(min_length=12, max_length=256)


def _remote_access_allowlist() -> tuple[set[str], set[str]]:
    origins, hosts = set(), set()
    for value in os.environ.get("STRUCTURE_ALLOWED_ORIGINS", "").split(","):
        value = value.strip()
        if not value:
            continue
        try:
            parsed = urlparse(value)
            hostname = parsed.hostname
            parsed.port
        except ValueError as exc:
            raise ValueError("STRUCTURE_ALLOWED_ORIGINS must contain valid HTTPS origins") from exc
        if (parsed.scheme != "https" or not hostname or parsed.path or parsed.query or parsed.fragment
                or parsed.username or parsed.password):
            raise ValueError("STRUCTURE_ALLOWED_ORIGINS must contain valid HTTPS origins")
        origins.add(f"https://{parsed.netloc.lower()}")
        hosts.update((parsed.netloc.lower(), hostname.lower()))
    return origins, hosts


def create_app(data_dir: Path | None = None, build=None) -> FastAPI:
    allowed_origins, allowed_remote_hosts = _remote_access_allowlist()
    directory = data_dir or Path(os.environ.get("DESIGN_DATA_DIR", Path(__file__).resolve().parents[2] / ".local-data"))
    store = Store(Path(directory))
    service = DesignService(store, build)
    auth = AuthService(store)

    @asynccontextmanager
    async def lifespan(app):
        await service.start()
        try:
            yield
        finally:
            await service.close()

    app = FastAPI(title="Structure Design API", version="1.0", lifespan=lifespan)
    app.state.service = service

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        local_hosts = ("localhost", "127.0.0.1", "::1", "testserver")
        host = (request.url.hostname or "").lower()
        request_host = request.headers.get("host", "").lower()
        if host not in local_hosts and request_host not in allowed_remote_hosts:
            return JSONResponse(status_code=403, content={"detail": {"code": "local_only", "message": "请求 Host 不在本机或可信反代白名单中"}})
        origin = request.headers.get("origin")
        if origin:
            try:
                origin_host = urlparse(origin).hostname
            except ValueError:
                origin_host = None
            if origin_host not in ("localhost", "127.0.0.1", "::1") and origin not in allowed_origins:
                return JSONResponse(status_code=403, content={"detail": {"code": "invalid_origin", "message": "拒绝非本机或未配置的来源"}})
        if request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse(status_code=403, content={"detail": {"code": "cross_site", "message": "拒绝跨站会话访问"}})
        return await call_next(request)

    def current_user(x_session_token: str | None = Header(default=None)):
        return auth.authenticate(x_session_token)

    def require_admin(user: dict = Depends(current_user)):
        if not user["is_admin"]:
            raise DesignError("admin_required", "此操作需要管理员权限", 403)
        return user

    def require_project_access(project_id: str, user: dict, *, write=False, owner=False):
        if user["is_admin"]:
            if write and store.project_archived(project_id):
                raise DesignError("project_archived", "项目已归档；请先恢复后修改", 409)
            return "admin"
        role = store.project_role(project_id, user["id"])
        if role is None:
            raise DesignError("project_forbidden", "没有此项目的访问权限", 404)
        if owner and role != "owner":
            raise DesignError("owner_required", "只有项目所有者可以管理成员", 403)
        if write and store.project_archived(project_id):
            raise DesignError("project_archived", "项目已归档；请先恢复后修改", 409)
        if write and role == "viewer":
            raise DesignError("read_only", "当前项目角色只有查看权限", 403)
        return role

    def project_reader(project_id: str, user: dict = Depends(current_user)):
        require_project_access(project_id, user)
        return user

    def project_editor(project_id: str, user: dict = Depends(current_user)):
        require_project_access(project_id, user, write=True)
        return user

    @app.exception_handler(DesignError)
    async def design_error(request, exc):
        return JSONResponse(status_code=exc.status, content={"detail": {"code": exc.code, "message": exc.message, **exc.details}})

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValidationError)
    async def validation_error(request, exc):
        errors = [{"location": list(e["loc"]), "message": e["msg"]} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": {"code": "invalid_parameters", "message": "输入参数不符合设计契约", "errors": errors}})

    @app.get("/api/v1/health")
    async def health():
        return {"status": "ok", "schema_version": "1.0", "cad_protocol_version": "1", "capability": "local_engineering_workbench", "production_validated": False}

    @app.get("/api/v1/auth/status")
    async def auth_status():
        return auth.status()

    @app.post("/api/v1/auth/setup")
    async def setup_admin(body: Credentials):
        result = auth.setup_admin(body.username, body.password)
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    @app.post("/api/v1/auth/login")
    async def login(body: LoginRequest):
        result = auth.login(body.username, body.password)
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    @app.get("/api/v1/auth/me")
    async def me(user: dict = Depends(current_user)):
        return user

    @app.post("/api/v1/auth/logout")
    async def logout(x_session_token: str | None = Header(default=None), user: dict = Depends(current_user)):
        auth.logout(x_session_token)
        return {"ok": True}

    @app.get("/api/v1/admin/users")
    async def users(user: dict = Depends(require_admin)):
        return store.users()

    @app.post("/api/v1/admin/users")
    async def create_user(body: Credentials, user: dict = Depends(require_admin)):
        return auth.create_user(body.username, body.password)

    @app.put("/api/v1/admin/users/{user_id}/password")
    async def reset_user_password(user_id: str, body: ResetPasswordRequest,
                                  x_session_token: str | None = Header(default=None),
                                  user: dict = Depends(require_admin)):
        if x_session_token is None:
            raise DesignError("unauthorized", "会话无效或已过期，请重新登录", 401)
        return auth.reset_user_password(user_id, body.password, x_session_token)

    @app.delete("/api/v1/admin/users/{user_id}")
    async def delete_user(user_id: str, user: dict = Depends(require_admin)):
        return store.delete_user(user_id)

    @app.get("/api/v1/projects")
    async def projects(user: dict = Depends(current_user)):
        return store.list_projects_for(user["id"], user["is_admin"], "1.0")

    @app.get("/api/v1/project-management")
    async def project_management(user: dict = Depends(current_user)):
        return store.list_project_management_for(user["id"], user["is_admin"])

    @app.patch("/api/v1/projects/{project_id}/archive")
    async def archive_project(project_id: str, body: ProjectArchiveRequest, user: dict = Depends(current_user)):
        require_project_access(project_id, user, owner=True)
        return store.set_project_archived(project_id, body.archived)

    @app.delete("/api/v1/projects/{project_id}")
    async def delete_project(project_id: str, user: dict = Depends(current_user)):
        require_project_access(project_id, user, owner=True)
        return store.delete_project(project_id)

    @app.get("/api/v1/catalog/materials")
    async def materials(user: dict = Depends(current_user)):
        return material_catalog()

    @app.get("/api/v1/catalog/processes")
    async def processes(user: dict = Depends(current_user)):
        return process_catalog()

    @app.post("/api/v1/projects")
    async def create(body: CreateRequest, user: dict = Depends(current_user)):
        return await service.create(body.name, owner_id=user["id"], template_id=body.template_id,
                                    request_text=body.request_text)

    @app.post("/api/v1/projects/imports/step")
    async def create_from_step(request: Request, filename: str = Query(min_length=1, max_length=128),
                               name: str | None = Query(default=None, max_length=100),
                               unit: Literal["MM", "CM", "M", "KM", "INCH", "FT", "MI", "UM", "NM"] = Query(default="MM"),
                               user: dict = Depends(current_user)):
        return await service.create_from_step(name, filename, request.stream(), unit, owner_id=user["id"])

    @app.post("/api/v1/projects/imports/json")
    async def create_from_json(request: Request, user: dict = Depends(current_user)):
        return await service.create_from_json(request.stream(), owner_id=user["id"])

    @app.get("/api/v1/projects/{project_id}")
    async def get_project(project_id: str, user: dict = Depends(project_reader)):
        return store.load(project_id)

    @app.get("/api/v1/projects/{project_id}/versions")
    async def versions(project_id: str, user: dict = Depends(project_reader)):
        return store.versions(project_id)

    @app.get("/api/v1/projects/{project_id}/versions/{version}")
    async def version(project_id: str, version: int, user: dict = Depends(project_reader)):
        return store.load(project_id, version)

    @app.post("/api/v1/projects/{project_id}/drawing-annotations")
    async def add_drawing_annotation(project_id: str, body: DrawingAnnotationRequest,
                                     user: dict = Depends(project_editor)):
        return await service.add_drawing_annotation(project_id, body.expected_version, body.annotation,
                                                    actor_user_id=user["id"])

    @app.delete("/api/v1/projects/{project_id}/drawing-annotations/{annotation_id}")
    async def delete_drawing_annotation(project_id: str, annotation_id: str,
                                        expected_version: int = Query(ge=1),
                                        user: dict = Depends(project_editor)):
        return await service.delete_drawing_annotation(project_id, expected_version, annotation_id,
                                                       actor_user_id=user["id"])

    @app.post("/api/v1/projects/{project_id}/imports/step")
    async def import_step(project_id: str, request: Request, expected_version: int = Query(ge=1),
                          filename: str = Query(min_length=1, max_length=128),
                          unit: Literal["MM", "CM", "M", "KM", "INCH", "FT", "MI", "UM", "NM"] = Query(default="MM"),
                          user: dict = Depends(project_editor)):
        project, result = await service.import_step(project_id, expected_version, filename, request.stream(), unit,
                                                   actor_user_id=user["id"])
        return {"project": project, "result": result}

    @app.get("/api/v1/projects/{project_id}/imports/{import_id}")
    async def imported_step(project_id: str, import_id: str, version: int = Query(ge=1),
                            user: dict = Depends(project_reader)):
        project = store.load(project_id, version)
        imported = next((item for item in project.step_imports if item.import_id == import_id), None)
        if imported is None:
            raise DesignError("not_found", "该版本没有此 STEP 导入源", 404)
        path = store.artifact_dir(project_id, version) / imported.file_name
        return FileResponse(path, media_type="application/step", filename=imported.original_name)

    @app.get("/api/v1/projects/{project_id}/operations")
    async def operations(project_id: str, user: dict = Depends(project_reader)):
        return store.operations(project_id)

    @app.get("/api/v1/projects/{project_id}/analyses/dynamics")
    async def dynamics_analyses(project_id: str, user: dict = Depends(project_reader)):
        return store.list_analysis_runs(project_id)

    @app.get("/api/v1/projects/{project_id}/analyses/dynamics/{run_id}")
    async def dynamics_analysis(project_id: str, run_id: str, user: dict = Depends(project_reader)):
        return store.get_analysis_run(project_id, run_id)

    @app.post("/api/v1/projects/{project_id}/analyses/dynamics")
    async def run_dynamics(project_id: str, body: DynamicsRequest, user: dict = Depends(project_editor)):
        run = await service.run_dynamics(project_id, body, user["id"])
        return JSONResponse(run.model_dump(mode="json"), status_code=202)

    @app.post("/api/v1/projects/{project_id}/analyses/dynamics/{run_id}/cancel")
    async def cancel_dynamics(project_id: str, run_id: str, user: dict = Depends(project_editor)):
        return await service.cancel_dynamics(project_id, run_id)

    @app.get("/api/v1/projects/{project_id}/analyses/static")
    async def static_analyses(project_id: str, user: dict = Depends(project_reader)):
        return store.list_analysis_runs(project_id, analysis_type="static")

    @app.get("/api/v1/projects/{project_id}/analyses/static/{run_id}")
    async def static_analysis(project_id: str, run_id: str, user: dict = Depends(project_reader)):
        return store.get_static_analysis_run(project_id, run_id)

    @app.post("/api/v1/projects/{project_id}/analyses/static")
    async def run_static(project_id: str, body: StaticAnalysisRequest, user: dict = Depends(project_editor)):
        run = await service.run_static_analysis(project_id, body, user["id"])
        return JSONResponse(run.model_dump(mode="json"), status_code=202)

    @app.post("/api/v1/projects/{project_id}/analyses/static/{run_id}/cancel")
    async def cancel_static(project_id: str, run_id: str, user: dict = Depends(project_editor)):
        await service.cancel_static_analysis(project_id, run_id)
        return store.get_static_analysis_run(project_id, run_id)

    @app.get("/api/v1/projects/{project_id}/analyses/static/{run_id}/field")
    async def static_analysis_field(project_id: str, run_id: str, user: dict = Depends(project_reader)):
        run = store.get_static_analysis_run(project_id, run_id)
        if run["status"] != "completed" or run["result"] is None:
            raise DesignError("analysis_not_completed", "静力场结果尚不可下载", 409)
        metadata = run["result"]["field_file"]
        path = store.analysis_artifact_dir(run_id) / metadata["file_name"]
        if path.is_symlink() or not path.is_file() or file_record(path) != {
                "size": metadata["size"], "sha256": metadata["sha256"]}:
            raise DesignError("invalid_artifact", "静力场文件缺失或摘要不符", 409)
        return FileResponse(path, media_type="application/octet-stream", filename="static-field.bin")

    @app.get("/api/v1/projects/{project_id}/jobs")
    async def jobs(project_id: str, user: dict = Depends(project_reader)):
        return store.list_tasks(project_id)

    @app.get("/api/v1/projects/{project_id}/tasks")
    async def tasks(project_id: str, user: dict = Depends(project_reader)):
        return store.list_tasks(project_id)

    @app.get("/api/v1/projects/{project_id}/tasks/{task_id}")
    async def task(project_id: str, task_id: str, user: dict = Depends(project_reader)):
        return store.get_task(project_id, task_id)

    @app.get("/api/v1/projects/{project_id}/tasks/{task_id}/events")
    async def task_events(project_id: str, task_id: str, after: int = Query(default=0, ge=0), user: dict = Depends(project_reader)):
        return store.task_events(project_id, task_id, after)

    async def control_task(project_id: str, task_id: str, action: str, user: dict):
        if action == "resume":
            task = store.get_task(project_id, task_id)
            if task["status"] == "paused":
                project = store.load(project_id)
                if project.ai_paused:
                    await service.resume_ai(project_id, project.current_version, actor_user_id=user["id"])
        result = store.control_task(project_id, task_id, action)
        if result["status"] == "queued":
            service.notify_work()
        elif result["status"] == "cancelled":
            remove_attachment_bundle(store.directory, result["payload"].get("attachment_bundle_id"))
        return result

    @app.post("/api/v1/projects/{project_id}/tasks/{task_id}/pause")
    async def pause_task(project_id: str, task_id: str, user: dict = Depends(project_editor)):
        return await control_task(project_id, task_id, "pause", user)

    @app.post("/api/v1/projects/{project_id}/tasks/{task_id}/cancel")
    async def cancel_task(project_id: str, task_id: str, user: dict = Depends(project_editor)):
        return await control_task(project_id, task_id, "cancel", user)

    @app.post("/api/v1/projects/{project_id}/tasks/{task_id}/resume")
    async def resume_task(project_id: str, task_id: str, user: dict = Depends(project_editor)):
        return await control_task(project_id, task_id, "resume", user)

    @app.post("/api/v1/projects/{project_id}/tools")
    async def tool(project_id: str, body: ToolRequest, user: dict = Depends(project_editor)):
        project, result = await service.tool(project_id, body.tool, body.expected_version, body.arguments, actor_user_id=user["id"])
        return {"project": project, "result": result}

    @app.post("/api/v1/projects/{project_id}/restore")
    async def restore(project_id: str, body: RestoreRequest, user: dict = Depends(project_editor)):
        return await service.restore(project_id, body.expected_version, body.version, actor_user_id=user["id"])

    @app.post("/api/v1/projects/{project_id}/agent")
    async def agent(project_id: str, request: Request, user: dict = Depends(project_editor)):
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        bundle_id = None
        uploads = []
        if content_type == "multipart/form-data":
            max_request_bytes = MAX_ATTACHMENT_TOTAL_BYTES + 128 * 1024
            content_length = request.headers.get("content-length")
            try:
                if content_length and int(content_length) > max_request_bytes:
                    raise DesignError("attachment_too_large", "附件总大小不能超过 20 MiB", 413)
            except ValueError:
                raise DesignError("invalid_agent_request", "Content-Length 无效", 400) from None
            received_bytes = 0

            async def limited_receive():
                nonlocal received_bytes
                message = await request.receive()
                received_bytes += len(message.get("body", b""))
                if received_bytes > max_request_bytes:
                    raise DesignError("attachment_too_large", "附件总大小不能超过 20 MiB", 413)
                return message

            bounded_request = Request(request.scope, receive=limited_receive)
            async with bounded_request.form(max_files=MAX_ATTACHMENT_COUNT, max_fields=3, max_part_size=12_000) as form:
                if set(form.keys()) - {"expected_version", "message", "resume", "attachments"}:
                    raise DesignError("invalid_agent_request", "附件请求包含不支持的字段", 422)
                try:
                    expected_version = int(form.get("expected_version", ""))
                    resume_value = form.get("resume", "false")
                    if resume_value not in ("true", "false"):
                        raise ValueError
                    body = AgentRequest.model_validate({
                        "expected_version": expected_version,
                        "message": form.get("message", ""),
                        "resume": resume_value == "true",
                    })
                except (ValueError, ValidationError) as exc:
                    errors = exc.errors() if isinstance(exc, ValidationError) else [{"loc": ("body",), "msg": "Invalid multipart agent request", "type": "value_error"}]
                    raise RequestValidationError(errors) from None
                files = form.getlist("attachments")
                if len(files) > MAX_ATTACHMENT_COUNT:
                    raise DesignError("invalid_attachment_count", f"一次最多上传 {MAX_ATTACHMENT_COUNT} 个附件", 422)
                total_size = 0
                for uploaded in files:
                    if not hasattr(uploaded, "read") or not isinstance(getattr(uploaded, "filename", None), str):
                        raise DesignError("invalid_attachment", "附件请求格式无效", 422)
                    content = await uploaded.read(MAX_ATTACHMENT_BYTES + 1)
                    if not content or len(content) > MAX_ATTACHMENT_BYTES:
                        raise DesignError("attachment_too_large", "每个附件必须非空且不能超过 10 MiB", 413)
                    total_size += len(content)
                    if total_size > MAX_ATTACHMENT_TOTAL_BYTES:
                        raise DesignError("attachment_too_large", "附件总大小不能超过 20 MiB", 413)
                    uploads.append((uploaded.filename, content))
        elif content_type == "application/json":
            try:
                body = AgentRequest.model_validate(await request.json())
            except (ValueError, ValidationError) as exc:
                errors = exc.errors() if isinstance(exc, ValidationError) else [{"loc": ("body",), "msg": "Invalid JSON request", "type": "value_error"}]
                raise RequestValidationError(errors) from None
        else:
            raise DesignError("unsupported_media_type", "设计助手请求必须使用 JSON 或 multipart/form-data", 415)

        project = store.assert_version(project_id, body.expected_version)
        if uploads and load_config(store.directory).mode != "openai_compatible":
            raise DesignError("attachments_require_model", "附件需要配置支持文件上下文的远程模型", 409)
        if project.ai_paused and not body.resume:
            raise DesignError("ai_paused", "人工接管已暂停 AI；请基于当前版本明确恢复后再发送指令", 409)
        task_created = False
        try:
            if uploads:
                bundle_id, _ = await asyncio.to_thread(create_attachment_bundle, store.directory, uploads)
            if body.resume:
                project = await service.resume_ai(project_id, body.expected_version, actor_user_id=user["id"])
            payload = {"message": body.message, "attempt": 0}
            if bundle_id:
                payload["attachment_bundle_id"] = bundle_id
            task = store.create_task(project_id, user["id"], project.current_version, payload,
                                     conversation=store.latest_conversation(project_id, user["id"]))
            task_created = True
            service.notify_work()
        except Exception:
            if bundle_id and not task_created:
                remove_attachment_bundle(store.directory, bundle_id)
            raise
        return JSONResponse({"task_id": task["id"], "status": task["status"]}, status_code=202,
                            headers={"Location": f"/api/v1/projects/{project_id}/tasks/{task['id']}"})

    @app.get("/api/v1/agent/config")
    async def agent_config(user: dict = Depends(require_admin)):
        return public_config(load_config(store.directory))

    @app.put("/api/v1/agent/config")
    async def set_agent_config(body: ConfigPatch, user: dict = Depends(require_admin)):
        return update_config(store.directory, body)

    @app.get("/api/v1/projects/{project_id}/members")
    async def members(project_id: str, user: dict = Depends(current_user)):
        require_project_access(project_id, user, owner=True)
        return store.project_members(project_id)

    @app.get("/api/v1/projects/{project_id}/assignable-users")
    async def assignable_project_users(project_id: str, user: dict = Depends(current_user)):
        require_project_access(project_id, user, owner=True)
        return store.project_assignable_users(project_id)

    @app.put("/api/v1/projects/{project_id}/members")
    async def set_member(project_id: str, body: ProjectMemberRequest, user: dict = Depends(current_user)):
        require_project_access(project_id, user, write=True, owner=True)
        return store.set_project_member(project_id, body.username, body.role)

    @app.delete("/api/v1/projects/{project_id}/members/{username}")
    async def remove_member(project_id: str, username: str, user: dict = Depends(current_user)):
        require_project_access(project_id, user, write=True, owner=True)
        return store.remove_project_member(project_id, username)

    @app.get("/api/v1/projects/{project_id}/bom")
    async def project_bom(project_id: str, version: int, user: dict = Depends(project_reader)):
        try:
            return build_bom(store.load(project_id, version))
        except ValueError:
            raise DesignError("invalid_mass_properties", "该版本的质量或成本超出可计算范围", 409) from None

    @app.get("/api/v1/projects/{project_id}/parts/{instance_id}/export/fdm-stl")
    async def export_fdm_part(project_id: str, instance_id: str, version: int,
                              user: dict = Depends(project_reader)):
        project = store.load(project_id, version)
        export_record = next((item for item in (project.geometry or {}).get("part_fdm_exports", [])
                              if item["instance_id"] == instance_id), None)
        if export_record is None:
            raise DesignError("part_export_missing", "该版本没有此零件的 FDM 定向 STL", 409)
        path = store.artifact_dir(project_id, version) / export_record["file_name"]
        try:
            matches = file_record(path) == {"size": export_record["size"], "sha256": export_record["sha256"]}
        except (OSError, ValueError):
            matches = False
        if not matches:
            raise DesignError("invalid_artifact", "零件 STL 与设计修订记录不一致", 409)
        return FileResponse(path, media_type="application/octet-stream",
                            filename=f"{instance_id}-v{version}.stl")

    @app.get("/api/v1/projects/{project_id}/parts/{instance_id}/export/cnc-step")
    async def export_cnc_part(project_id: str, instance_id: str, version: int,
                              user: dict = Depends(project_reader)):
        project = store.load(project_id, version)
        export_record = next((item for item in (project.geometry or {}).get("part_cnc_exports", [])
                              if item["instance_id"] == instance_id), None)
        if export_record is None:
            raise DesignError("part_export_missing", "该版本没有此零件的 CNC STEP", 409)
        path = store.artifact_dir(project_id, version) / export_record["file_name"]
        try:
            matches = file_record(path) == {"size": export_record["size"], "sha256": export_record["sha256"]}
        except (OSError, ValueError):
            matches = False
        if not matches:
            raise DesignError("invalid_artifact", "零件 STEP 与设计修订记录不一致", 409)
        return FileResponse(path, media_type="application/octet-stream",
                            filename=f"{instance_id}-v{version}.step")

    @app.get("/api/v1/projects/{project_id}/parts/{instance_id}/export/sheet-dxf")
    async def export_sheet_part_dxf(project_id: str, instance_id: str, version: int,
                                    user: dict = Depends(project_reader)):
        project = store.load(project_id, version)
        export_record = next((item for item in (project.geometry or {}).get("part_sheet_exports", [])
                              if item["instance_id"] == instance_id), None)
        pattern = export_record["flat_pattern"] if export_record else None
        if not pattern or pattern["status"] != "available":
            raise DesignError("flat_pattern_missing", "该修订没有可用的钣金零件 DXF", 409)
        path = store.artifact_dir(project_id, version) / pattern["file_name"]
        try:
            matches = file_record(path) == {"size": pattern["size"], "sha256": pattern["sha256"]}
        except (OSError, ValueError):
            matches = False
        if not matches:
            raise DesignError("invalid_artifact", "钣金零件 DXF 与设计修订记录不一致", 409)
        return FileResponse(path, media_type="application/dxf", filename=f"{instance_id}-v{version}.dxf")

    def drawing_context(project_id, version):
        project = store.load(project_id, version)
        if project.geometry is None:
            raise DesignError("geometry_missing", "当前项目尚未生成可导出的实体", 409)
        path = store.artifact_dir(project_id, version) / "model.step"
        if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
            raise DesignError("export_missing", "该修订没有可用于工程图的 STEP 实体", 409)
        try:
            step_sha256 = file_record(path)["sha256"]
        except (OSError, ValueError):
            raise DesignError("export_integrity", "该修订的 STEP 实体无法校验", 409) from None
        return (project.model_dump(mode="json"), path, step_sha256,
                _same_version_analysis(store, project_id, version, "dynamics"),
                _same_version_analysis(store, project_id, version, "static"))

    def render_drawing(context, tolerance_mm, approvals=None):
        project, path, step_sha256, dynamics, static = context
        return create_drawing_pdf(project, path, step_sha256, tolerance_mm, dynamics, static, approvals)

    @app.get("/api/v1/projects/{project_id}/export/{format}")
    async def export(project_id: str, format: str, version: int,
                     tolerance_mm: float | None = Query(default=None, gt=0, le=100),
                     user: dict = Depends(project_reader)):
        project = store.load(project_id, version)
        if format in ("step", "stl", "bom", "dxf", "pdf") and project.geometry is None:
            raise DesignError("geometry_missing", "当前项目尚未生成可导出的实体", 409)
        if format in ("step", "stl"):
            path = store.artifact_dir(project_id, version) / f"model.{format}"
            if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
                raise DesignError("export_missing", "该版本缺少真实 CAD 导出文件", 409)
            return FileResponse(path, media_type="application/octet-stream", filename=f"design-v{version}.{format}")
        if format == "dxf":
            try:
                pattern = FlatPattern.model_validate(project.geometry.get("flat_pattern"))
            except (TypeError, ValueError):
                raise DesignError("flat_pattern_missing", "该修订没有可用的已验证展开图", 409) from None
            if pattern.status != "available" or pattern.design_version != version:
                raise DesignError("flat_pattern_missing", "该修订没有可用的已验证展开图", 409)
            path = store.artifact_dir(project_id, version) / pattern.file_name
            try:
                record = file_record(path)
            except (OSError, ValueError):
                raise DesignError("export_missing", "该版本缺少真实 DXF 导出文件", 409) from None
            if record != {"size": pattern.size, "sha256": pattern.sha256}:
                raise DesignError("export_integrity", "DXF 文件与设计修订记录不一致", 409)
            return FileResponse(path, media_type="application/dxf", filename=f"design-v{version}.dxf")
        if format == "json":
            contents = export_project_document(project, store.artifact_dir(project_id, version))
            return Response(contents, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="project-v{version}.json"'})
        if format == "pdf":
            try:
                context = drawing_context(project_id, version)
                contents = render_drawing(context, tolerance_mm)
                drawing_sha256 = hashlib.sha256(contents).hexdigest()
                approvals = store.drawing_approvals(project_id, version, drawing_sha256)
                if approvals:
                    contents = render_drawing(context, tolerance_mm, approvals)
            except DesignError:
                raise
            except ValueError as exc:
                raise DesignError("drawing_unavailable", str(exc)[:500] or "工程图 PDF 生成失败", 409) from None
            except Exception:
                raise DesignError("drawing_unavailable", "工程图 PDF 生成失败；当前设计文件保持不变", 409) from None
            return Response(contents, media_type="application/pdf",
                            headers={"Content-Disposition": f'attachment; filename="design-v{version}.pdf"',
                                     "X-Drawing-Content-SHA256": drawing_sha256})
        if format == "bom":
            stream = io.StringIO()
            writer = csv.writer(stream)
            writer.writerow(["part_id", "name", "kind", "process", "material", "quantity", "design_version", "status"])
            definitions = {part.definition_id: part for part in project.part_definitions}
            instance_definitions = {instance.instance_id: instance.definition_id for instance in project.instances}
            for part in project.geometry.get("parts", []):
                definition_id = instance_definitions.get(part["part_id"], part["part_id"])
                definition = definitions.get(definition_id)
                manufacturing = definition.manufacturing if definition else None
                process = manufacturing.process if manufacturing else "未指定"
                material = manufacturing.material.grade if manufacturing else "未指定"
                values = [part["part_id"], part["name"], part["kind"], process, material, 1, version, "needs_review"]
                writer.writerow(["'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value for value in values])
            return Response("\ufeff" + stream.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="bom-v{version}.csv"'})
        raise DesignError("unsupported_export", "当前支持 STEP、STL、JSON、BOM、来源已核验的钣金 DXF 和工程图 PDF")

    @app.post("/api/v1/projects/{project_id}/drawings/{version}/approval")
    async def approve_drawing(project_id: str, version: int, body: DrawingApprovalRequest,
                              user: dict = Depends(project_editor)):
        store.assert_version(project_id, version)
        try:
            context = drawing_context(project_id, version)
            contents = render_drawing(context, body.tolerance_mm)
        except DesignError:
            raise
        except Exception as exc:
            message = str(exc)[:500] if isinstance(exc, ValueError) else "工程图 PDF 生成失败"
            raise DesignError("drawing_unavailable", message, 409) from None
        drawing_sha256 = hashlib.sha256(contents).hexdigest()
        if drawing_sha256 != body.drawing_sha256:
            raise DesignError("drawing_changed", "导出的工程图内容已变化；请重新导出后再批准", 409)
        return store.add_drawing_approval(project_id, version, user["username"], {
            "design_version": version, "scope": "design_review",
            "drawing_sha256": drawing_sha256, "step_sha256": context[2],
            "tolerance_mm": body.tolerance_mm,
        })

    return app


app = create_app()
