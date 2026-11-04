"""Reusable document agent facade; callers retain all file/model authority."""
from .client import DocumentAgent,DocumentAgentError,DocumentResult,Artifact
from .rendering import LibreOfficeRenderer,RenderResult
from .artifacts import DocumentArtifactStore,ArtifactHandle
from .jobs import DocumentJobs,DocumentJobRequest
from .mcp_binding import DocumentBinding,DocumentInput
from .render_errors import NativeRenderError

__all__=['DocumentAgent','DocumentAgentError','NativeRenderError','DocumentResult','Artifact','LibreOfficeRenderer','RenderResult','DocumentArtifactStore','ArtifactHandle','DocumentJobs','DocumentJobRequest','DocumentBinding','DocumentInput']
