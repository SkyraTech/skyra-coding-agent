"""FastAPI Application Factory for Standalone Skyra Coding Agent Service."""

from __future__ import annotations



from contextlib import asynccontextmanager

import hashlib

from pathlib import Path

import sqlite3

import time

from typing import Any, Dict, List, Literal, Optional



from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response, status

from fastapi.middleware.cors import CORSMiddleware

from fastapi.responses import JSONResponse

from pydantic import BaseModel, ConfigDict, Field



from .agent_api import create_agent_router

from .auth import (

    AuthService,

    Principal,

    assert_human_decision_authority,

    get_current_principal,

    require_controller,

    require_human_reviewer,

    require_worker,

)

from .config import CodingConfig

from .container import CodingServiceContainer

from .errors import Conflict as CodingConflict, ContextLimitExceeded, Denied as CodingDenied

from .proposal_api import install_proposal_routes

from .workspace_api import create_workspace_router

from .store.coding_store import CodingStore, SCHEMA_VERSION





# -----------------------------------------------------------------------------

# Request & Response Models

# -----------------------------------------------------------------------------



class ProjectCreateRequest(BaseModel):

    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(pattern=r"^[a-zA-Z0-9_\-\.]{1,64}$")

    name: str = Field(min_length=1, max_length=256)

    mode: Literal["ask", "auto", "full", "read_only"] = "ask"

    version: int = 1

    resources: List[str] = Field(default_factory=list)





class ConversationCreateRequest(BaseModel):

    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(pattern=r"^[a-zA-Z0-9_\-\.]{1,64}$")





class TaskCreateRequest(BaseModel):

    model_config = ConfigDict(extra="forbid", strict=True)

    project: str

    action: Literal["read", "write", "execute"]

    resource: str

    payload: Dict[str, Any]

    digest: Optional[str] = None

    conversation: Optional[str] = None

    request_id: Optional[str] = None





class TaskLeaseRequest(BaseModel):

    model_config = ConfigDict(extra="forbid", strict=True)

    worker_token: Optional[str] = Field(default=None, max_length=128)

    ttl_seconds: float = Field(default=60.0, gt=0, le=300.0)





class TaskHeartbeatRequest(BaseModel):

    model_config = ConfigDict(extra="forbid", strict=True)

    worker_token: str = Field(min_length=16, max_length=128)

    ttl_seconds: float = Field(default=300.0, gt=0, le=86400)





class ApprovalDecisionRequest(BaseModel):

    model_config = ConfigDict(extra="forbid", strict=True)

    decision: Literal["approved", "rejected"]

    decided_by: Optional[str] = None  # If provided, MUST match authenticated principal

    request_id: Optional[str] = None





class DeliveryCreateRequest(BaseModel):

    model_config = ConfigDict(extra="forbid", strict=True)

    task_id: str

    proposal_id: str

    project: str

    digest: str = Field(pattern=r"^[a-f0-9]{64}$")

    target_dir: str

    request_id: str = Field(min_length=1, max_length=128)

    files: List[Dict[str, Any]]

    approval_id: Optional[str] = None





class DeliveryExecuteRequest(BaseModel):

    model_config = ConfigDict(extra="forbid", strict=True)

    worker_token: str

    approval_id: str





class DevSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    actor: str = Field(min_length=1, max_length=64)
    role: Literal["controller", "human_reviewer", "worker"] = "controller"
    expires_in_seconds: Optional[int] = Field(default=None, ge=1, le=86400)


class MessageCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    content: str = Field(min_length=1, max_length=65536)
    role: Literal["user", "assistant", "tool"] = "user"
    request_id: Optional[str] = Field(default=None, max_length=128)
    actor: Optional[str] = Field(default=None, max_length=64)





class RevokeTokenRequest(BaseModel):

    model_config = ConfigDict(extra="forbid", strict=True)

    token: Optional[str] = None





# -----------------------------------------------------------------------------

# Application Factory

# -----------------------------------------------------------------------------



