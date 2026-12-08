"""Safe Read-Only Tool Registry & Execution Engine for Skyra Coding Agent.

In accordance with SKYRA-C-08 Workstream D:
- Allowlisted typed tool registry utilizing existing safe WorkspaceService.
- Strict path confinement, traversal rejection, and size boundaries.
- Full provenance tracking (SHA-256 hashes, line ranges, timestamps).
- Prompt-injection defense: all repository/file content isolated in structured tool observation blocks.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import re
import time
from typing import Any, Callable, Dict, List, Optional

from .errors import Denied as CodingDenied
from .model_adapter import ToolDefinition
from .workspace_service import WorkspaceService


# -----------------------------------------------------------------------------
# Tool Observation & Provenance
# -----------------------------------------------------------------------------

@dataclass
class ToolObservation:
    tool_name: str
    requested_resource: str
    actual_resource: str
    source_sha256: Optional[str] = None
    timestamp: float = field(default_factory=time.time)
    start_line: Optional[int] = None
    end_line: Optional[int] = None
    truncated: bool = False
    content: str = ""
    error: Optional[str] = None

    def to_model_content(self) -> str:
        """Format observation with tamper-evident provenance boundaries for model context."""
        meta = [
            f'tool="{self.tool_name}"',
            f'resource="{self.actual_resource}"',
        ]
        if self.source_sha256:
            meta.append(f'sha256="{self.source_sha256}"')
        if self.start_line is not None and self.end_line is not None:
            meta.append(f'lines="{self.start_line}-{self.end_line}"')
        if self.truncated:
            meta.append('truncated="true"')
        if self.error:
            meta.append(f'error="{self.error}"')

        attr_str = " ".join(meta)
        return (
            f"<tool_observation {attr_str}>\n"
            f"{self.content}\n"
            f"</tool_observation>"
        )


def validate_tool_arguments(parameters_schema: Dict[str, Any], arguments: Any) -> Optional[str]:
    """Authoritative JSON schema validator for tool arguments derived from ToolDefinition.parameters.
    
    Validates:
    - Dictionary structure.
    - Required parameters present and non-null.
    - Strict additionalProperties=False enforcement (rejects unknown properties).
    - Data types (string, integer, number, boolean, array, object).
    - String length bounds (minLength, maxLength).
    - Numeric bounds (minimum, maximum).
    - Enums.
    - Tool-specific constraints (start_line <= end_line).
    - Path traversal & confinement (relative path, no '..', no leading '/', no drive letters).
    """
    if not isinstance(arguments, dict):
        return "Tool arguments must be a JSON object dictionary"

    properties = parameters_schema.get("properties", {})
    required = parameters_schema.get("required", [])
    allow_additional = parameters_schema.get("additionalProperties", True)

    # 1. Required fields
    for r in required:
        if r not in arguments or arguments[r] is None:
            return f"Missing required parameter '{r}'"

    # 2. Reject unknown properties if additionalProperties is False
    if not allow_additional:
        for k in arguments:
            if k not in properties:
                return f"Unknown property '{k}' not permitted for tool"

    # 3. Property validation
    for key, val in arguments.items():
        if key not in properties:
            continue
        spec = properties[key]
        expected_type = spec.get("type")

        if expected_type == "string":
            if not isinstance(val, str):
                return f"Property '{key}' must be a string, got {type(val).__name__}"
            min_len = spec.get("minLength")
            if min_len is not None and len(val) < min_len:
                return f"Property '{key}' length ({len(val)}) must be at least {min_len}"
            max_len = spec.get("maxLength", 4096)
            if len(val) > max_len:
                return f"Property '{key}' length ({len(val)}) exceeds maximum limit of {max_len}"

        elif expected_type == "integer":
            if (not isinstance(val, int)) or isinstance(val, bool):
                return f"Property '{key}' must be an integer, got {type(val).__name__}"
            min_val = spec.get("minimum")
            if min_val is not None and val < min_val:
                return f"Property '{key}' value ({val}) must be >= {min_val}"
            max_val = spec.get("maximum")
            if max_val is not None and val > max_val:
                return f"Property '{key}' value ({val}) must be <= {max_val}"

        elif expected_type == "number":
            if (not isinstance(val, (int, float))) or isinstance(val, bool):
                return f"Property '{key}' must be a number, got {type(val).__name__}"
            min_val = spec.get("minimum")
            if min_val is not None and val < min_val:
                return f"Property '{key}' value ({val}) must be >= {min_val}"
            max_val = spec.get("maximum")
            if max_val is not None and val > max_val:
                return f"Property '{key}' value ({val}) must be <= {max_val}"

        elif expected_type == "boolean":
            if not isinstance(val, bool):
                return f"Property '{key}' must be a boolean, got {type(val).__name__}"

        elif expected_type == "array":
            if not isinstance(val, list):
                return f"Property '{key}' must be an array, got {type(val).__name__}"

        elif expected_type == "object":
            if not isinstance(val, dict):
                return f"Property '{key}' must be an object, got {type(val).__name__}"

        # Enum check
        if "enum" in spec:
            if val not in spec["enum"]:
                return f"Property '{key}' value '{val}' is not in allowed enums: {spec['enum']}"

    # 4. Logical constraint: line numbers
    if "start_line" in arguments and "end_line" in arguments:
        sl = arguments.get("start_line")
        el = arguments.get("end_line")
        if sl is not None and el is not None and sl > el:
            return f"Invalid line range: start_line ({sl}) cannot be greater than end_line ({el})"

    # 5. Path traversal and canonical confinement check
    reserved_devices = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    for path_key in ("path", "directory", "target_path", "pattern"):
        if path_key in arguments and isinstance(arguments[path_key], str):
            raw_path = arguments[path_key]
            if "\0" in raw_path:
                return f"Null byte in path is strictly prohibited: '{raw_path}'"
            norm_path = raw_path.replace("\\", "/")
            parts = norm_path.split("/")
            if (
                ".." in parts
                or norm_path.startswith("/")
                or re.match(r"^[a-zA-Z]:", norm_path)
                or raw_path.startswith("\\\\")
                or norm_path.startswith("//")
                or raw_path.startswith("\\\\?\\")
                or raw_path.startswith("\\\\.\\")
                or norm_path.startswith("//./")
                or norm_path.startswith("//?/")
            ):
                return f"Path traversal or absolute path outside workspace is strictly prohibited: '{raw_path}'"
            for part in parts:
                stem = part.split(".")[0].upper()
                if stem in reserved_devices:
                    return f"Windows reserved device name is strictly prohibited: '{raw_path}'"

    return None


# -----------------------------------------------------------------------------
# Tool Registry
# -----------------------------------------------------------------------------

class ToolRegistry:
    """Allowlisted typed tool registry for read-only workspace inspection."""

    MAX_OBSERVATION_CHARS = 32768  # 32KB text boundary per observation

    def __init__(self, workspace_service: WorkspaceService):
        self.workspace_service = workspace_service
        self._tools: Dict[str, ToolDefinition] = {}
        self._handlers: Dict[str, Callable] = {}
        self._observation_cache: Dict[Tuple[str, str, str, str], ToolObservation] = {}
        self._run_caches: Dict[str, Dict[Tuple[str, str, str, str], ToolObservation]] = {}
        self._register_default_tools()

    def clear_cache(self, run_id: Optional[str] = None) -> None:
        """Clear session observation cache for duplicate observation removal (SKYRA-C-31 & C-32 Phase D).
        - If run_id is provided, only that specific run's isolated cache is cleared.
        - If run_id is None, clears all run caches and fallback cache.
        """
        if run_id:
            self._run_caches.pop(run_id, None)
        else:
            self._observation_cache.clear()
            self._run_caches.clear()

    def get_definitions(self) -> List[ToolDefinition]:
        return list(self._tools.values())

    def get_definition(self, name: str) -> Optional[ToolDefinition]:
        return self._tools.get(name)

    def is_registered(self, name: str) -> bool:
        return name in self._tools

    async def execute(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        actor: str,
        project_id: str,
        conversation_id: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> ToolObservation:
        """Execute an allowlisted tool with strict project, schema, workspace authorization, and run-scoped isolation."""
        if tool_name not in self._handlers:
            return ToolObservation(
                tool_name=tool_name,
                requested_resource="",
                actual_resource="",
                error=f"Unregistered or unauthorized tool '{tool_name}' (fail-closed in read-only workspace mode)",
                content="",
            )

        tool_def = self._tools[tool_name]
        validation_error = validate_tool_arguments(tool_def.parameters, arguments)
        if validation_error:
            return ToolObservation(
                tool_name=tool_name,
                requested_resource=str(arguments.get("path") or arguments.get("pattern") or arguments.get("query") or ""),
                actual_resource="",
                error=validation_error,
                content="",
            )

        # Run-scoped duplicate observation removal & cache isolation (SKYRA-C-32 Phase D)
        active_cache = self._run_caches.setdefault(run_id, {}) if run_id else self._observation_cache
        cache_key = (actor, project_id, tool_name, json.dumps(arguments, sort_keys=True))
        if cache_key in active_cache:
            cached = active_cache[cache_key]
            # Freshness verification: if target file on disk changed since caching, invalidate and re-execute
            file_changed = False
            target_file = cached.actual_resource or arguments.get("path") or arguments.get("target_path")
            if target_file and cached.source_sha256 and target_file != "workspace" and not str(target_file).startswith("proj_"):
                try:
                    curr_res = self.workspace_service.read_source_file(
                        actor=actor,
                        project_id=project_id,
                        relative_path=str(target_file),
                        max_lines=1,
                    )
                    if curr_res and curr_res.get("sha256") and cached.source_sha256:
                        if curr_res["sha256"] != cached.source_sha256:
                            file_changed = True
                            active_cache.pop(cache_key, None)
                except Exception:
                    pass

            if not file_changed:
                preview = (cached.content or "").strip()[:240]
                if len(cached.content or "") > 240:
                    preview += "..."
                return ToolObservation(
                    tool_name=tool_name,
                    requested_resource=cached.requested_resource,
                    actual_resource=cached.actual_resource,
                    source_sha256=cached.source_sha256,
                    start_line=cached.start_line,
                    end_line=cached.end_line,
                    truncated=False,
                    content=(
                        f"[Deduplicated Observation]: Tool '{tool_name}' previously executed for '{cached.actual_resource}' "
                        f"with SHA-256 {cached.source_sha256 or 'N/A'}. Content unchanged (omitting duplicate payload to conserve context budget).\n"
                        f"Summary preview:\n{preview}"
                    ),
                    error=cached.error,
                )

        handler = self._handlers[tool_name]
        try:
            obs = await handler(
                arguments=arguments,
                actor=actor,
                project_id=project_id,
                conversation_id=conversation_id,
            )
            if not obs.error:
                active_cache[cache_key] = obs
            return obs
        except Exception as e:
            return ToolObservation(
                tool_name=tool_name,
                requested_resource=str(arguments.get("path") or arguments.get("query") or ""),
                actual_resource="",
                error=str(e),
                content="",
            )

    def _register_default_tools(self) -> None:
        # 1. workspace_get_summary
        self._register(
            ToolDefinition(
                name="workspace_get_summary",
                description="Get an overview summary of the registered project workspace (file count, languages, status).",
                parameters={
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
            ),
            self._handle_get_summary,
        )

        # 2. workspace_list_files
        self._register(
            ToolDefinition(
                name="workspace_list_files",
                description="List files and directories in the workspace under a relative directory.",
                parameters={
                    "type": "object",
                    "properties": {
                        "directory": {"type": "string", "description": "Relative directory path (default: empty for root)", "maxLength": 1024},
                        "max_depth": {"type": "integer", "description": "Maximum tree depth (default: 3, max: 10)", "minimum": 0, "maximum": 10},
                    },
                    "additionalProperties": False,
                },
            ),
            self._handle_list_files,
        )

        # 3. workspace_read_file
        self._register(
            ToolDefinition(
                name="workspace_read_file",
                description="Read UTF-8 source file content with line numbers and SHA-256 provenance.",
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative path of the file to read", "minLength": 1, "maxLength": 1024},
                        "start_line": {"type": "integer", "description": "1-indexed starting line number (optional)", "minimum": 1},
                        "end_line": {"type": "integer", "description": "1-indexed ending line number (optional)", "minimum": 1},
                    },
                    "required": ["path"],
                    "additionalProperties": False,
                },
            ),
            self._handle_read_file,
        )

        # 4. workspace_search_files
        self._register(
            ToolDefinition(
                name="workspace_search_files",
                description="Search for files by filename pattern.",
                parameters={
                    "type": "object",
                    "properties": {
                        "pattern": {"type": "string", "description": "Filename pattern to match", "minLength": 1, "maxLength": 256},
                    },
                    "required": ["pattern"],
                    "additionalProperties": False,
                },
            ),
            self._handle_search_files,
        )

        # 5. workspace_search_content
        self._register(
            ToolDefinition(
                name="workspace_search_content",
                description="Search source code content for a query string.",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Substring or literal to search for", "minLength": 1, "maxLength": 1024},
                        "max_results": {"type": "integer", "description": "Maximum matching lines (default: 20, max: 50)", "minimum": 1, "maximum": 50},
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
            ),
            self._handle_search_content,
        )

        # 6. workspace_inspect_symbols
        self._register(
            ToolDefinition(
                name="workspace_inspect_symbols",
                description="Inspect static code symbols (classes, functions, methods, line numbers) in a source file.",
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative path of the source file", "minLength": 1, "maxLength": 1024},
                    },
                    "required": ["path"],
                    "additionalProperties": False,
                },
            ),
            self._handle_inspect_symbols,
        )

        # 7. workspace_get_dependencies
        self._register(
            ToolDefinition(
                name="workspace_get_dependencies",
                description="Inspect declared project package dependencies from manifests (e.g. requirements.txt, package.json).",
                parameters={
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
            ),
            self._handle_get_dependencies,
        )

        # 8. conversation_list_attachments
        self._register(
            ToolDefinition(
                name="conversation_list_attachments",
                description="List all workspace files currently attached to the conversation.",
                parameters={
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
            ),
            self._handle_list_attachments,
        )

        # 9. conversation_check_attachment_freshness
        self._register(
            ToolDefinition(
                name="conversation_check_attachment_freshness",
                description="Check disk freshness (fresh, stale, missing) for attached workspace files.",
                parameters={
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
            ),
            self._handle_check_attachment_freshness,
        )

        # 10. workspace_discover_structure (SKYRA-C-20 Phase D)
        self._register(
            ToolDefinition(
                name="workspace_discover_structure",
                description="Discover project structure, entry points, test suites, manifests, and modules.",
                parameters={
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
            ),
            self._handle_discover_structure,
        )

        # 11. workspace_analyze_impact (SKYRA-C-20 Phase E)
        self._register(
            ToolDefinition(
                name="workspace_analyze_impact",
                description="Analyze cross-file impact (callers, importers, tests) before modifying a target file or symbol.",
                parameters={
                    "type": "object",
                    "properties": {
                        "target_path": {"type": "string", "description": "Relative path of the target file to analyze", "minLength": 1, "maxLength": 1024},
                        "symbol_names": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Optional specific symbol names to trace (e.g. function or class names)",
                        },
                    },
                    "required": ["target_path"],
                    "additionalProperties": False,
                },
            ),
            self._handle_analyze_impact,
        )

    def _register(self, definition: ToolDefinition, handler: Callable) -> None:
        self._tools[definition.name] = definition
        self._handlers[definition.name] = handler

    # -------------------------------------------------------------------------
    # Handlers
    # -------------------------------------------------------------------------

    async def _handle_get_summary(self, arguments: Dict[str, Any], actor: str, project_id: str, **kwargs) -> ToolObservation:
        summary = self.workspace_service.get_project_summary(actor=actor, project_id=project_id)
        langs = [f"{l['language']} ({l.get('file_count', 0)} files)" for l in summary.get("languages", [])]
        content_lines = [
            f"Project: {summary.get('project_id')}",
            f"Directory: {summary.get('workspace_directory')}",
            f"Total files: {summary.get('total_files', 0)}",
            f"Total bytes: {summary.get('total_bytes', 0)}",
            f"Languages: {', '.join(langs) or 'None detected'}",
            f"Manifests: {', '.join(summary.get('manifests_detected', [])) or 'None'}",
            f"Drifted: {summary.get('drifted', False)}",
        ]
        return ToolObservation(
            tool_name="workspace_get_summary",
            requested_resource=project_id,
            actual_resource=str(summary.get("workspace_directory", project_id)),
            content="\n".join(content_lines),
        )

    async def _handle_list_files(self, arguments: Dict[str, Any], actor: str, project_id: str, **kwargs) -> ToolObservation:
        rel_dir = arguments.get("directory", "")
        if rel_dir == ".":
            rel_dir = ""
        max_depth = min(int(arguments.get("max_depth", 3)), 10)
        tree = self.workspace_service.get_file_tree(actor=actor, project_id=project_id, subpath=rel_dir, max_depth=max_depth)
        
        lines = []
        for entry in tree.get("entries", [])[:100]:
            kind = "DIR " if entry.get("type") == "directory" else "FILE"
            lines.append(f"[{kind}] {entry.get('path')} ({entry.get('size_bytes', 0)} bytes)")
        
        truncated = tree.get("truncated", False) or len(tree.get("entries", [])) > 100
        return ToolObservation(
            tool_name="workspace_list_files",
            requested_resource=rel_dir or ".",
            actual_resource=tree.get("root", rel_dir),
            truncated=truncated,
            content="\n".join(lines) if lines else "(empty directory)",
        )

    async def _handle_read_file(self, arguments: Dict[str, Any], actor: str, project_id: str, **kwargs) -> ToolObservation:
        path = str(arguments.get("path", "")).strip()
        if not path:
            return ToolObservation(tool_name="workspace_read_file", requested_resource="", actual_resource="", error="Missing path argument")

        start_line = arguments.get("start_line")
        end_line = arguments.get("end_line")
        start = int(start_line) if start_line is not None else 1
        max_lines = 150
        if end_line is not None and int(end_line) >= start:
            max_lines = min(int(end_line) - start + 1, 200)

        res = self.workspace_service.read_source_file(
            actor=actor,
            project_id=project_id,
            relative_path=path,
            start_line=start,
            max_lines=max_lines,
        )

        content = res.get("content", "")
        truncated = res.get("truncated", False)
        if len(content) > self.MAX_OBSERVATION_CHARS:
            content = content[:self.MAX_OBSERVATION_CHARS] + "\n... [TRUNCATED DUE TO SIZE BUDGET] ..."
            truncated = True

        actual_end = start + res.get("total_lines_read", len(content.splitlines())) - 1
        return ToolObservation(
            tool_name="workspace_read_file",
            requested_resource=path,
            actual_resource=path,
            source_sha256=res.get("sha256"),
            start_line=start,
            end_line=actual_end,
            truncated=truncated,
            content=content,
        )

    async def _handle_search_files(self, arguments: Dict[str, Any], actor: str, project_id: str, **kwargs) -> ToolObservation:
        pattern = str(arguments.get("pattern", "")).strip()
        res = self.workspace_service.search_workspace(actor=actor, project_id=project_id, query=pattern)
        matches = res.get("filename_matches", [])[:50]
        lines = [f"File: {m}" for m in matches]
        return ToolObservation(
            tool_name="workspace_search_files",
            requested_resource=pattern,
            actual_resource="workspace",
            truncated=res.get("truncated", False) or len(res.get("filename_matches", [])) > 50,
            content="\n".join(lines) if lines else f"No filenames matching '{pattern}'",
        )

    async def _handle_search_content(self, arguments: Dict[str, Any], actor: str, project_id: str, **kwargs) -> ToolObservation:
        query = str(arguments.get("query", "")).strip()
        max_res = min(int(arguments.get("max_results", 20)), 50)
        res = self.workspace_service.search_workspace(actor=actor, project_id=project_id, query=query, max_matches=max_res, is_regex=False)
        matches = res.get("content_matches", [])
        lines = [f"{m['path']}:{m.get('line', 1)}: {m.get('text', '').strip()}" for m in matches]
        return ToolObservation(
            tool_name="workspace_search_content",
            requested_resource=query,
            actual_resource="workspace",
            truncated=res.get("truncated", False),
            content="\n".join(lines) if lines else f"No content matching '{query}'",
        )

    async def _handle_inspect_symbols(self, arguments: Dict[str, Any], actor: str, project_id: str, **kwargs) -> ToolObservation:
        path = str(arguments.get("path", "")).strip()
        res = self.workspace_service.inspect_file_symbols(actor=actor, project_id=project_id, relative_path=path)
        lines = [f"Symbols in {path} (Language: {res.get('language', 'unknown')}, Scanner: {res.get('scanner', 'unknown')}):"]

        classes = res.get("classes", [])
        if classes:
            lines.append("Classes:")
            for c in classes:
                lines.append(f"  class {c.get('name')} (line {c.get('lineno', c.get('line'))})")
                for m in c.get("methods", []):
                    lines.append(f"    def {m.get('name')} (line {m.get('lineno', m.get('line'))})")

        functions = res.get("functions", [])
        if functions:
            lines.append("Functions:")
            for f in functions:
                lines.append(f"  def {f.get('name')} (line {f.get('lineno', f.get('line'))})")

        imports = res.get("imports", [])
        if imports:
            lines.append("Imports:")
            for imp in imports:
                mod = imp.get("module") or imp.get("names") or imp.get("name")
                lines.append(f"  import {mod}")

        file_sha = None
        try:
            file_read = self.workspace_service.read_source_file(actor=actor, project_id=project_id, relative_path=path, max_lines=1)
            file_sha = file_read.get("sha256")
        except Exception:
            pass

        return ToolObservation(
            tool_name="workspace_inspect_symbols",
            requested_resource=path,
            actual_resource=path,
            source_sha256=file_sha,
            content="\n".join(lines),
        )

    async def _handle_get_dependencies(self, arguments: Dict[str, Any], actor: str, project_id: str, **kwargs) -> ToolObservation:
        deps = self.workspace_service.inspect_dependencies(actor=actor, project_id=project_id)
        manifests = deps.get("manifests", {})
        lines = []
        for mf, data in manifests.items():
            lines.append(f"Manifest {mf} ({data.get('type', 'generic')}):")
            dep_list = data.get("dependencies", [])
            if isinstance(dep_list, list):
                for pkg in dep_list[:30]:
                    lines.append(f"  - {pkg}")
            elif isinstance(dep_list, dict):
                for pkg, ver in list(dep_list.items())[:30]:
                    lines.append(f"  - {pkg} ({ver})")
        return ToolObservation(
            tool_name="workspace_get_dependencies",
            requested_resource="manifests",
            actual_resource="workspace",
            content="\n".join(lines) if lines else "No recognized dependency manifests found.",
        )

    async def _handle_list_attachments(self, arguments: Dict[str, Any], actor: str, project_id: str, conversation_id: Optional[str] = None, **kwargs) -> ToolObservation:
        if not conversation_id:
            return ToolObservation(tool_name="conversation_list_attachments", requested_resource="", actual_resource="", error="No active conversation")
        attachments = self.workspace_service.store.list_attachments(actor=actor, conversation_id=conversation_id)
        lines = [f"- {a.get('original_name')} (hash: {a.get('sha256', '')[:10]}..., state: {a.get('state')})" for a in attachments]
        return ToolObservation(
            tool_name="conversation_list_attachments",
            requested_resource=conversation_id,
            actual_resource=conversation_id,
            content="\n".join(lines) if lines else "No attachments linked to conversation.",
        )

    async def _handle_check_attachment_freshness(self, arguments: Dict[str, Any], actor: str, project_id: str, conversation_id: Optional[str] = None, **kwargs) -> ToolObservation:
        if not conversation_id:
            return ToolObservation(tool_name="conversation_check_attachment_freshness", requested_resource="", actual_resource="", error="No active conversation")
        attachments = self.workspace_service.store.list_attachments(actor=actor, conversation_id=conversation_id)
        lines = []
        for a in attachments:
            freshness = self.workspace_service.validate_attachment_freshness(actor=actor, conversation_id=conversation_id, attachment_id=a["attachment_id"])
            lines.append(f"- {freshness.get('path')}: status={freshness.get('status')} (disk_sha={freshness.get('disk_sha256', '')[:10]}...)")
        return ToolObservation(
            tool_name="conversation_check_attachment_freshness",
            requested_resource=conversation_id,
            actual_resource=conversation_id,
            content="\n".join(lines) if lines else "No attachments to verify.",
        )

    async def _handle_discover_structure(self, arguments: Dict[str, Any], actor: str, project_id: str, **kwargs) -> ToolObservation:
        res = self.workspace_service.discover_repository_structure(actor=actor, project_id=project_id)
        lines = [
            f"Project Structure Discovery for '{project_id}':",
            f"Total Files: {res.get('total_files', 0)}",
            f"Entry Points: {', '.join(res.get('entry_points', [])) or 'None'}",
            f"Test Files: {', '.join(res.get('test_files', [])) or 'None'}",
            f"Manifests: {', '.join(res.get('manifests', [])) or 'None'}",
            f"Modules: {', '.join(res.get('modules', [])) or 'None'}",
        ]
        return ToolObservation(
            tool_name="workspace_discover_structure",
            requested_resource=project_id,
            actual_resource=project_id,
            content="\n".join(lines),
        )

    async def _handle_analyze_impact(self, arguments: Dict[str, Any], actor: str, project_id: str, **kwargs) -> ToolObservation:
        target_path = str(arguments.get("target_path", "")).strip()
        symbols = arguments.get("symbol_names") or []
        res = self.workspace_service.analyze_cross_file_impact(
            actor=actor,
            project_id=project_id,
            target_path=target_path,
            symbol_names=symbols,
        )
        lines = [
            f"Impact Analysis for '{target_path}':",
            res.get("impact_summary", ""),
            f"Importers ({len(res.get('importers', []))}): {', '.join(res.get('importers', [])) or 'None'}",
            f"Related Tests ({len(res.get('related_tests', []))}): {', '.join(res.get('related_tests', [])) or 'None'}",
        ]
        proven_files = {p.get("file") for p in res.get("proven_callers", [])}
        comment_files = {p.get("file") for p in res.get("comment_mentions", [])}
        string_files = {p.get("file") for p in res.get("string_references", [])}
        callers = res.get("callers", [])
        if callers:
            lines.append("Call Sites:")
            for c in callers[:10]:
                f_name = c.get("file")
                sym = c.get("symbol")
                if f_name in proven_files:
                    tier_label = "[AST/IMPORT PROVEN]"
                elif f_name in comment_files:
                    tier_label = "[COMMENT MENTION - UNPROVEN]"
                elif f_name in string_files:
                    tier_label = "[STRING LITERAL - UNPROVEN]"
                else:
                    tier_label = "[TEXTUAL MATCH - UNPROVEN]"
                lines.append(f"  - {f_name} references '{sym}' {tier_label}:")
                for ref in c.get("references", [])[:3]:
                    lines.append(f"      L{ref.get('line')}: {ref.get('snippet')}")
        unresolved = res.get("unresolved_imports", [])
        if unresolved:
            lines.append(f"Unresolved External Imports (uncertain relationships): {', '.join(unresolved[:10])}")
        file_sha = None
        try:
            file_read = self.workspace_service.read_source_file(actor=actor, project_id=project_id, relative_path=target_path, max_lines=1)
            file_sha = file_read.get("sha256")
        except Exception:
            pass

        return ToolObservation(
            tool_name="workspace_analyze_impact",
            requested_resource=target_path,
            actual_resource=target_path,
            source_sha256=file_sha,
            content="\n".join(lines),
        )
