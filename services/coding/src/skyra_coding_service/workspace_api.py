"""Workspace Management, Source Inspection & Attachment API Router.

Exposes REST endpoints under:
- /v1/projects/{project_id}/workspace/*
- /v1/conversations/{chat_id}/workspace-attachments/*
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

from skyra_file_skills.readers import FileReadError
from .auth import Principal, get_current_principal, require_controller
from .container import CodingServiceContainer
from .errors import Conflict, Denied
from .workspace_service import WorkspaceService


class WorkspaceRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    directory: str = Field(min_length=1, max_length=1024)
    request_id: Optional[str] = Field(default=None, max_length=128)


class WorkspaceAttachmentLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(min_length=1, max_length=512)
    request_id: Optional[str] = Field(default=None, max_length=128)


def get_workspace_service(request: Request) -> WorkspaceService:
    container: CodingServiceContainer = getattr(request.app.state, "container", None)
    if not container or not container.workspace_service:
        raise HTTPException(status_code=500, detail="WorkspaceService not initialized")
    return container.workspace_service


def create_workspace_router() -> APIRouter:
    router = APIRouter()

    # -------------------------------------------------------------------------
    # Workstream B: Workspace Registration & Drift Endpoints
    # -------------------------------------------------------------------------

    @router.post(
        "/v1/projects/{project_id}/workspace",
        status_code=status.HTTP_201_CREATED,
        tags=["Workspace"],
    )
    def register_workspace(
        project_id: str,
        body: WorkspaceRegisterRequest,
        principal: Principal = Depends(require_controller),
        service: WorkspaceService = Depends(get_workspace_service),
    ) -> Dict[str, Any]:
        """Register a workspace directory binding for a project."""
        try:
            return service.register_workspace(
                actor=principal.actor,
                project_id=project_id,
                directory=body.directory,
                request_id=body.request_id,
            )
        except (Conflict, ValueError) as e:
            raise HTTPException(status_code=409, detail=str(e))
        except Denied as e:
            raise HTTPException(status_code=403, detail=str(e))

    @router.get("/v1/projects/{project_id}/workspace", tags=["Workspace"])
    def get_workspace(
        project_id: str,
        principal: Principal = Depends(get_current_principal),
        service: WorkspaceService = Depends(get_workspace_service),
    ) -> Dict[str, Any]:
        """Get registered workspace information and physical directory drift status."""
        try:
            return service.get_workspace_info(actor=principal.actor, project_id=project_id)
        except (Conflict, ValueError) as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Denied as e:
            raise HTTPException(status_code=403, detail=str(e))

    @router.get("/v1/projects/{project_id}/workspace/summary", tags=["Workspace"])
    def get_workspace_summary(
        project_id: str,
        principal: Principal = Depends(get_current_principal),
        service: WorkspaceService = Depends(get_workspace_service),
    ) -> Dict[str, Any]:
        """Get high-level summary of workspace contents, languages, and manifests."""
        try:
            return service.get_project_summary(actor=principal.actor, project_id=project_id)
        except (Conflict, ValueError) as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Denied as e:
            raise HTTPException(status_code=403, detail=str(e))

    # -------------------------------------------------------------------------
    # Workstream C: File Tree, Source Reading & Search
    # -------------------------------------------------------------------------

    @router.get("/v1/projects/{project_id}/workspace/tree", tags=["Workspace"])
    def get_workspace_tree(
        project_id: str,
        subpath: str = Query(default="", max_length=256),
        max_depth: int = Query(default=5, ge=1, le=10),
        max_entries: int = Query(default=500, ge=1, le=2000),
        principal: Principal = Depends(get_current_principal),
        service: WorkspaceService = Depends(get_workspace_service),
    ) -> Dict[str, Any]:
        """Bounded recursive scan of workspace files and directories."""
        try:
            return service.get_file_tree(
                actor=principal.actor,
                project_id=project_id,
                subpath=subpath,
                max_depth=max_depth,
                max_entries=max_entries,
            )
        except FileReadError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except (Conflict, ValueError) as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Denied as e:
            raise HTTPException(status_code=403, detail=str(e))

    @router.get("/v1/projects/{project_id}/workspace/file", tags=["Workspace"])
    def read_source_file(
        project_id: str,
        path: str = Query(min_length=1, max_length=512),
        start_line: int = Query(default=1, ge=1),
        max_lines: int = Query(default=150, ge=1, le=200),
        principal: Principal = Depends(get_current_principal),
        service: WorkspaceService = Depends(get_workspace_service),
    ) -> Dict[str, Any]:
        """Safely read lines from a source file in the workspace."""
        try:
            return service.read_source_file(
                actor=principal.actor,
                project_id=project_id,
                relative_path=path,
                start_line=start_line,
                max_lines=max_lines,
            )
        except FileReadError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except (Conflict, ValueError) as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Denied as e:
            raise HTTPException(status_code=403, detail=str(e))

    @router.get("/v1/projects/{project_id}/workspace/search", tags=["Workspace"])
    def search_workspace(
        project_id: str,
        query: str = Query(min_length=1, max_length=256),
        subpath: str = Query(default="", max_length=256),
        ext: Optional[str] = Query(default=None, max_length=64),
        max_matches: int = Query(default=50, ge=1, le=200),
        is_regex: bool = Query(default=False),
        principal: Principal = Depends(get_current_principal),
        service: WorkspaceService = Depends(get_workspace_service),
    ) -> Dict[str, Any]:
        """Search filenames and text content across the workspace."""
        ext_list = [e.strip() for e in ext.split(",") if e.strip()] if ext else None
        try:
            return service.search_workspace(
                actor=principal.actor,
                project_id=project_id,
                query=query,
                subpath=subpath,
                extension_filter=ext_list,
                max_matches=max_matches,
                is_regex=is_regex,
            )
        except Conflict as e:
            msg = str(e)
            if "regex" in msg.lower() or "regular expression" in msg.lower() or "query" in msg.lower():
                raise HTTPException(status_code=400, detail=msg)
            raise HTTPException(status_code=404, detail=msg)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Denied as e:
            raise HTTPException(status_code=403, detail=str(e))

    # -------------------------------------------------------------------------
    # Workstream D: Source Intelligence & Manifests
    # -------------------------------------------------------------------------

    @router.get("/v1/projects/{project_id}/workspace/languages", tags=["Workspace"])
    def get_workspace_languages(
        project_id: str,
        principal: Principal = Depends(get_current_principal),
        service: WorkspaceService = Depends(get_workspace_service),
    ) -> Dict[str, Any]:
        """Language volume breakdown and support tier distribution."""
        try:
            return service.get_language_breakdown(actor=principal.actor, project_id=project_id)
        except (Conflict, ValueError) as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Denied as e:
            raise HTTPException(status_code=403, detail=str(e))

    @router.get("/v1/projects/{project_id}/workspace/symbols", tags=["Workspace"])
    def inspect_file_symbols(
        project_id: str,
        path: str = Query(min_length=1, max_length=512),
        principal: Principal = Depends(get_current_principal),
        service: WorkspaceService = Depends(get_workspace_service),
    ) -> Dict[str, Any]:
        """Extract classes, functions, and imports from a source file."""
        try:
            return service.inspect_file_symbols(
                actor=principal.actor,
                project_id=project_id,
                relative_path=path,
            )
        except FileReadError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except (Conflict, ValueError) as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Denied as e:
            raise HTTPException(status_code=403, detail=str(e))

    @router.get("/v1/projects/{project_id}/workspace/dependencies", tags=["Workspace"])
    def inspect_dependencies(
        project_id: str,
        principal: Principal = Depends(get_current_principal),
        service: WorkspaceService = Depends(get_workspace_service),
    ) -> Dict[str, Any]:
        """Inspect and parse project manifests across the workspace."""
        try:
            return service.inspect_dependencies(actor=principal.actor, project_id=project_id)
        except (Conflict, ValueError) as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Denied as e:
            raise HTTPException(status_code=403, detail=str(e))

    # -------------------------------------------------------------------------
    # Workstream E: Attachment & Context Integration
    # -------------------------------------------------------------------------

    @router.post(
        "/v1/conversations/{chat_id}/workspace-attachments",
        status_code=status.HTTP_201_CREATED,
        tags=["Attachments"],
    )
    def link_workspace_attachment(
        chat_id: str,
        body: WorkspaceAttachmentLinkRequest,
        principal: Principal = Depends(require_controller),
        service: WorkspaceService = Depends(get_workspace_service),
    ) -> Dict[str, Any]:
        """Link an authorized workspace file as a conversation attachment."""
        try:
            return service.link_workspace_attachment(
                actor=principal.actor,
                conversation_id=chat_id,
                relative_path=body.path,
                request_id=body.request_id,
            )
        except FileReadError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except (Conflict, ValueError) as e:
            raise HTTPException(status_code=409, detail=str(e))
        except Denied as e:
            raise HTTPException(status_code=403, detail=str(e))

    @router.get(
        "/v1/conversations/{chat_id}/workspace-attachments/{attachment_id}/freshness",
        tags=["Attachments"],
    )
    def check_attachment_freshness(
        chat_id: str,
        attachment_id: str,
        principal: Principal = Depends(get_current_principal),
        service: WorkspaceService = Depends(get_workspace_service),
    ) -> Dict[str, Any]:
        """Check whether attached file on disk matches stored sha256 (fresh, stale, missing)."""
        try:
            return service.validate_attachment_freshness(
                actor=principal.actor,
                conversation_id=chat_id,
                attachment_id=attachment_id,
            )
        except (Conflict, ValueError) as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Denied as e:
            raise HTTPException(status_code=403, detail=str(e))

    @router.get(
        "/v1/conversations/{chat_id}/project-context",
        tags=["Context"],
    )
    @router.get(
        "/v1/conversations/{chat_id}/workspace-context",
        tags=["Context"],
    )
    def get_conversation_project_context(
        chat_id: str,
        principal: Principal = Depends(get_current_principal),
        service: WorkspaceService = Depends(get_workspace_service),
    ) -> Dict[str, Any]:
        """Retrieve structured project context payload for model turns."""
        try:
            return service.build_model_turn_project_context(
                actor=principal.actor,
                conversation_id=chat_id,
            )
        except (Conflict, ValueError) as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Denied as e:
            raise HTTPException(status_code=403, detail=str(e))

    return router