def create_app(

    config: Optional[CodingConfig] = None,

    store: Optional[CodingStore] = None,

    auth_service: Optional[AuthService] = None,

    container: Optional[CodingServiceContainer] = None,

) -> FastAPI:

    """Create and configure a standalone FastAPI application for Skyra Coding Agent."""



    # 1. Resolve container and configuration

    if container is None:

        container = CodingServiceContainer.create(

            config=config,

            store=store,

            auth_service=auth_service,

        )



    cfg = container.config

    app_store = container.store

    app_auth = container.auth_service



    # 2. Register lifespan for clean initialization and shutdown

    @asynccontextmanager

    async def lifespan(app: FastAPI):

        # Validate schema on startup

        try:

            ver = app_store.db.execute("PRAGMA user_version").fetchone()[0]

            if ver != SCHEMA_VERSION:

                raise RuntimeError(f"Expected schema version {SCHEMA_VERSION}, found {ver}")

            app.state.ready = True

        except Exception as e:

            app.state.ready = False

            raise RuntimeError(f"Startup check failed: {e}") from e



        yield



        # Clean shutdown

        app.state.ready = False

        container.close()



    # 3. Create FastAPI instance

    app = FastAPI(

        title=cfg.title,

        version=cfg.version,

        lifespan=lifespan,

        docs_url="/docs",

        openapi_url="/openapi.json",

    )



    # Attach state references

    app.state.container = container

    app.state.config = cfg

    app.state.store = app_store

    app.state.auth_service = app_auth

    app.state.ready = False



    # 4. Explicit Trusted Origins CORS Middleware for local standalone client

    # Restrict cross-origin access strictly to explicitly configured trusted origins (Section 4 P0)

    app.add_middleware(

        CORSMiddleware,

        allow_origins=cfg.trusted_origins,

        allow_credentials=True,

        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],

        allow_headers=["Authorization", "X-Skyra-Token", "X-Worker-Lease-Token", "Content-Type", "Accept"],

    )



    # 5. Standard Exception Handlers

    @app.exception_handler(ContextLimitExceeded)

    async def context_limit_handler(request: Request, exc: ContextLimitExceeded):

        return JSONResponse(status_code=413, content={"error": "Payload Too Large", "detail": str(exc)})



    @app.exception_handler(CodingDenied)

    async def denied_handler(request: Request, exc: CodingDenied):

        return JSONResponse(status_code=403, content={"error": "Denied", "detail": str(exc)})



    @app.exception_handler(CodingConflict)

    async def conflict_handler(request: Request, exc: CodingConflict):

        return JSONResponse(status_code=409, content={"error": "Conflict", "detail": str(exc)})



    @app.exception_handler(ValueError)

    async def value_error_handler(request: Request, exc: ValueError):

        return JSONResponse(status_code=400, content={"error": "Bad Request", "detail": str(exc)})



    @app.exception_handler(sqlite3.Error)

    async def sqlite_error_handler(request: Request, exc: sqlite3.Error):

        return JSONResponse(status_code=503, content={"error": "Database Error", "detail": "Storage unavailable"})



    # 5. Middleware for Principal Resolution & Request Timing

    @app.middleware("http")

    async def auth_and_timing_middleware(request: Request, call_next):

        start_time = time.time()

        # Resolve principal for request if possible

        try:

            principal = app_auth.resolve_request(request)

            if principal is not None:

                request.state.principal = principal

        except HTTPException as he:

            return JSONResponse(status_code=he.status_code, content={"detail": he.detail})



        response = await call_next(request)

        process_time = time.time() - start_time

        response.headers["X-Process-Time"] = f"{process_time:.4f}"

        return response



    # 6. System & Health Endpoints

    @app.get("/health", tags=["System"])

    @app.get("/healthz", tags=["System"])

    @app.get("/live", tags=["System"])

    @app.get("/v1/health", tags=["System"])

    def get_health():

        return {"status": "ok", "ready": True, "service": "skyra-coding-agent", "version": cfg.version, "database": "connected"}



    @app.get("/ready", tags=["System"])

    def get_readiness():

        if not getattr(app.state, "ready", False):

            raise HTTPException(status_code=503, detail="Service not ready")

        if getattr(app_store, "_closed", False):

            raise HTTPException(status_code=503, detail="Persistence store closed")

        return {"status": "ready", "database": "connected", "version": SCHEMA_VERSION}



    # Auth Endpoints for Local Development & Session Management

    @app.post("/v1/auth/dev-session", tags=["Auth"])

    def create_dev_session(body: DevSessionRequest):
        p, token = app_auth.create_principal(
            actor=body.actor,
            role=body.role,
            expires_in_seconds=body.expires_in_seconds,
        )
        return {
            "token": token,
            "actor": p.actor,
            "role": p.role,
            "token_sha256": p.token_sha256,
            "expires_at": p.expires_at,
        }



    @app.get("/v1/auth/session", tags=["Auth"])

    def get_session(principal: Principal = Depends(get_current_principal)):

        return {

            "actor": principal.actor,

            "role": principal.role,

            "token_sha256": principal.token_sha256,

        }



    @app.post("/v1/auth/revoke", tags=["Auth"])

    def revoke_session(request: Request, body: Optional[RevokeTokenRequest] = None):

        target_token = None

        if body and body.token:

            target_token = body.token

        else:

            auth_header = request.headers.get("Authorization", "").strip()

            if auth_header.startswith("Bearer "):

                target_token = auth_header[7:].strip()

            elif request.headers.get("X-Skyra-Token"):

                target_token = request.headers.get("X-Skyra-Token").strip()

        if not target_token:

            raise HTTPException(status_code=400, detail="No token provided to revoke")

        revoked = app_auth.revoke_token(target_token)

        return {"revoked": revoked}



    # 7. Project Endpoints

    @app.post("/v1/projects", status_code=status.HTTP_201_CREATED, tags=["Projects"])

    def create_project(body: ProjectCreateRequest, principal: Principal = Depends(require_controller)):

        pid = app_store.create_project(

            actor=principal.actor,

            name=body.name,

            project_id=body.id,

        )

        mapped_mode = "full" if body.mode == "auto" else body.mode

        if mapped_mode != "read_only" or body.resources:

            app_store.set_policy(actor=principal.actor, project_id=pid, mode=mapped_mode, resources=body.resources)

        return app_store.get_project(actor=principal.actor, project_id=pid)



    @app.get("/v1/projects", tags=["Projects"])

    def list_projects(principal: Principal = Depends(get_current_principal)):

        return app_store.list_projects(actor=principal.actor)



    @app.get("/v1/projects/{project_id}", tags=["Projects"])

    def get_project(project_id: str, principal: Principal = Depends(get_current_principal)):

        try:

            p = app_store.get_project(actor=principal.actor, project_id=project_id)

            if not p:

                raise HTTPException(status_code=404, detail="Project not found")

            return p

        except CodingDenied:

            raise HTTPException(status_code=404, detail="Project not found")



    # 8. Conversation Endpoints

    @app.post("/v1/projects/{project_id}/conversations", status_code=status.HTTP_201_CREATED, tags=["Conversations"])

    def create_conversation(project_id: str, body: ConversationCreateRequest, principal: Principal = Depends(require_controller)):

        cid = app_store.create_conversation(actor=principal.actor, project_id=project_id, conversation_id=body.id)

        return {"id": cid, "project": project_id}



    @app.get("/v1/projects/{project_id}/conversations", tags=["Conversations"])

    def list_conversations(project_id: str, principal: Principal = Depends(get_current_principal)):

        try:

            convs = app_store.list_conversations(actor=principal.actor, project_id=project_id)

        except CodingDenied:

            raise HTTPException(status_code=404, detail="Project not found")

        results = []

        for c in convs:

            cid = c["id"]

            msg_count = 0

            title = f"Chat {cid[:8]}"

            try:

                c_row = app_store.db.execute("SELECT COUNT(*) as cnt FROM messages WHERE conversation=?", (cid,)).fetchone()
                if c_row and c_row["cnt"] > 0:
                    msg_count = c_row["cnt"]
                else:
                    turn_cnt = app_store.db.execute(
                        "SELECT (COUNT(CASE WHEN user_message IS NOT NULL THEN 1 END) + COUNT(CASE WHEN assistant_message IS NOT NULL THEN 1 END)) as cnt FROM model_turns WHERE conversation=?",
                        (cid,),
                    ).fetchone()
                    if turn_cnt and turn_cnt["cnt"] > 0:
                        msg_count = turn_cnt["cnt"]



                first_msg = app_store.db.execute(

                    "SELECT content FROM messages WHERE conversation=? AND role='user' ORDER BY id ASC LIMIT 1",

                    (cid,)

                ).fetchone()

                if first_msg and first_msg["content"]:

                    raw_content = first_msg["content"].strip().replace("\n", " ")

                    title = (raw_content[:45] + "…") if len(raw_content) > 45 else raw_content

                else:

                    first_turn = app_store.db.execute(

                        "SELECT prompt FROM model_turns WHERE conversation=? ORDER BY id ASC LIMIT 1",

                        (cid,)

                    ).fetchone()

                    if first_turn and first_turn["prompt"]:

                        raw_content = first_turn["prompt"].strip().replace("\n", " ")

                        title = (raw_content[:45] + "…") if len(raw_content) > 45 else raw_content

            except Exception:

                pass

            results.append({

                "id": cid,

                "project": project_id,

                "title": title,

                "message_count": msg_count,

            })

        return results



    @app.post("/v1/projects/{project_id}/chat-catalog", tags=["Conversations"])

    def chat_catalog(project_id: str, body: dict = Body(default={}), principal: Principal = Depends(get_current_principal)):

        try:

            convs = app_store.list_conversations(actor=principal.actor, project_id=project_id)

        except CodingDenied:

            raise HTTPException(status_code=404, detail="Project not found")

        chat_list = []

        for c in convs:

            cid = c["id"]

            msg_count = 0

            title = f"Chat {cid[:8]}"

            try:

                c_row = app_store.db.execute("SELECT COUNT(*) as cnt FROM messages WHERE conversation=?", (cid,)).fetchone()
                if c_row and c_row["cnt"] > 0:
                    msg_count = c_row["cnt"]
                else:
                    turn_cnt = app_store.db.execute(
                        "SELECT (COUNT(CASE WHEN user_message IS NOT NULL THEN 1 END) + COUNT(CASE WHEN assistant_message IS NOT NULL THEN 1 END)) as cnt FROM model_turns WHERE conversation=?",
                        (cid,),
                    ).fetchone()
                    if turn_cnt and turn_cnt["cnt"] > 0:
                        msg_count = turn_cnt["cnt"]



                first_msg = app_store.db.execute(

                    "SELECT content FROM messages WHERE conversation=? AND role='user' ORDER BY id ASC LIMIT 1",

                    (cid,)

                ).fetchone()

                if first_msg and first_msg["content"]:

                    raw_content = first_msg["content"].strip().replace("\n", " ")

                    title = (raw_content[:45] + "…") if len(raw_content) > 45 else raw_content

                else:

                    first_turn = app_store.db.execute(

                        "SELECT prompt FROM model_turns WHERE conversation=? ORDER BY id ASC LIMIT 1",

                        (cid,)

                    ).fetchone()

                    if first_turn and first_turn["prompt"]:

                        raw_content = first_turn["prompt"].strip().replace("\n", " ")

                        title = (raw_content[:45] + "…") if len(raw_content) > 45 else raw_content

            except Exception:

                pass

            chat_list.append({

                "id": cid,

                "title": title,

                "pinned": False,

                "archived": False,

                "message_count": msg_count,

                "updated": int(time.time()),

            })

        return {

            "project_id": project_id,

            "has_more": False,

            "chats": chat_list,

        }



    @app.get("/v1/projects/{project_id}/chats/{session}", tags=["Conversations"])

    def get_project_chat(project_id: str, session: str, principal: Principal = Depends(get_current_principal)):

        try:

            conv_project = app_store.verify_conversation(actor=principal.actor, conversation_id=session)

            if conv_project != project_id:

                raise HTTPException(status_code=404, detail="Conversation not found in project")

        except CodingDenied:

            raise HTTPException(status_code=404, detail="Conversation not found")

        msg_count = 0

        title = f"Chat {session[:8]}"

        try:

            c_row = app_store.db.execute("SELECT COUNT(*) as cnt FROM messages WHERE conversation=?", (session,)).fetchone()
            if c_row and c_row["cnt"] > 0:
                msg_count = c_row["cnt"]
            else:
                turn_cnt = app_store.db.execute(
                    "SELECT (COUNT(CASE WHEN user_message IS NOT NULL THEN 1 END) + COUNT(CASE WHEN assistant_message IS NOT NULL THEN 1 END)) as cnt FROM model_turns WHERE conversation=?",
                    (session,),
                ).fetchone()
                if turn_cnt and turn_cnt["cnt"] > 0:
                    msg_count = turn_cnt["cnt"]

            first_msg = app_store.db.execute(

                "SELECT content FROM messages WHERE conversation=? AND role='user' ORDER BY id ASC LIMIT 1",

                (session,)

            ).fetchone()

            if first_msg and first_msg["content"]:

                raw_content = first_msg["content"].strip().replace("\n", " ")

                title = (raw_content[:45] + "…") if len(raw_content) > 45 else raw_content

        except Exception:

            pass

        return {

            "project_id": project_id,

            "chat": {

                "id": session,

                "title": title,

                "pinned": False,

                "archived": False,

                "message_count": msg_count,

                "updated": int(time.time()),

            }

        }



    @app.get("/v1/conversations/{chat_id}", tags=["Conversations"])
    def get_conversation(chat_id: str, principal: Principal = Depends(get_current_principal)):
        c_row = app_store.db.execute("SELECT project FROM conversations WHERE id=?", (chat_id,)).fetchone()
        if not c_row:
            raise HTTPException(status_code=404, detail="Conversation not found")
        try:
            c = app_store.get_conversation(actor=principal.actor, conversation_id=chat_id)
            if not c:
                raise HTTPException(status_code=404, detail="Conversation not found")
            return c
        except CodingDenied:
            raise HTTPException(status_code=403, detail="Forbidden: unauthorized to access conversation")

    @app.get("/v1/conversations/{chat_id}/messages", tags=["Conversations"])
    def get_conversation_messages(
        chat_id: str,
        limit: int = Query(default=100, ge=1, le=500),
        before_id: Optional[int] = Query(default=None, ge=1),
        principal: Principal = Depends(get_current_principal),
    ):
        c_row = app_store.db.execute("SELECT project FROM conversations WHERE id=?", (chat_id,)).fetchone()
        if not c_row:
            raise HTTPException(status_code=404, detail="Conversation not found")
        try:
            app_store.verify_conversation(actor=principal.actor, conversation_id=chat_id)
        except CodingDenied:
            raise HTTPException(status_code=404, detail="Conversation not found")

        if before_id is not None:
            rows = app_store.db.execute(
                "SELECT id, role, content FROM messages WHERE conversation = ? AND id < ? ORDER BY id ASC LIMIT ?",
                (chat_id, before_id, limit),
            ).fetchall()
        else:
            rows = app_store.db.execute(
                "SELECT id, role, content FROM messages WHERE conversation = ? ORDER BY id ASC LIMIT ?",
                (chat_id, limit),
            ).fetchall()
        return [{"id": r["id"], "role": r["role"], "content": r["content"]} for r in rows]

    @app.post("/v1/conversations/{chat_id}/messages", tags=["Conversations"])
    def post_conversation_message(
        chat_id: str,
        body: MessageCreateRequest,
        principal: Principal = Depends(get_current_principal),
    ):
        if body.actor and body.actor != principal.actor:
            raise HTTPException(
                status_code=403,
                detail=f"Actor mismatch: payload actor '{body.actor}' does not match authenticated token actor '{principal.actor}'",
            )
        c_row = app_store.db.execute("SELECT project FROM conversations WHERE id=?", (chat_id,)).fetchone()
        if not c_row:
            raise HTTPException(status_code=404, detail="Conversation not found")
        try:
            app_store.verify_conversation(actor=principal.actor, conversation_id=chat_id)
        except CodingDenied:
            raise HTTPException(status_code=403, detail="Forbidden: unauthorized to append to this conversation")

        import uuid
        req_id = body.request_id or f"msg_{uuid.uuid4().hex[:16]}"
        try:
            msg_id = app_store.append_message(
                actor=principal.actor,
                conversation_id=chat_id,
                role=body.role,
                content=body.content,
                request_id=req_id,
            )
            return {"id": msg_id, "conversation_id": chat_id, "role": body.role, "actor": principal.actor, "request_id": req_id}
        except CodingConflict as ce:
            raise HTTPException(status_code=409, detail=str(ce))
        except CodingDenied as cd:
            raise HTTPException(status_code=403, detail=str(cd))



    @app.get("/v1/conversations/{conversation_id}/review-history", tags=["Agent Execution"])

    def get_conversation_reviews_alias(

        conversation_id: str,

        principal: Principal = Depends(get_current_principal),

    ):

        if not container.agent_service:

            return []

        try:

            return container.agent_service.get_conversation_reviews(actor=principal.actor, conversation_id=conversation_id)

        except CodingDenied as cd:

            raise HTTPException(status_code=403, detail=str(cd))

        except Exception as e:

            raise HTTPException(status_code=500, detail=str(e))



    # 9. Proposal Listing Endpoint (plus install existing proposal routes)

    @app.get("/v1/conversations/{chat_id}/proposals", tags=["Proposals"])

    def list_proposals(chat_id: str, principal: Principal = Depends(get_current_principal)):

        # Verify access to conversation

        try:

            app_store.get_conversation(actor=principal.actor, conversation_id=chat_id)

        except CodingDenied:

            raise HTTPException(status_code=404, detail="Conversation not found")

        rows = app_store.db.execute(

            "SELECT * FROM coding_proposals WHERE conversation = ? ORDER BY created ASC",

            (chat_id,)

        ).fetchall()

        return [dict(r) for r in rows]



    @app.get("/v1/conversations/{chat_id}/review-history", tags=["Review History"])

    def get_conversation_review_history(chat_id: str, principal: Principal = Depends(get_current_principal)):

        """Retrieve authoritative review decision history for a conversation without synthetic user messages."""

        if not container.agent_service:

            raise HTTPException(status_code=503, detail="Agent service unavailable")

        try:

            return container.agent_service.get_conversation_reviews(actor=principal.actor, conversation_id=chat_id)

        except CodingDenied as cd:

            raise HTTPException(status_code=403, detail=str(cd))

        except Exception as e:

            raise HTTPException(status_code=500, detail=str(e))



    # Install existing proposal review, delivery review and recovery routes

    install_proposal_routes(app, app_store, worker=None, credentials=())



    # Install workspace management, source inspection, and attachment routes (C-06)

    app.include_router(create_workspace_router())



    # Install coding agent execution, progress streaming, and tool registry routes (C-08)

    if container.agent_service:

        app.include_router(create_agent_router(container.agent_service))



    # 10. Task Queue Endpoints

    @app.post("/v1/tasks", status_code=status.HTTP_201_CREATED, tags=["Tasks"])

    def queue_task(body: TaskCreateRequest, principal: Principal = Depends(require_controller)):

        task_id = app_store.create_coding_task(

            actor=principal.actor,

            project_id=body.project,

            action=body.action,

            resource=body.resource,

            payload=body.payload,

            conversation_id=body.conversation,

            request_id=body.request_id,

        )

        task = app_store.get_coding_task(actor=principal.actor, task_id=task_id)

        return task



    @app.get("/v1/tasks", tags=["Tasks"])

    def list_tasks(

        project: Optional[str] = None,

        state: Optional[str] = None,

        principal: Principal = Depends(get_current_principal),

    ):

        if project:

            rows = app_store.list_coding_tasks(actor=principal.actor, project_id=project, state=state)

        else:

            projs = app_store.list_projects(actor=principal.actor)

            rows = []

            for p in projs:

                rows.extend(app_store.list_coding_tasks(actor=principal.actor, project_id=p["id"], state=state))

        # Authoritatively redact raw lease secrets from all list responses (Section 6 P0)

        for r in rows:

            r["lease_token"] = None

        return rows



    @app.get("/v1/tasks/{task_id}", tags=["Tasks"])

    def get_task(task_id: str, request: Request, principal: Principal = Depends(get_current_principal)):

        task_row = app_store.db.execute(

            "SELECT t.*, p.owner FROM coding_tasks t JOIN projects p ON t.project = p.id WHERE t.id = ?",

            (task_id,),

        ).fetchone()

        if not task_row:

            raise HTTPException(status_code=404, detail="Task not found")

        if principal.role not in ("worker", "human_reviewer") and task_row["owner"] != principal.actor:

            raise HTTPException(status_code=404, detail="Task not found")



        caller_lease_token = request.headers.get("X-Worker-Lease-Token") or request.query_params.get("lease_token")

        now = app_store.clock()

        is_active_lease_holder = (

            principal.role == "worker"

            and task_row["lease_token"] is not None

            and task_row["lease_until"] is not None

            and task_row["lease_until"] > now

            and caller_lease_token == task_row["lease_token"]

        )

        task = app_store.get_coding_task(

            actor=task_row["owner"],

            task_id=task_id,

            include_token=is_active_lease_holder,

        )

        if not is_active_lease_holder:

            task["lease_token"] = None

        return task



    @app.post("/v1/tasks/{task_id}/lease", tags=["Tasks"])

    def lease_task(task_id: str, body: TaskLeaseRequest, principal: Principal = Depends(require_worker)):

        task_row = app_store.db.execute(

            "SELECT t.*, p.owner FROM coding_tasks t JOIN projects p ON t.project = p.id WHERE t.id = ?",

            (task_id,),

        ).fetchone()

        if not task_row:

            raise HTTPException(status_code=404, detail="Task not found")

        ttl = body.ttl_seconds if body.ttl_seconds is not None else 60.0

        ttl = max(1.0, min(float(ttl), 300.0))

        t = app_store.start_coding_task(

            actor=task_row["owner"],

            task_id=task_id,

            lease_seconds=ttl,

        )

        return t



    @app.post("/v1/tasks/{task_id}/heartbeat", tags=["Tasks"])

    def heartbeat_task(task_id: str, body: TaskHeartbeatRequest, principal: Principal = Depends(require_worker)):

        task_row = app_store.db.execute(

            "SELECT t.*, p.owner FROM coding_tasks t JOIN projects p ON t.project = p.id WHERE t.id = ?",

            (task_id,),

        ).fetchone()

        if not task_row:

            raise HTTPException(status_code=404, detail="Task not found")

        ttl = body.ttl_seconds if body.ttl_seconds is not None else 60.0

        ttl = max(1.0, min(float(ttl), 300.0))

        app_store.heartbeat_coding_task(

            actor=task_row["owner"],

            task_id=task_id,

            lease_token=body.worker_token,

            extension_seconds=ttl,

        )

        return {"status": "ok", "task_id": task_id}



    @app.post("/v1/tasks/{task_id}/cancel", tags=["Tasks"])

    def cancel_task(task_id: str, principal: Principal = Depends(require_controller)):

        t = app_store.cancel_coding_task(actor=principal.actor, task_id=task_id)

        return t



    # 11. Human Approval Endpoints (Mandatory P0 Boundary)

    @app.get("/v1/approvals", tags=["Approvals"])

    def list_approvals(project: Optional[str] = None, principal: Principal = Depends(require_human_reviewer)):

        if principal.role == "human_reviewer":

            if project:

                rows = app_store.db.execute(

                    "SELECT * FROM coding_approvals WHERE project = ? AND state = 'pending' ORDER BY created ASC",

                    (project,),

                ).fetchall()

            else:

                rows = app_store.db.execute(

                    "SELECT * FROM coding_approvals WHERE state = 'pending' ORDER BY created ASC"

                ).fetchall()

            return [app_store._format_coding_approval(r) for r in rows]

        if project:

            return app_store.list_coding_approvals(actor=principal.actor, project_id=project, state="pending")

        projs = app_store.list_projects(actor=principal.actor)

        apprs = []

        for p in projs:

            apprs.extend(app_store.list_coding_approvals(actor=principal.actor, project_id=p["id"], state="pending"))

        return apprs



    @app.get("/v1/approvals/{approval_id}", tags=["Approvals"])

    def get_approval(approval_id: str, principal: Principal = Depends(require_human_reviewer)):

        row = app_store.db.execute(

            "SELECT a.*, p.owner FROM coding_approvals a JOIN projects p ON a.project = p.id WHERE a.id = ?",

            (approval_id,),

        ).fetchone()

        if not row:

            raise HTTPException(status_code=404, detail="Approval not found")

        if principal.role != "human_reviewer" and row["owner"] != principal.actor:

            raise HTTPException(status_code=403, detail="Forbidden")

        return app_store.get_coding_approval(actor=row["owner"], approval_id=approval_id)



    @app.post("/v1/approvals/{approval_id}/decision", tags=["Approvals"])

    def decide_approval(

        approval_id: str,

        body: ApprovalDecisionRequest,

        principal: Principal = Depends(require_human_reviewer),

    ):

        # Enforce that decided_by is strictly derived from authenticated principal

        if body.decided_by is not None and body.decided_by != principal.actor:

            raise HTTPException(

                status_code=403,

                detail="Impersonation prohibited: decided_by cannot differ from authenticated principal",

            )

        row = app_store.db.execute(

            "SELECT a.*, p.owner FROM coding_approvals a JOIN projects p ON a.project = p.id WHERE a.id = ?",

            (approval_id,),

        ).fetchone()

        if not row:

            raise HTTPException(status_code=404, detail="Approval not found")

        if principal.role != "human_reviewer" and row["owner"] != principal.actor:

            raise HTTPException(status_code=403, detail="Foreign-project controller cannot decide approval")



        app_store.decide_coding_approval(

            actor=row["owner"],

            approval_id=approval_id,

            approve=(body.decision == "approved"),

            decided_by=principal.actor,

        )

        return app_store.get_coding_approval(actor=row["owner"], approval_id=approval_id)



    # 12. Delivery & Recovery Endpoints (Gated to Synthetic Workspaces)

    @app.post("/v1/deliveries", status_code=status.HTTP_201_CREATED, tags=["Deliveries"])

    def create_delivery(body: DeliveryCreateRequest, principal: Principal = Depends(require_controller)):

        # P0 Validation: Gated strictly to synthetic test workspaces

        synth_root = cfg.synthetic_workspace_root

        target_path = Path(body.target_dir).resolve()

        if synth_root is not None:

            synth_root_resolved = Path(synth_root).resolve()

            if not str(target_path).startswith(str(synth_root_resolved)):

                raise HTTPException(

                    status_code=403,

                    detail="Delivery targets outside authorized synthetic workspace root are prohibited",

                )

        elif not cfg.allow_synthetic_delivery:

            raise HTTPException(

                status_code=403,

                detail="Synthetic delivery is disabled in configuration",

            )



        appr_id = body.approval_id

        if not appr_id:

            appr_row = app_store.db.execute(

                "SELECT id FROM coding_approvals WHERE task = ? AND project = ? ORDER BY rowid DESC LIMIT 1",

                (body.task_id, body.project)

            ).fetchone()

            if appr_row:

                appr_id = appr_row["id"]

            else:

                appr_id = "0" * 32



        deliv = app_store.create_delivery(

            actor=principal.actor,

            project_id=body.project,

            task_id=body.task_id,

            approval_id=appr_id,

            request_id=body.request_id,

            delivery_sha256=body.digest,

            files=body.files,

            workspace=str(target_path),

        )

        return deliv



    @app.get("/v1/deliveries/{delivery_id}", tags=["Deliveries"])

    def get_delivery(delivery_id: str, principal: Principal = Depends(get_current_principal)):

        try:

            deliv = app_store.get_delivery(actor=principal.actor, delivery_id=delivery_id)

            if not deliv:

                raise HTTPException(status_code=404, detail="Delivery not found")

            return deliv

        except CodingDenied:

            raise HTTPException(status_code=404, detail="Delivery not found")



    @app.get("/v1/deliveries", tags=["Deliveries"])

    def list_deliveries(project: Optional[str] = None, principal: Principal = Depends(get_current_principal)):

        if project:

            return app_store.list_deliveries(actor=principal.actor, project_id=project)

        projs = app_store.list_projects(actor=principal.actor)

        delivs = []

        for p in projs:

            delivs.extend(app_store.list_deliveries(actor=principal.actor, project_id=p["id"]))

        return delivs



    @app.post("/v1/deliveries/{delivery_id}/reconcile", tags=["Deliveries"])

    def reconcile_delivery(delivery_id: str, principal: Principal = Depends(require_controller)):

        recon = app_store.reconcile_delivery(actor=principal.actor, delivery_id=delivery_id)

        return recon



    return app

