"""Independent Project Inspection, Workspace Management, Source Intelligence & Attachment Integration.

Workstreams B, C, D, E of SKYRA-C-06.
Bounded, read-only inspection strictly confined to disposable synthetic workspaces.
No arbitrary shell execution, no writes, no access beyond the synthetic workspace root.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time
from typing import Any, Dict, List, Optional, Set, Tuple
import xml.etree.ElementTree as ET

try:
    import tomllib  # Python 3.11+
except ImportError:
    try:
        import tomli as tomllib  # Fallback if installed
    except ImportError:
        tomllib = None

from skyra_file_skills.readers import (
    LocalFiles,
    FileReadError,
    TEXT_EXTENSIONS,
    PROTECTED,
    RESERVED,
    redact,
    decode_text,
    safe_name,
)
from .errors import Conflict, Denied
from .store.coding_store import CodingStore

# Language mappings and inspection support tiers
LANGUAGE_BY_EXT: Dict[str, Tuple[str, str]] = {
    ".py": ("Python", "ast_supported"),
    ".ts": ("TypeScript", "syntax_supported"),
    ".tsx": ("TypeScript React", "syntax_supported"),
    ".js": ("JavaScript", "syntax_supported"),
    ".jsx": ("JavaScript React", "syntax_supported"),
    ".mjs": ("JavaScript", "syntax_supported"),
    ".cjs": ("JavaScript", "syntax_supported"),
    ".cs": ("C#", "syntax_supported"),
    ".csproj": ("MSBuild C#", "syntax_supported"),
    ".json": ("JSON", "text_only"),
    ".yaml": ("YAML", "text_only"),
    ".yml": ("YAML", "text_only"),
    ".toml": ("TOML", "text_only"),
    ".md": ("Markdown", "text_only"),
    ".txt": ("Text", "text_only"),
    ".sql": ("SQL", "text_only"),
    ".html": ("HTML", "text_only"),
    ".htm": ("HTML", "text_only"),
    ".css": ("CSS", "text_only"),
    ".sh": ("Shell", "text_only"),
    ".ps1": ("PowerShell", "text_only"),
    ".xml": ("XML", "text_only"),
}

STANDARD_IGNORE_DIRS: Set[str] = {
    ".git",
    ".runtime",
    "node_modules",
    "venv",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".tox",
    "dist",
    "build",
    "bin",
    "obj",
    "target",
    "coverage",
    ".idea",
    ".vscode",
}


class WorkspaceService:
    """Service providing bounded, secure workspace inspection and intelligence."""

    def __init__(self, store: CodingStore, allowed_root: Optional[str] = None) -> None:
        self.store = store
        self.allowed_root = Path(allowed_root).resolve() if allowed_root else None

    # -------------------------------------------------------------------------
    # Workstream B: Workspace Registration & Drift Detection
    # -------------------------------------------------------------------------

    def validate_workspace_directory(self, directory: str) -> Path:
        """Validate that a workspace path is an existing directory within allowed synthetic root."""
        if not directory or not isinstance(directory, str):
            raise Conflict("Workspace directory must be a non-empty string")
        if "\0" in directory:
            raise Denied("Null bytes prohibited in workspace path")
        raw_str = str(directory).strip()
        if raw_str.startswith(("//", "\\\\")):
            raise Denied("UNC network paths are prohibited for workspace directories")

        p = Path(raw_str).resolve()
        if not p.exists() or not p.is_dir():
            raise Conflict("Workspace directory does not exist or is not a directory")

        if self.allowed_root is not None:
            try:
                p.relative_to(self.allowed_root)
            except ValueError:
                raise Denied("Workspace directory must reside within synthetic workspace root")

            # Cross-platform case-normalized containment check
            norm_p = os.path.normcase(str(p))
            norm_root = os.path.normcase(str(self.allowed_root))
            if not norm_p.startswith(norm_root + os.sep) and norm_p != norm_root:
                raise Denied("Workspace directory outside allowed root under case normalization")

        # Check symlink or junction on root or parents
        try:
            curr = p
            for parent in (curr, *curr.parents):
                is_junc = hasattr(parent, "is_junction") and parent.is_junction()
                is_reparse = bool(getattr(parent.lstat(), "st_file_attributes", 0) & 0x400)
                if parent.is_symlink() or is_junc or is_reparse:
                    raise Denied("Symlinked workspace directories are prohibited")
        except OSError as e:
            raise Conflict(f"Filesystem check failed: {e}")

        return p

    def compute_directory_identity(self, path: Path) -> str:
        """Compute stable hardware / filesystem identity (device:inode) for drift detection."""
        st = path.stat()
        return f"{st.st_dev}:{st.st_ino}"

    def register_workspace(
        self,
        actor: str,
        project_id: str,
        directory: str,
        request_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Register a workspace directory for a project with strict root boundary checks."""
        valid_dir = self.validate_workspace_directory(directory)
        identity = self.compute_directory_identity(valid_dir)
        norm_dir = str(valid_dir).replace("\\", "/")

        return self.store.register_workspace(
            actor=actor,
            project_id=project_id,
            directory=norm_dir,
            identity=identity,
            request_id=request_id,
        )

    def get_workspace_info(self, actor: str, project_id: str) -> Dict[str, Any]:
        """Retrieve registered workspace binding and detect physical directory drift."""
        ws = self.store.get_workspace(actor, project_id)
        path = Path(ws["directory"])

        drifted = False
        drift_reason: Optional[str] = None

        if not path.exists() or not path.is_dir():
            drifted = True
            drift_reason = "Directory no longer exists"
        else:
            try:
                current_id = self.compute_directory_identity(path)
                if current_id != ws["identity"]:
                    drifted = True
                    drift_reason = f"Device/inode changed: registered={ws['identity']}, current={current_id}"
            except Exception as e:
                drifted = True
                drift_reason = f"Identity check error: {e}"

        result = dict(ws)
        result["drifted"] = drifted
        result["drift_reason"] = drift_reason
        return result

    def _get_reader(self, actor: str, project_id: str) -> Tuple[LocalFiles, Path]:
        """Internal helper returning a LocalFiles reader for an authorized project workspace."""
        ws_info = self.get_workspace_info(actor, project_id)
        if ws_info["drifted"]:
            raise Conflict(f"Workspace has drifted: {ws_info['drift_reason']}")
        root = Path(ws_info["directory"])
        reader = LocalFiles(root)
        return reader, root

    # -------------------------------------------------------------------------
    # Workstream C: File Tree, Source Reading & Bounded Search
    # -------------------------------------------------------------------------

    def get_file_tree(
        self,
        actor: str,
        project_id: str,
        subpath: str = "",
        max_depth: int = 5,
        max_entries: int = 500,
    ) -> Dict[str, Any]:
        """Bounded recursive scan of project files and directories."""
        reader, root = self._get_reader(actor, project_id)
        start_dir = reader.directory(subpath)

        entries: List[Dict[str, Any]] = []
        truncated = False
        scanned_count = 0

        def walk(current_dir: Path, current_depth: int):
            nonlocal truncated, scanned_count
            if current_depth > max_depth or len(entries) >= max_entries:
                truncated = True
                return

            try:
                with os.scandir(current_dir) as stream:
                    items = sorted(stream, key=lambda e: e.name.lower())
                    for item in items:
                        scanned_count += 1
                        if len(entries) >= max_entries:
                            truncated = True
                            return

                        name = item.name
                        lower = name.lower()
                        if lower in STANDARD_IGNORE_DIRS or name.startswith("."):
                            continue
                        if any(w in lower for w in ("secret", "credential", "password", "token", "env_variables")):
                            continue

                        rel_path = (Path(item.path).relative_to(root)).as_posix()

                        if item.is_dir(follow_symlinks=False):
                            entries.append({
                                "path": rel_path,
                                "type": "directory",
                                "depth": current_depth,
                            })
                            walk(Path(item.path), current_depth + 1)
                        elif item.is_file(follow_symlinks=False):
                            suffix = Path(name).suffix.lower()
                            if suffix in TEXT_EXTENSIONS and safe_name(name):
                                lang_info = LANGUAGE_BY_EXT.get(suffix, ("Unknown", "text_only"))
                                entries.append({
                                    "path": rel_path,
                                    "type": "file",
                                    "size_bytes": item.stat().st_size,
                                    "language": lang_info[0],
                                    "tier": lang_info[1],
                                    "depth": current_depth,
                                })
            except (OSError, FileReadError):
                pass

        walk(start_dir, 1)

        return {
            "root": str(root).replace("\\", "/"),
            "subpath": subpath,
            "entries": entries,
            "total_entries": len(entries),
            "scanned_count": scanned_count,
            "truncated": truncated,
        }

    def read_source_file(
        self,
        actor: str,
        project_id: str,
        relative_path: str,
        start_line: int = 1,
        max_lines: int = 150,
    ) -> Dict[str, Any]:
        """Safely read text lines from a workspace file with line slicing, SHA-256, and redaction."""
        reader, _ = self._get_reader(actor, project_id)
        # Use LocalFiles to ensure symlinks, traversal, sensitive names, and binary files are rejected
        result = reader.read_text(relative_path, start_line=start_line, max_lines=max_lines)

        # Detect line endings
        raw_bytes = reader.read_bytes(relative_path)
        has_crlf = b"\r\n" in raw_bytes
        has_lf = b"\n" in raw_bytes and not has_crlf
        line_ending = "CRLF" if has_crlf else ("LF" if has_lf else "LF")

        suffix = Path(relative_path).suffix.lower()
        lang_info = LANGUAGE_BY_EXT.get(suffix, ("Text", "text_only"))

        result["line_ending"] = line_ending
        result["language"] = lang_info[0]
        result["support_tier"] = lang_info[1]

        content_lines = result.get("content", "").splitlines()
        start = result.get("start_line", 1)
        result["lines"] = [{"line": start + i, "text": line} for i, line in enumerate(content_lines)]
        result["total_lines_read"] = len(content_lines)
        result["has_more"] = result.get("truncated", False)
        return result

    def search_workspace(
        self,
        actor: str,
        project_id: str,
        query: str,
        subpath: str = "",
        extension_filter: Optional[List[str]] = None,
        max_matches: int = 50,
        is_regex: bool = False,
    ) -> Dict[str, Any]:
        """Bounded search across files and file contents with line snippets."""
        reader, root = self._get_reader(actor, project_id)
        q = query.strip()
        if not q or len(q) > 256:
            raise Conflict("Search query must be between 1 and 256 characters")

        regex_pattern = None
        if is_regex:
            if len(q) > 128:
                raise Conflict("Regular expression patterns must be 128 characters or fewer")
            # Catastrophic backtracking / ReDoS defense: reject nested quantifiers
            if re.search(r"\([^)]*[\+\*]\)[\+\*]", q) or re.search(r"(\[\^?[^\]]+\]|\\w|\\d)[\+\*]\{[0-9]+,\}[\+\*]", q):
                raise Conflict("Potentially catastrophic backtracking regex patterns are prohibited")
            try:
                regex_pattern = re.compile(q, re.IGNORECASE)
            except re.error as e:
                raise Conflict(f"Invalid regular expression: {e}")

        ext_filter = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in extension_filter} if extension_filter else None

        filename_matches: List[str] = []
        content_matches: List[Dict[str, Any]] = []
        truncated = False
        files_examined = 0

        # Scan files
        tree = self.get_file_tree(actor, project_id, subpath=subpath, max_depth=6, max_entries=500)
        for entry in tree["entries"]:
            if entry["type"] != "file":
                continue
            rel = entry["path"]
            suffix = Path(rel).suffix.lower()
            if ext_filter and suffix not in ext_filter:
                continue

            files_examined += 1

            # Match filename
            fname = Path(rel).name
            if is_regex and regex_pattern:
                if regex_pattern.search(fname):
                    filename_matches.append(rel)
            else:
                if q.casefold() in fname.casefold():
                    filename_matches.append(rel)

            # Match content
            try:
                if is_regex and regex_pattern:
                    data, text, _ = reader._text(rel)
                    sha256 = hashlib.sha256(data).hexdigest()
                    for number, line in enumerate(text.splitlines(), 1):
                        if len(content_matches) >= max_matches:
                            truncated = True
                            break
                        value = redact(line)
                        if value == "[redacted sensitive line]":
                            continue
                        if regex_pattern.search(line):
                            content_matches.append({
                                "path": rel,
                                "line": number,
                                "text": value,
                                "sha256": sha256,
                            })
                else:
                    search_res = reader.search_text(rel, q, max_matches=5)
                    for m in search_res["matches"]:
                        if len(content_matches) >= max_matches:
                            truncated = True
                            break
                        content_matches.append({
                            "path": rel,
                            "line": m["line"],
                            "text": m["text"],
                            "sha256": search_res["sha256"],
                        })
            except FileReadError:
                continue

            if len(content_matches) >= max_matches:
                truncated = True
                break

        return {
            "query": query,
            "is_regex": is_regex,
            "filename_matches": filename_matches,
            "content_matches": content_matches,
            "files_examined": files_examined,
            "truncated": truncated or tree["truncated"],
        }

    # -------------------------------------------------------------------------
    # Workstream D: Source Intelligence & Manifest Parsing
    # -------------------------------------------------------------------------

    def get_language_breakdown(self, actor: str, project_id: str) -> Dict[str, Any]:
        """Calculate source volume and file counts by detected language."""
        tree = self.get_file_tree(actor, project_id, max_depth=6, max_entries=1000)
        by_language: Dict[str, Dict[str, Any]] = {}

        total_files = 0
        total_bytes = 0

        for entry in tree["entries"]:
            if entry["type"] == "file":
                lang = entry["language"]
                tier = entry["tier"]
                size = entry["size_bytes"]
                total_files += 1
                total_bytes += size

                if lang not in by_language:
                    by_language[lang] = {
                        "language": lang,
                        "support_tier": tier,
                        "file_count": 0,
                        "total_bytes": 0,
                    }
                by_language[lang]["file_count"] += 1
                by_language[lang]["total_bytes"] += size

        return {
            "total_files": total_files,
            "total_bytes": total_bytes,
            "languages": sorted(by_language.values(), key=lambda x: x["total_bytes"], reverse=True),
        }

    def inspect_python_ast(self, content: str, filepath: str = "<source>") -> Dict[str, Any]:
        """Static AST analysis for Python source using standard library ast.parse."""
        try:
            tree = ast.parse(content, filename=filepath)
        except SyntaxError as e:
            return {
                "valid": False,
                "scanner": "python_ast",
                "error": f"SyntaxError: {e.msg} at line {e.lineno}",
                "lineno": e.lineno,
                "classes": [],
                "functions": [],
                "imports": [],
            }

        module_doc = ast.get_docstring(tree)
        classes: List[Dict[str, Any]] = []
        functions: List[Dict[str, Any]] = []
        imports: List[Dict[str, Any]] = []

        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                methods: List[Dict[str, Any]] = []
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        methods.append({
                            "name": item.name,
                            "args": [arg.arg for arg in item.args.args],
                            "lineno": item.lineno,
                            "end_lineno": getattr(item, "end_lineno", item.lineno),
                            "is_async": isinstance(item, ast.AsyncFunctionDef),
                            "docstring": ast.get_docstring(item),
                        })
                classes.append({
                    "name": node.name,
                    "lineno": node.lineno,
                    "end_lineno": getattr(node, "end_lineno", node.lineno),
                    "docstring": ast.get_docstring(node),
                    "methods": methods,
                })
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append({
                    "name": node.name,
                    "args": [arg.arg for arg in node.args.args],
                    "lineno": node.lineno,
                    "end_lineno": getattr(node, "end_lineno", node.lineno),
                    "is_async": isinstance(node, ast.AsyncFunctionDef),
                    "docstring": ast.get_docstring(node),
                })
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append({"module": alias.name, "asname": alias.asname, "lineno": node.lineno})
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                for alias in node.names:
                    imports.append({"module": f"{mod}.{alias.name}" if mod else alias.name, "asname": alias.asname, "lineno": node.lineno})

        return {
            "valid": True,
            "scanner": "python_ast",
            "docstring": module_doc,
            "classes": classes,
            "functions": functions,
            "imports": imports,
        }

    def inspect_syntax_heuristics(self, content: str, language: str) -> Dict[str, Any]:
        """Regex and syntax heuristic scanner for TypeScript, JavaScript, and C#."""
        classes: List[Dict[str, Any]] = []
        functions: List[Dict[str, Any]] = []
        imports: List[Dict[str, Any]] = []

        lines = content.splitlines()

        if language in ("TypeScript", "JavaScript", "TypeScript React", "JavaScript React"):
            class_pattern = re.compile(r"^(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+([A-Za-z0-9_$]+)")
            interface_pattern = re.compile(r"^(?:export\s+)?interface\s+([A-Za-z0-9_$]+)")
            func_pattern = re.compile(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+([A-Za-z0-9_$]+)\s*\(")
            const_func_pattern = re.compile(r"^(?:export\s+)?(?:const|let)\s+([A-Za-z0-9_$]+)\s*=\s*(?:async\s*)?\(")
            import_pattern = re.compile(r"^import\s+(?:.*?from\s+)?['\"](.*?)['\"]")

            for idx, line in enumerate(lines, 1):
                stripped = line.strip()
                cm = class_pattern.match(stripped) or interface_pattern.match(stripped)
                if cm:
                    classes.append({"name": cm.group(1), "lineno": idx, "kind": "class/interface"})
                    continue
                fm = func_pattern.match(stripped) or const_func_pattern.match(stripped)
                if fm:
                    functions.append({"name": fm.group(1), "lineno": idx})
                    continue
                im = import_pattern.match(stripped)
                if im:
                    imports.append({"module": im.group(1), "lineno": idx})

        elif language in ("C#", "MSBuild C#"):
            class_pattern = re.compile(r"(?:public|internal|private|protected)?\s*(?:static|abstract|sealed|partial)?\s*class\s+([A-Za-z0-9_]+)")
            interface_pattern = re.compile(r"(?:public|internal|private|protected)?\s*interface\s+([A-Za-z0-9_]+)")
            method_pattern = re.compile(r"(?:public|internal|private|protected)\s+(?:static|async|virtual|override)?\s*[A-Za-z0-9_<>[\]?]+\s+([A-Za-z0-9_]+)\s*\(")
            using_pattern = re.compile(r"^using\s+([A-Za-z0-9_.]+);")

            for idx, line in enumerate(lines, 1):
                stripped = line.strip()
                cm = class_pattern.search(stripped) or interface_pattern.search(stripped)
                if cm:
                    classes.append({"name": cm.group(1), "lineno": idx, "kind": "class/interface"})
                    continue
                mm = method_pattern.search(stripped)
                if mm:
                    functions.append({"name": mm.group(1), "lineno": idx})
                    continue
                um = using_pattern.match(stripped)
                if um:
                    imports.append({"module": um.group(1), "lineno": idx})

        return {
            "valid": True,
            "scanner": "syntax_scan",
            "classes": classes,
            "functions": functions,
            "imports": imports,
        }

    def inspect_file_symbols(self, actor: str, project_id: str, relative_path: str) -> Dict[str, Any]:
        """Extract symbols (classes, functions, imports) from a source file."""
        reader, _ = self._get_reader(actor, project_id)
        raw_bytes = reader.read_bytes(relative_path)
        content, _ = decode_text(raw_bytes)

        suffix = Path(relative_path).suffix.lower()
        lang_info = LANGUAGE_BY_EXT.get(suffix, ("Text", "text_only"))
        language, tier = lang_info

        if tier == "ast_supported" and language == "Python":
            res = self.inspect_python_ast(content, relative_path)
        elif tier == "syntax_supported":
            res = self.inspect_syntax_heuristics(content, language)
        else:
            res = {
                "valid": True,
                "scanner": "unsupported",
                "classes": [],
                "functions": [],
                "imports": [],
            }

        res["path"] = relative_path
        res["language"] = language
        res["support_tier"] = tier
        return res

    def inspect_dependencies(self, actor: str, project_id: str) -> Dict[str, Any]:
        """Inspect and parse project dependency manifests across the workspace."""
        reader, root = self._get_reader(actor, project_id)
        manifests: Dict[str, Any] = {}

        # Look for pyproject.toml
        try:
            if safe_name("pyproject.toml"):
                raw = reader.read_bytes("pyproject.toml")
                text, _ = decode_text(raw)
                deps: List[str] = []
                if tomllib is not None:
                    parsed = tomllib.loads(text)
                    project_sec = parsed.get("project", {})
                    deps.extend(project_sec.get("dependencies", []))
                    for opt, opt_deps in project_sec.get("optional-dependencies", {}).items():
                        deps.extend(opt_deps)
                    poetry_deps = parsed.get("tool", {}).get("poetry", {}).get("dependencies", {})
                    for dep, ver in poetry_deps.items():
                        deps.append(f"{dep} {ver}")
                else:
                    # Basic fallback parser
                    for line in text.splitlines():
                        line = line.strip()
                        if line.startswith('"') or line.startswith("'"):
                            deps.append(line.strip('",\''))
                manifests["pyproject.toml"] = {"type": "python_pyproject", "dependencies": deps}
        except Exception:
            pass

        # Look for requirements.txt
        try:
            if safe_name("requirements.txt"):
                raw = reader.read_bytes("requirements.txt")
                text, _ = decode_text(raw)
                deps = []
                for line in text.splitlines():
                    cleaned = line.split("#")[0].strip()
                    if cleaned and not cleaned.startswith("-"):
                        deps.append(cleaned)
                manifests["requirements.txt"] = {"type": "python_requirements", "dependencies": deps}
        except Exception:
            pass

        # Look for package.json
        try:
            if safe_name("package.json"):
                raw = reader.read_bytes("package.json")
                text, _ = decode_text(raw)
                data = json.loads(text)
                deps = data.get("dependencies", {})
                dev_deps = data.get("devDependencies", {})
                manifests["package.json"] = {
                    "type": "npm_package",
                    "dependencies": deps,
                    "devDependencies": dev_deps,
                }
        except Exception:
            pass

        # Scan for *.csproj
        tree = self.get_file_tree(actor, project_id, max_depth=3, max_entries=100)
        for entry in tree["entries"]:
            if entry["type"] == "file" and entry["path"].endswith(".csproj"):
                rel = entry["path"]
                try:
                    raw = reader.read_bytes(rel)
                    root_elem = ET.fromstring(raw.decode("utf-8-sig"))
                    pkg_refs: List[Dict[str, str]] = []
                    for pr in root_elem.findall(".//PackageReference"):
                        include = pr.get("Include") or pr.get("Update")
                        version = pr.get("Version")
                        if include:
                            pkg_refs.append({"package": include, "version": version or ""})
                    manifests[rel] = {"type": "dotnet_csproj", "packages": pkg_refs}
                except Exception:
                    pass

        # Build flattened dependencies list for client views
        flat_deps: List[Dict[str, Any]] = []
        for mf_path, mf_info in manifests.items():
            mf_type = mf_info.get("type", "manifest")
            if mf_type == "python_pyproject":
                for d in mf_info.get("dependencies", []):
                    flat_deps.append({"manifest": mf_path, "name": str(d), "manifest_type": mf_type})
            elif mf_type == "npm_package":
                for pkg, ver in mf_info.get("dependencies", {}).items():
                    flat_deps.append({"manifest": mf_path, "name": pkg, "spec": str(ver), "manifest_type": mf_type, "section": "dependencies"})
                for pkg, ver in mf_info.get("devDependencies", {}).items():
                    flat_deps.append({"manifest": mf_path, "name": pkg, "spec": str(ver), "manifest_type": mf_type, "section": "devDependencies"})
            elif mf_type == "dotnet_csproj":
                for pr in mf_info.get("packages", []):
                    flat_deps.append({"manifest": mf_path, "name": pr.get("package", ""), "spec": pr.get("version", ""), "manifest_type": mf_type})
            elif mf_type == "python_requirements":
                for r in mf_info.get("packages", []):
                    flat_deps.append({"manifest": mf_path, "name": r.get("package", ""), "spec": r.get("spec", ""), "manifest_type": mf_type})

        return {
            "project_id": project_id,
            "manifests_found": len(manifests),
            "manifests": manifests,
            "dependencies": flat_deps,
        }

    def get_project_summary(self, actor: str, project_id: str) -> Dict[str, Any]:
        """Comprehensive project summary: metadata, eligible files, language breakdown, manifests."""
        ws_info = self.get_workspace_info(actor, project_id)
        languages = self.get_language_breakdown(actor, project_id)
        deps = self.inspect_dependencies(actor, project_id)

        return {
            "project_id": project_id,
            "workspace_directory": ws_info["directory"],
            "drifted": ws_info["drifted"],
            "drift_reason": ws_info.get("drift_reason"),
            "total_files": languages["total_files"],
            "total_bytes": languages["total_bytes"],
            "languages": languages["languages"],
            "manifests_detected": list(deps["manifests"].keys()),
        }

    # -------------------------------------------------------------------------
    # Workstream E: Attachment & Conversation Integration
    # -------------------------------------------------------------------------

    def link_workspace_attachment(
        self,
        actor: str,
        conversation_id: str,
        relative_path: str,
        request_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Link an authorized workspace file as a conversation attachment with sha256 verification."""
        # Find project from conversation
        project_id = self.store.verify_conversation(actor, conversation_id)
        reader, _ = self._get_reader(actor, project_id)

        data = reader.read_bytes(relative_path)
        sha256 = hashlib.sha256(data).hexdigest()
        size_bytes = len(data)

        req_id = request_id or hashlib.sha256(f"{conversation_id}:{relative_path}:{sha256}".encode()).hexdigest()[:32]

        att = self.store.reserve_attachment(
            actor=actor,
            conversation_id=conversation_id,
            original_name=relative_path,
            size_bytes=size_bytes,
            sha256=sha256,
            request_id=req_id,
        )

        # Mark ready with verified=True
        committed = self.store.record_attachment_progress(
            actor=actor,
            conversation_id=conversation_id,
            attachment_id=att["attachment_id"],
            received_bytes=size_bytes,
            state="ready",
            verified=True,
        )

        return committed

    def validate_attachment_freshness(
        self,
        actor: str,
        conversation_id: str,
        attachment_id: str,
    ) -> Dict[str, Any]:
        """Check whether attached file on disk matches stored sha256 (fresh, stale, or missing)."""
        project_id = self.store.verify_conversation(actor, conversation_id)
        att = self.store.get_attachment(actor, conversation_id, attachment_id)

        rel_path = att["original_name"]
        stored_sha = att["sha256"]

        try:
            reader, _ = self._get_reader(actor, project_id)
            current_bytes = reader.read_bytes(rel_path)
            current_sha = hashlib.sha256(current_bytes).hexdigest()
            status = "fresh" if current_sha == stored_sha else "stale"
        except FileReadError:
            current_sha = None
            status = "missing"
        except Exception:
            current_sha = None
            status = "missing"

        return {
            "attachment_id": attachment_id,
            "conversation_id": conversation_id,
            "relative_path": rel_path,
            "stored_sha256": stored_sha,
            "current_sha256": current_sha,
            "status": status,
        }

    def build_model_turn_project_context(
        self,
        actor: str,
        conversation_id: str,
    ) -> Dict[str, Any]:
        """Construct structured project context for model turn injection."""
        project_id = self.store.verify_conversation(actor, conversation_id)
        summary = self.get_project_summary(actor, project_id)
        attachments_listing = self.store.list_attachments(actor, conversation_id, limit=20)

        attached_files: List[Dict[str, Any]] = []
        for att in attachments_listing.get("items", []):
            freshness = self.validate_attachment_freshness(actor, conversation_id, att["attachment_id"])
            attached_files.append({
                "id": att["attachment_id"],
                "path": att["original_name"],
                "sha256": att["sha256"],
                "status": freshness["status"],
            })

        return {
            "project_context": {
                "project_id": project_id,
                "workspace_directory": summary["workspace_directory"],
                "drifted": summary["drifted"],
                "total_files": summary["total_files"],
                "languages": [l["language"] for l in summary["languages"]],
                "manifests": summary["manifests_detected"],
                "attachments": attached_files,
            }
        }

    # -------------------------------------------------------------------------
    # Workstream F (SKYRA-C-20): Real Repository Understanding & Impact Analysis
    # -------------------------------------------------------------------------

    def discover_repository_structure(self, actor: str, project_id: str) -> Dict[str, Any]:
        """Discover entry points, test suites, manifests, and modules in workspace."""
        tree = self.get_file_tree(actor=actor, project_id=project_id, max_depth=6, max_entries=500)
        entries = tree.get("entries", [])

        entry_points: List[str] = []
        test_files: List[str] = []
        manifests: List[str] = []
        modules: List[str] = []
        source_files: List[str] = []

        entry_point_names = {
            "main.py", "app.py", "server.py", "cli.py", "index.py", "manage.py", "wsgi.py", "asgi.py", "worker.py",
            "index.ts", "server.ts", "app.ts", "main.ts", "index.js", "server.js", "app.js",
            "index.tsx", "main.tsx", "App.tsx", "cmd/main.go", "main.go"
        }
        manifest_names = {
            "package.json", "requirements.txt", "pyproject.toml", "Cargo.toml",
            "pom.xml", "build.gradle", "go.mod", "setup.py", "Makefile", "docker-compose.yml"
        }

        for entry in entries:
            path = entry["path"]
            name = Path(path).name.lower()
            if entry["type"] == "directory":
                if not name.startswith((".", "_")) and name not in {"node_modules", "dist", "build", "venv"}:
                    modules.append(path)
                continue

            # Check files
            if name in entry_point_names:
                entry_points.append(path)
            elif name in manifest_names:
                manifests.append(path)

            if "test" in name or name.endswith((".spec.ts", ".spec.js", ".test.ts", ".test.js")):
                test_files.append(path)
            elif Path(path).suffix.lower() in {".py", ".ts", ".tsx", ".js", ".jsx", ".rs", ".go"}:
                source_files.append(path)

        return {
            "project_id": project_id,
            "entry_points": sorted(entry_points),
            "test_files": sorted(test_files),
            "manifests": sorted(manifests),
            "modules": sorted(modules),
            "source_files": sorted(source_files),
            "total_files": len(entries),
        }

    def _resolve_import_target(
        self,
        source_path: str,
        specifier: str,
        target_path: str,
    ) -> bool:
        """Resolve a Python or TS/JS module import specifier against a target workspace file path."""
        norm_target = target_path.replace("\\", "/").strip("/")
        target_stem = Path(norm_target).stem
        target_no_ext = norm_target.rsplit(".", 1)[0]
        target_mod = target_no_ext.replace("/", ".")

        # 1. Exact module match (e.g. 'engine.validator')
        if specifier == target_mod or specifier == target_stem:
            return True
        if specifier.endswith(f".{target_stem}") and target_stem in specifier:
            if specifier in target_mod or target_mod in specifier:
                return True

        # 2. Python relative imports (e.g. '.validator', '..engine.validator')
        if specifier.startswith("."):
            dots = len(specifier) - len(specifier.lstrip("."))
            mod_part = specifier.lstrip(".").replace(".", "/")
            source_parts = Path(source_path).parent.as_posix().split("/")
            if source_parts == ["."] or source_parts == [""]:
                source_parts = []
            levels_up = dots - 1
            if levels_up <= len(source_parts):
                base_parts = source_parts[:len(source_parts) - levels_up] if levels_up > 0 else source_parts
                candidate = "/".join(base_parts + ([mod_part] if mod_part else [])).strip("/")
                if candidate == target_no_ext or candidate == norm_target or f"{candidate}.py" == norm_target:
                    return True

        # 3. TypeScript / JavaScript relative imports (e.g. './validator', '../engine/validator')
        if specifier.startswith(("./", "../")):
            source_dir = Path(source_path).parent
            candidate_raw = (source_dir / specifier).as_posix().replace("\\", "/").strip("/")
            # Normalize candidate path
            candidate_parts = []
            for part in candidate_raw.split("/"):
                if part == "." or not part:
                    continue
                elif part == "..":
                    if candidate_parts:
                        candidate_parts.pop()
                else:
                    candidate_parts.append(part)
            candidate = "/".join(candidate_parts)

            if candidate == target_no_ext or candidate == norm_target:
                return True
            for ext in (".ts", ".tsx", ".js", ".jsx", "/index.ts", "/index.tsx", "/index.js"):
                if f"{candidate}{ext}" == norm_target:
                    return True

        # 4. TypeScript / Web path aliases (e.g. '@/components/Button', '~/utils/format')
        if specifier.startswith(("@/", "~/")):
            alias_path = specifier.split("/", 1)[1]
            if alias_path == target_no_ext or alias_path == norm_target:
                return True
            if norm_target.endswith(f"/{alias_path}") or norm_target.endswith(f"/{alias_path}.ts") or norm_target.endswith(f"/{alias_path}.tsx"):
                return True
            for ext in (".ts", ".tsx", ".js", ".jsx", "/index.ts", "/index.tsx", "/index.js"):
                if f"{alias_path}{ext}" == norm_target or norm_target.endswith(f"/{alias_path}{ext}"):
                    return True

        return False

    def analyze_cross_file_impact(
        self,
        actor: str,
        project_id: str,
        target_path: str,
        symbol_names: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Analyze callers, importers, related tests, and affected files for a target file/symbols.
        
        Performs AST and word-boundary import/call analysis with high precision and recall (SKYRA-C-21).
        """
        reader, _ = self._get_reader(actor, project_id)
        symbols = [s for s in (symbol_names or []) if s]

        # If symbols not provided, extract symbols from target file
        if not symbols:
            try:
                sym_res = self.inspect_file_symbols(actor=actor, project_id=project_id, relative_path=target_path)
                for f in sym_res.get("functions", []):
                    if f.get("name"):
                        symbols.append(f.get("name"))
                for c in sym_res.get("classes", []):
                    if c.get("name"):
                        symbols.append(c.get("name"))
            except Exception:
                pass

        target_base = Path(target_path).stem
        target_mod = target_path.replace("\\", "/").rsplit(".", 1)[0].replace("/", ".")

        tree = self.get_file_tree(actor=actor, project_id=project_id, max_depth=6, max_entries=500)
        all_workspace_paths = {e["path"] for e in tree.get("entries", []) if e["type"] == "file"}
        importers: List[str] = []
        callers: List[Dict[str, Any]] = []
        proven_callers: List[Dict[str, Any]] = []
        comment_mentions: List[Dict[str, Any]] = []
        string_references: List[Dict[str, Any]] = []
        unresolved_imports: List[str] = []
        related_tests: List[str] = []

        # Regex patterns for Python and TS/JS imports
        py_import_pat = re.compile(r'^\s*(?:from\s+([.\w]+)\s+import|import\s+([.\w]+))', re.MULTILINE)
        ts_import_pat = re.compile(r'''(?:import|export)\s+.*?from\s+['"]([^'"]+)['"]|require\s*\(\s*['"]([^'"]+)['"]\s*\)''', re.MULTILINE)

        for entry in tree.get("entries", []):
            if entry["type"] != "file":
                continue
            path = entry["path"]
            if path == target_path:
                continue

            try:
                data = reader.read_bytes(path)
                text, _ = decode_text(data)
            except Exception:
                continue

            # 1. Check for accurate import relationship
            is_importer = False
            for match in py_import_pat.finditer(text):
                mod = match.group(1) or match.group(2) or ""
                if self._resolve_import_target(path, mod, target_path):
                    is_importer = True
                else:
                    # Check if mod exists anywhere in workspace
                    if not any(self._resolve_import_target(path, mod, ws_p) for ws_p in all_workspace_paths):
                        unresolved_imports.append(mod)

            if not is_importer:
                for match in ts_import_pat.finditer(text):
                    spec = match.group(1) or match.group(2) or ""
                    if self._resolve_import_target(path, spec, target_path):
                        is_importer = True
                    else:
                        if not any(self._resolve_import_target(path, spec, ws_p) for ws_p in all_workspace_paths):
                            unresolved_imports.append(spec)

            # Fallback module import matching if explicit pattern matched
            if not is_importer:
                if target_mod in text or f"/{target_base}" in text or f'"{target_base}"' in text or f"'{target_base}'" in text:
                    for line in text.splitlines():
                        if any(k in line for k in ("import ", "from ", "require(")):
                            if target_base in line or target_mod in line:
                                is_importer = True
                                break

            if is_importer:
                importers.append(path)

            # 2. Check for symbol references: distinguish proven code callers, comments, and strings
            matched_symbols_in_file = 0
            for s in symbols:
                proven_matches = []
                comment_matches = []
                string_matches = []
                all_matches = []
                sym_re = re.compile(rf"\b{re.escape(s)}\b")
                
                for lineno, line in enumerate(text.splitlines(), start=1):
                    m = sym_re.search(line)
                    if not m:
                        continue
                    
                    snippet = line.strip()[:120]
                    all_matches.append({"line": lineno, "snippet": snippet})
                    start_idx = m.start()
                    prefix = line[:start_idx]
                    
                    # Check comment
                    is_comment = False
                    if path.endswith(".py"):
                        if "#" in prefix:
                            is_comment = True
                    else:
                        if "//" in prefix or "/*" in prefix or prefix.strip().startswith("*"):
                            is_comment = True
                    
                    if is_comment:
                        comment_matches.append({"line": lineno, "snippet": snippet})
                        continue
                    
                    # Check string literal (simple quotes parity)
                    double_quotes_before = prefix.count('"') - prefix.count(r'\"')
                    single_quotes_before = prefix.count("'") - prefix.count(r"\'")
                    backticks_before = prefix.count("`") - prefix.count(r"\`")
                    if (double_quotes_before % 2 == 1) or (single_quotes_before % 2 == 1) or (backticks_before % 2 == 1):
                        string_matches.append({"line": lineno, "snippet": snippet})
                        continue
                    
                    proven_matches.append({"line": lineno, "snippet": snippet})

                if all_matches:
                    matched_symbols_in_file += len(all_matches)
                    callers.append({
                        "file": path,
                        "symbol": s,
                        "references": all_matches[:5],
                        "total_references": len(all_matches),
                    })
                if proven_matches:
                    proven_callers.append({
                        "file": path,
                        "symbol": s,
                        "references": proven_matches[:5],
                        "total_references": len(proven_matches),
                    })
                if comment_matches:
                    comment_mentions.append({
                        "file": path,
                        "symbol": s,
                        "references": comment_matches[:5],
                        "total_references": len(comment_matches),
                    })
                if string_matches:
                    string_references.append({
                        "file": path,
                        "symbol": s,
                        "references": string_matches[:5],
                        "total_references": len(string_matches),
                    })

            # 3. Check for related tests
            is_test = "test" in path.lower() or path.endswith((".spec.ts", ".spec.js", ".test.ts", ".test.js"))
            if is_test:
                is_related_test = False
                if target_base in Path(path).stem.lower():
                    is_related_test = True
                elif is_importer:
                    is_related_test = True
                elif matched_symbols_in_file > 0:
                    is_related_test = True

                if is_related_test:
                    related_tests.append(path)

        # Relevance ranking: callers sorted by references descending
        callers.sort(key=lambda c: c.get("total_references", 0), reverse=True)
        proven_callers.sort(key=lambda c: c.get("total_references", 0), reverse=True)
        unique_importers = sorted(list(set(importers)))
        unique_tests = sorted(list(set(related_tests)))

        statically_resolved = [c for c in proven_callers if c["file"] in unique_importers]
        possible_call_sites = [c for c in proven_callers if c["file"] not in unique_importers]

        uncertainty_disclosure = (
            "Static analysis cannot guarantee runtime dynamic dispatch, eval, monkey-patching, "
            "or reflection. Statically resolved callers are verified against explicit module imports; "
            "possible call sites share symbol names without verified direct imports."
        )

        return {
            "target_path": target_path,
            "target_symbols": symbols,
            "importers": unique_importers,
            "callers": callers,
            "proven_callers": proven_callers,
            "statically_resolved_callers": statically_resolved,
            "possible_call_sites": possible_call_sites,
            "comment_mentions": comment_mentions,
            "string_references": string_references,
            "uncertainty_disclosure": uncertainty_disclosure,
            "unresolved_imports": sorted(list(set(unresolved_imports))),
            "related_tests": unique_tests,
            "impact_summary": (
                f"Modification of '{target_path}' affects {len(unique_importers)} importing files, "
                f"{len(statically_resolved)} statically resolved call sites, "
                f"{len(possible_call_sites)} possible call sites, and {len(unique_tests)} test files."
            ),
        }

    def retrieve_task_context(
        self,
        actor: str,
        project_id: str,
        user_request: str,
        max_context_bytes: int = 16384,
    ) -> Dict[str, Any]:
        """Assemble bounded, source-grounded context with structured provenance tags for a user task request."""
        reader, _ = self._get_reader(actor, project_id)
        tree = self.get_file_tree(actor=actor, project_id=project_id, max_depth=6, max_entries=500)
        all_paths = [e["path"] for e in tree.get("entries", []) if e["type"] == "file"]

        # Identify explicitly mentioned files or patterns
        explicit_files: List[str] = []
        for p in all_paths:
            base = Path(p).name
            if base in user_request or p in user_request:
                explicit_files.append(p)

        # If no explicit files, inspect tree for candidates matching keywords in user_request
        candidate_files: List[str] = list(explicit_files)
        words = re.findall(r"\b[A-Za-z0-9_]{3,}\b", user_request)
        for p in all_paths:
            if p in candidate_files:
                continue
            base_lower = Path(p).stem.lower()
            if any(w.lower() in base_lower for w in words):
                candidate_files.append(p)
                if len(candidate_files) >= 8:
                    break

        # Collect bounded file observations with provenance tags (SKYRA-C-21)
        inspected_files: List[Dict[str, Any]] = []
        omitted_files: List[str] = []
        total_bytes = 0

        for f in candidate_files:
            try:
                data = reader.read_bytes(f)
                sha = hashlib.sha256(data).hexdigest()
                text, _ = decode_text(data)
                lines = text.splitlines()

                # Truncate content if needed
                max_lines = 60
                snippet_lines = lines[:max_lines]
                snippet = "\n".join(snippet_lines)
                is_truncated = len(lines) > max_lines
                if is_truncated:
                    snippet += f"\n... [Truncated: {len(lines) - max_lines} more lines]"

                size = len(snippet.encode("utf-8"))
                if total_bytes + size > max_context_bytes:
                    omitted_files.append(f)
                    continue
                total_bytes += size

                inspected_files.append({
                    "project_id": project_id,
                    "path": f,
                    "sha256": sha,
                    "line_count": len(lines),
                    "line_range": [1, min(len(lines), max_lines)],
                    "freshness_status": "fresh",
                    "preview": snippet,
                    "truncated": is_truncated,
                })
            except Exception:
                omitted_files.append(f)
                continue

        # Impact analysis on primary target
        impact_analysis = None
        if explicit_files:
            try:
                impact_analysis = self.analyze_cross_file_impact(actor, project_id, explicit_files[0])
            except Exception:
                pass

        return {
            "user_request": user_request,
            "explicitly_mentioned_files": explicit_files,
            "inspected_files": inspected_files,
            "impact_analysis": impact_analysis,
            "total_context_bytes": total_bytes,
            "context_budget_report": {
                "total_bytes": total_bytes,
                "budget_bytes": max_context_bytes,
                "items_included": [f["path"] for f in inspected_files],
                "items_truncated": [f["path"] for f in inspected_files if f["truncated"]],
                "items_omitted": omitted_files,
            },
        }
