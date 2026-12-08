import { useState, useEffect } from "react";
import { api, ServiceError } from "./transport";

export interface WorkspaceExplorerProps {
  projectId: string;
  onLinkAttachment?: (path: string) => void;
  activeFilePath?: string | null;
  targetLine?: number | null;
  onFileSelect?: (path: string) => void;
}

interface TreeEntry {
  path: string;
  type: "file" | "directory";
  size_bytes?: number;
  language?: string;
  tier?: string;
  depth: number;
}

interface SourceFileResult {
  path: string;
  sha256: string;
  start_line: number;
  lines: Array<{ line: number; text: string }>;
  total_lines_read: number;
  has_more: boolean;
  line_ending: "LF" | "CRLF";
  language: string;
  support_tier: string;
}

interface SearchMatch {
  path: string;
  line: number;
  text: string;
  sha256: string;
}

interface AstSymbolFunction {
  name: string;
  line: number;
  args: string[];
  docstring?: string | null;
  returns?: string | null;
  is_async?: boolean;
}

interface AstSymbolClass {
  name: string;
  line: number;
  bases: string[];
  docstring?: string | null;
  methods: string[];
}

interface AstData {
  path: string;
  docstring?: string | null;
  classes: AstSymbolClass[];
  functions: AstSymbolFunction[];
}

interface SyntaxSymbol {
  name: string;
  kind: string;
  line: number;
}

interface DependencyItem {
  manifest: string;
  name: string;
  spec?: string;
  manifest_type?: string;
  section?: string;
}

export default function WorkspaceExplorer({
  projectId,
  onLinkAttachment,
  activeFilePath,
  targetLine,
  onFileSelect,
}: WorkspaceExplorerProps) {
  // Navigation tabs within workspace
  const [activeTab, setActiveTab] = useState<"files" | "search" | "symbols" | "dependencies" | "settings">("files");

  // Workspace Info & Drift
  const [workspaceInfo, setWorkspaceInfo] = useState<{
    directory: string;
    drift_detected: boolean;
    identity_hash?: string;
  } | null>(null);
  const [registerDirInput, setRegisterDirInput] = useState("");

  // File Tree
  const [treeEntries, setTreeEntries] = useState<TreeEntry[]>([]);
  const [collapsedDirs, setCollapsedDirs] = useState<Set<string>>(new Set());
  const [selectedFile, setSelectedFile] = useState<string | null>(null);
  const [treeCollapsed, setTreeCollapsed] = useState(false);

  // Source Viewer
  const [sourceData, setSourceData] = useState<SourceFileResult | null>(null);
  const [sourceStartLine, setSourceStartLine] = useState(1);
  const [highlightLine, setHighlightLine] = useState<number | null>(null);

  // Search
  const [searchQuery, setSearchQuery] = useState("");
  const [searchExt, setSearchExt] = useState("");
  const [isRegex, setIsRegex] = useState(false);
  const [filenameMatches, setFilenameMatches] = useState<string[]>([]);
  const [contentMatches, setContentMatches] = useState<SearchMatch[]>([]);
  const [searchTruncated, setSearchTruncated] = useState(false);
  const [searchPerformed, setSearchPerformed] = useState(false);

  // Symbols
  const [astData, setAstData] = useState<AstData | null>(null);
  const [syntaxSymbols, setSyntaxSymbols] = useState<SyntaxSymbol[]>([]);
  const [symbolNotice, setSymbolNotice] = useState("");

  // Dependencies
  const [dependencies, setDependencies] = useState<DependencyItem[]>([]);

  // State flags
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Load workspace info and file tree
  const loadWorkspace = async () => {
    let pid = projectId;
    if (!pid) {
      try {
        const list = await api.get("/v1/projects") as Array<{ id: string }>;
        if (list && list.length > 0) pid = list[0].id;
      } catch {}
    }
    if (!pid) return;
    setLoading(true);
    setError("");
    try {
      const info = await api.get(`/v1/projects/${encodeURIComponent(pid)}/workspace`) as {
        directory: string;
        drift_detected: boolean;
        identity_hash?: string;
      };
      setWorkspaceInfo(info);
      setRegisterDirInput(info.directory);

      // Load tree
      const tree = await api.get(`/v1/projects/${encodeURIComponent(pid)}/workspace/tree?max_depth=6&max_entries=500`) as {
        entries: TreeEntry[];
      };
      setTreeEntries(tree.entries || []);
    } catch (e) {
      if (e instanceof ServiceError && e.code === "invalid_input") {
        setWorkspaceInfo(null);
        setTreeEntries([]);
      } else {
        setError(e instanceof Error ? e.message : "Unable to load workspace");
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadWorkspace();
    setSelectedFile(null);
    setSourceData(null);
    setAstData(null);
    setSyntaxSymbols([]);
  }, [projectId]);

  useEffect(() => {
    if (activeFilePath && activeFilePath !== selectedFile) {
      void loadFile(activeFilePath, 1, targetLine || undefined);
    }
  }, [activeFilePath, targetLine]);

  // Load source file
  const loadFile = async (path: string, startLine = 1, targetLine?: number) => {
    setLoading(true);
    setError("");
    try {
      const res = await api.get(
        `/v1/projects/${projectId}/workspace/file?path=${encodeURIComponent(path)}&start_line=${startLine}&max_lines=150`
      ) as SourceFileResult;
      setSourceData(res);
      setSelectedFile(path);
      setSourceStartLine(startLine);
      if (targetLine !== undefined) {
        setHighlightLine(targetLine);
      }

      // Automatically fetch AST or syntax intelligence
      void loadSymbolsForFile(path);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to read source file");
    } finally {
      setLoading(false);
    }
  };

  // Load symbols for selected file
  const loadSymbolsForFile = async (path: string) => {
    setAstData(null);
    setSyntaxSymbols([]);
    setSymbolNotice("");
    const pid = projectId || "proj_visual_01";
    try {
      const res = await api.get(
        `/v1/projects/${encodeURIComponent(pid)}/workspace/symbols?path=${encodeURIComponent(path)}`
      ) as {
        valid: boolean;
        scanner: string;
        docstring?: string | null;
        classes?: AstSymbolClass[];
        functions?: AstSymbolFunction[];
      };
      if (res.scanner === "python_ast") {
        setAstData({
          path,
          docstring: res.docstring,
          classes: res.classes || [],
          functions: res.functions || [],
        });
        setSymbolNotice("Python AST static analysis active");
      } else if (res.scanner === "syntax_scan") {
        const syms: SyntaxSymbol[] = [];
        (res.classes || []).forEach((c) => syms.push({ name: c.name, kind: "class", line: c.line }));
        (res.functions || []).forEach((f) => syms.push({ name: f.name, kind: "function", line: f.line }));
        setSyntaxSymbols(syms);
        setSymbolNotice("Heuristic syntax analysis (non-AST structural hints)");
      } else {
        setSymbolNotice(res.scanner === "unsupported" ? "Structural analysis unavailable for this file format" : "");
      }
    } catch {
      setSymbolNotice("Symbol analysis unavailable");
    }
  };

  // Search execution
  const executeSearch = async () => {
    if (!searchQuery.trim()) return;
    const pid = projectId || "proj_visual_01";
    setLoading(true);
    setError("");
    setSearchPerformed(true);
    try {
      let url = `/v1/projects/${encodeURIComponent(pid)}/workspace/search?query=${encodeURIComponent(searchQuery.trim())}&max_matches=50`;
      if (searchExt.trim()) {
        url += `&ext=${encodeURIComponent(searchExt.trim())}`;
      }
      if (isRegex) {
        url += `&is_regex=true`;
      }
      const res = await api.get(url) as {
        filename_matches: string[];
        content_matches: SearchMatch[];
        truncated: boolean;
      };
      setFilenameMatches(res.filename_matches || []);
      setContentMatches(res.content_matches || []);
      setSearchTruncated(res.truncated || false);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Search failed");
      setFilenameMatches([]);
      setContentMatches([]);
    } finally {
      setLoading(false);
    }
  };

  // Dependencies execution
  const loadDependencies = async () => {
    const pid = projectId || "proj_visual_01";
    setLoading(true);
    setError("");
    try {
      const res = await api.get(`/v1/projects/${encodeURIComponent(pid)}/workspace/dependencies`) as {
        manifests?: Record<string, any>;
        dependencies?: DependencyItem[];
      };
      if (res.dependencies && res.dependencies.length > 0) {
        setDependencies(res.dependencies);
      } else if (res.manifests) {
        const flat: DependencyItem[] = [];
        for (const [mf, data] of Object.entries(res.manifests)) {
          if (Array.isArray(data.dependencies)) {
            for (const d of data.dependencies) {
              flat.push({ manifest: mf, name: String(d), manifest_type: data.type });
            }
          }
          if (data.dependencies && typeof data.dependencies === "object" && !Array.isArray(data.dependencies)) {
            for (const [pkg, ver] of Object.entries(data.dependencies)) {
              flat.push({ manifest: mf, name: pkg, spec: String(ver), manifest_type: data.type });
            }
          }
        }
        setDependencies(flat);
      } else {
        setDependencies([]);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to inspect dependencies");
    } finally {
      setLoading(false);
    }
  };

  // Register Workspace
  const handleRegisterWorkspace = async () => {
    if (!registerDirInput.trim()) return;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const res = await api.post(`/v1/projects/${projectId}/workspace`, {
        directory: registerDirInput.trim(),
      }) as { directory: string; drift_detected: boolean };
      setWorkspaceInfo(res);
      setNotice("Workspace registered successfully");
      await loadWorkspace();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Registration failed");
    } finally {
      setLoading(false);
    }
  };

  // Toggle directory collapse in file tree
  const toggleDir = (dirPath: string) => {
    setCollapsedDirs((prev) => {
      const next = new Set(prev);
      if (next.has(dirPath)) {
        next.delete(dirPath);
      } else {
        next.add(dirPath);
      }
      return next;
    });
  };

  // Filter visible tree entries based on collapsed directories
  const visibleEntries = treeEntries.filter((entry) => {
    for (const collapsed of collapsedDirs) {
      if (entry.path !== collapsed && entry.path.startsWith(collapsed + "/")) {
        return false;
      }
    }
    return true;
  });

  return (
    <div className="workspace-explorer" role="region" aria-label="Developer Workspace Explorer">
      {/* Workspace Sub-Navigation / Activity Rail */}
      <nav className="workspace-subnav" aria-label="Workspace views">
        <div className="explorer-activity-bar" role="tablist" aria-label="Activity Rail">
          <button
            type="button"
            role="tab"
            data-tab="files"
            aria-selected={activeTab === "files"}
            className={`activity-tab-btn ${activeTab === "files" ? "active" : ""}`}
            onClick={() => setActiveTab("files")}
            title="Files & Source Viewer"
          >
            <span className="activity-icon">📁</span>
            <span className="activity-label">Files</span>
          </button>
          <button
            type="button"
            role="tab"
            data-tab="search"
            aria-selected={activeTab === "search"}
            className={`activity-tab-btn ${activeTab === "search" ? "active" : ""}`}
            onClick={() => setActiveTab("search")}
            title="Search Workspace Source"
          >
            <span className="activity-icon">🔍</span>
            <span className="activity-label">Search</span>
          </button>
          <button
            type="button"
            role="tab"
            data-tab="symbols"
            aria-selected={activeTab === "symbols"}
            className={`activity-tab-btn ${activeTab === "symbols" ? "active" : ""}`}
            onClick={() => setActiveTab("symbols")}
            title="Code Intelligence & Symbols"
          >
            <span className="activity-icon">⚡</span>
            <span className="activity-label">Symbols</span>
          </button>
          <button
            type="button"
            role="tab"
            data-tab="dependencies"
            aria-selected={activeTab === "dependencies"}
            className={`activity-tab-btn ${activeTab === "dependencies" ? "active" : ""}`}
            onClick={() => {
              setActiveTab("dependencies");
              void loadDependencies();
            }}
            title="Project Dependencies"
          >
            <span className="activity-icon">📦</span>
            <span className="activity-label">Dependencies</span>
          </button>
          <button
            type="button"
            role="tab"
            data-tab="settings"
            aria-selected={activeTab === "settings"}
            className={`activity-tab-btn ${activeTab === "settings" ? "active" : ""}`}
            onClick={() => setActiveTab("settings")}
            title="Workspace Binding & Settings"
          >
            <span className="activity-icon">⚙️</span>
            <span className="activity-label">Settings</span>
          </button>
        </div>

        {workspaceInfo && (
          <div className="workspace-header-meta">
            <span className="workspace-dir-badge" title={workspaceInfo.directory}>
              {workspaceInfo.directory}
            </span>
            {workspaceInfo.drift_detected && (
              <span className="drift-warning-pill" role="alert" title="Directory device/inode drift detected">
                DRIFT DETECTED
              </span>
            )}
          </div>
        )}
      </nav>

      {error && <div className="workspace-error-banner" role="alert">{error}</div>}
      {notice && <div className="workspace-notice-banner" role="status">{notice}</div>}

      {/* Main Content Area */}
      <div className="workspace-main-surface">
        {/* TAB 1: FILES & SOURCE VIEWER */}
        {activeTab === "files" && (
          <div className={`workspace-split-layout ${treeCollapsed ? "tree-collapsed" : ""}`}>
            {/* Left: Tree Pane */}
            <aside className={`tree-pane ${treeCollapsed ? "collapsed" : ""}`} aria-label="Directory Tree">
              <div className="tree-pane-header">
                {!treeCollapsed ? (
                  <div className="tree-title-group">
                    <strong>Files ({treeEntries.length})</strong>
                    <button
                      type="button"
                      className="icon-refresh-btn"
                      onClick={() => void loadWorkspace()}
                      title="Refresh file tree"
                      aria-label="Refresh file tree"
                    >
                      ⟳
                    </button>
                  </div>
                ) : (
                  <span className="collapsed-files-indicator" title={`Files (${treeEntries.length})`}>📁</span>
                )}
                <button
                  type="button"
                  className="toggle-tree-btn"
                  onClick={() => setTreeCollapsed(!treeCollapsed)}
                  title={treeCollapsed ? "Expand file explorer" : "Collapse file explorer to maximize editor width"}
                  aria-label="Toggle explorer panel"
                >
                  {treeCollapsed ? "▶" : "◀"}
                </button>
              </div>

              {!treeCollapsed && (
                <>
                  {!workspaceInfo && (
                    <div className="empty-tree-state">
                      <p>No workspace registered for this project.</p>
                      <button type="button" className="primary" onClick={() => setActiveTab("settings")}>
                        Register Workspace
                      </button>
                    </div>
                  )}

                  {workspaceInfo && treeEntries.length === 0 && !loading && (
                    <p className="empty-tree-state">No matching text files found in workspace.</p>
                  )}

                  <ul className="tree-list" role="tree">
                    {visibleEntries.map((entry) => {
                      const isDir = entry.type === "directory";
                      const isCollapsed = collapsedDirs.has(entry.path);
                      const isSelected = selectedFile === entry.path;
                      const indent = (entry.depth - 1) * 16;

                      return (
                        <li
                          key={entry.path}
                          role="treeitem"
                          aria-expanded={isDir ? !isCollapsed : undefined}
                          aria-selected={isSelected}
                          className={`tree-entry ${isDir ? "directory" : "file"} ${isSelected ? "selected" : ""}`}
                          style={{ paddingLeft: `${indent + 8}px` }}
                          onClick={() => {
                            if (isDir) {
                              toggleDir(entry.path);
                            } else {
                              void loadFile(entry.path, 1);
                              onFileSelect?.(entry.path);
                            }
                          }}
                        >
                          <span className="entry-icon">{isDir ? (isCollapsed ? "▸ 📁 " : "▾ 📂") : "📄"}</span>
                          <span className="entry-name" title={entry.path}>
                            {entry.path.split("/").pop()}
                          </span>
                          {!isDir && entry.size_bytes !== undefined && (
                            <span className="entry-size">{Math.ceil(entry.size_bytes / 1024)} KB</span>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                </>
              )}
            </aside>

            {/* Right: Source Viewer Pane */}
            <main className="source-viewer-pane" aria-label="Source Code Viewer">
              {sourceData ? (
                <div className="source-viewer-container">
                  <header className="source-viewer-header">
                    <div className="source-file-info">
                      <span className="source-file-path">{sourceData.path}</span>
                      <span className="source-badge language-badge">{sourceData.language}</span>
                      <span className="source-badge ending-badge">{sourceData.line_ending}</span>
                      <span className="source-badge hash-badge" title={`SHA256: ${sourceData.sha256}`}>
                        sha256:{sourceData.sha256.slice(0, 10)}…
                      </span>
                      <span className="source-badge readonly-badge">[READ-ONLY]</span>
                    </div>

                    <div className="source-file-actions">
                      {onLinkAttachment && (
                        <button
                          type="button"
                          className="link-attachment-btn"
                          onClick={() => onLinkAttachment(sourceData.path)}
                          title="Link this workspace file to current conversation"
                        >
                          + Link Attachment
                        </button>
                      )}
                    </div>
                  </header>

                  <div className="source-code-viewport">
                    <table className="code-table">
                      <tbody>
                        {(sourceData.lines || []).map((l) => {
                          const isHighlighted = highlightLine === l.line;
                          return (
                            <tr key={l.line} className={`code-row ${isHighlighted ? "highlighted-row" : ""}`}>
                              <td className="line-num-cell" data-line={l.line}>
                                {l.line}
                              </td>
                              <td className="code-text-cell">
                                <code>{l.text}</code>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>

                  <footer className="source-viewer-footer">
                    <span>
                      Lines {sourceStartLine} - {sourceStartLine + sourceData.total_lines_read - 1}
                    </span>
                    {sourceData.has_more && (
                      <button
                        type="button"
                        onClick={() => void loadFile(sourceData.path, sourceStartLine + 150)}
                      >
                        Load Next 150 Lines
                      </button>
                    )}
                  </footer>
                </div>
              ) : (
                <div className="source-empty-state">
                  <p>Select a file from the explorer tree to view its source.</p>
                </div>
              )}
            </main>
          </div>
        )}

        {/* TAB 2: SEARCH */}
        {activeTab === "search" && (
          <div className="workspace-search-surface">
            <header className="search-controls-bar">
              <div className="search-input-row">
                <input
                  type="text"
                  placeholder="Search filenames or source text across workspace..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && void executeSearch()}
                  aria-label="Search query"
                />
                <input
                  type="text"
                  placeholder="Ext (.py, .ts)"
                  value={searchExt}
                  onChange={(e) => setSearchExt(e.target.value)}
                  aria-label="Extension filter"
                  style={{ width: "120px" }}
                />
                <label className="regex-toggle-label">
                  <input
                    type="checkbox"
                    checked={isRegex}
                    onChange={(e) => setIsRegex(e.target.checked)}
                  />
                  Regex
                </label>
                <button
                  type="button"
                  className="primary"
                  disabled={loading || !searchQuery.trim()}
                  onClick={() => void executeSearch()}
                >
                  Search
                </button>
              </div>
            </header>

            <div className="search-results-viewport">
              {filenameMatches.length > 0 && (
                <section className="search-match-section">
                  <h4>Filename Matches ({filenameMatches.length})</h4>
                  <ul className="match-list">
                    {filenameMatches.map((m) => (
                      <li
                        key={m}
                        className="clickable-match-row"
                        onClick={() => {
                          setActiveTab("files");
                          void loadFile(m, 1);
                        }}
                      >
                        📄 {m}
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              {contentMatches.length > 0 && (
                <section className="search-match-section">
                  <h4>Content Matches ({contentMatches.length})</h4>
                  <ul className="match-list">
                    {contentMatches.map((m, idx) => (
                      <li
                        key={`${m.path}-${m.line}-${idx}`}
                        className="clickable-match-row content-match-row"
                        onClick={() => {
                          setActiveTab("files");
                          void loadFile(m.path, Math.max(1, m.line - 10), m.line);
                        }}
                      >
                        <span className="match-loc">
                          {m.path}:{m.line}
                        </span>
                        <code className="match-snippet">{m.text}</code>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              {searchTruncated && (
                <p className="search-truncated-warning">
                  Results capped at maximum limit. Narrow query for specific matches.
                </p>
              )}

              {searchPerformed && filenameMatches.length === 0 && contentMatches.length === 0 && !loading && (
                <p className="empty-results-msg">No matches found for &quot;{searchQuery}&quot;.</p>
              )}
            </div>
          </div>
        )}

        {/* TAB 3: CODE INTELLIGENCE & SYMBOLS */}
        {activeTab === "symbols" && (
          <div className="workspace-symbols-surface">
            {selectedFile ? (
              <div className="symbols-content">
                <header className="symbols-header">
                  <h3>Symbols for {selectedFile}</h3>
                  {symbolNotice && <span className="symbol-notice-badge">{symbolNotice}</span>}
                </header>

                {astData && (
                  <div className="ast-symbols-grid">
                    {astData.classes.length > 0 && (
                      <section className="symbol-group">
                        <h4>Classes ({astData.classes.length})</h4>
                        <ul>
                          {astData.classes.map((cls: any) => (
                            <li
                              key={cls.name}
                              className="symbol-item clickable"
                              onClick={() => {
                                setActiveTab("files");
                                void loadFile(selectedFile, Math.max(1, (cls.line || cls.lineno) - 5), cls.line || cls.lineno);
                              }}
                            >
                              <strong>class {cls.name}</strong> (line {cls.line || cls.lineno})
                              {cls.bases && cls.bases.length > 0 && <small> : {cls.bases.join(", ")}</small>}
                              {cls.docstring && <p className="symbol-doc">{cls.docstring}</p>}
                              {cls.methods && cls.methods.length > 0 && (
                                <div className="symbol-methods">
                                  Methods: {cls.methods.map((m: any) => typeof m === "string" ? m : m.name).join(", ")}
                                </div>
                              )}
                            </li>
                          ))}
                        </ul>
                      </section>
                    )}

                    {astData.functions.length > 0 && (
                      <section className="symbol-group">
                        <h4>Functions ({astData.functions.length})</h4>
                        <ul>
                          {astData.functions.map((fn: any) => (
                            <li
                              key={fn.name}
                              className="symbol-item clickable"
                              onClick={() => {
                                setActiveTab("files");
                                void loadFile(selectedFile, Math.max(1, (fn.line || fn.lineno) - 5), fn.line || fn.lineno);
                              }}
                            >
                              <span>
                                {fn.is_async ? "async def " : "def "}
                                <strong>{fn.name}</strong>({(fn.args || []).join(", ")})
                                {fn.returns ? ` -> ${fn.returns}` : ""}
                              </span>
                              <span className="symbol-line">line {fn.line || fn.lineno}</span>
                              {fn.docstring && <p className="symbol-doc">{fn.docstring}</p>}
                            </li>
                          ))}
                        </ul>
                      </section>
                    )}
                  </div>
                )}

                {syntaxSymbols.length > 0 && (
                  <section className="symbol-group">
                    <h4>Declared Structure ({syntaxSymbols.length})</h4>
                    <ul>
                      {syntaxSymbols.map((sym, idx) => (
                        <li
                          key={`${sym.name}-${idx}`}
                          className="symbol-item clickable"
                          onClick={() => {
                            setActiveTab("files");
                            void loadFile(selectedFile, Math.max(1, sym.line - 5), sym.line);
                          }}
                        >
                          <span className="symbol-kind-tag">{sym.kind}</span>
                          <strong>{sym.name}</strong>
                          <span className="symbol-line">line {sym.line}</span>
                        </li>
                      ))}
                    </ul>
                  </section>
                )}

                {!astData && syntaxSymbols.length === 0 && (
                  <p className="no-symbols-msg">No symbols extracted for this file type.</p>
                )}
              </div>
            ) : (
              <div className="symbols-empty-state">
                <p>Select a file in the File Tree to inspect its symbols and static structure.</p>
              </div>
            )}
          </div>
        )}

        {/* TAB 4: DEPENDENCIES */}
        {activeTab === "dependencies" && (
          <div className="workspace-dependencies-surface">
            <header className="deps-header">
              <h3>Declared Manifest Dependencies</h3>
              <button type="button" onClick={() => void loadDependencies()}>
                Refresh Manifests
              </button>
            </header>

            {dependencies.length > 0 ? (
              <table className="deps-table">
                <thead>
                  <tr>
                    <th>Package / Dependency</th>
                    <th>Version Constraint</th>
                    <th>Manifest File</th>
                    <th>Type</th>
                  </tr>
                </thead>
                <tbody>
                  {dependencies.map((dep, idx) => (
                    <tr key={`${dep.manifest}-${dep.name}-${idx}`}>
                      <td className="dep-name-cell">
                        <strong>{dep.name}</strong>
                      </td>
                      <td className="dep-spec-cell">
                        <code>{dep.spec || "*"}</code>
                      </td>
                      <td className="dep-manifest-cell">{dep.manifest}</td>
                      <td className="dep-type-cell">
                        <span className="dep-type-tag">{dep.manifest_type || "manifest"}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="empty-deps-msg">
                No dependency manifests (pyproject.toml, requirements.txt, package.json, *.csproj) detected in workspace.
              </p>
            )}
          </div>
        )}

        {/* TAB 5: SETTINGS & WORKSPACE BINDING */}
        {activeTab === "settings" && (
          <div className="workspace-binding-surface">
            <h3>Workspace Directory Registration</h3>
            <p className="binding-hint">
              Register or update the synthetic workspace directory binding for project <code>{projectId}</code>.
              Path must be confined within the authorized synthetic workspace root.
            </p>

            <div className="binding-form">
              <label htmlFor="reg-dir-input">Synthetic Workspace Directory Path:</label>
              <input
                id="reg-dir-input"
                type="text"
                placeholder="C:/path/to/synthetic_root/workspace"
                value={registerDirInput}
                onChange={(e) => setRegisterDirInput(e.target.value)}
              />
              <button
                type="button"
                className="primary"
                disabled={loading || !registerDirInput.trim()}
                onClick={handleRegisterWorkspace}
              >
                Register Workspace
              </button>
            </div>

            {workspaceInfo && (
              <div className="current-binding-card">
                <h4>Active Workspace Registration</h4>
                <div className="meta-row">
                  <strong>Path:</strong> <code>{workspaceInfo.directory}</code>
                </div>
                {workspaceInfo.identity_hash && (
                  <div className="meta-row">
                    <strong>Identity Hash:</strong> <code>{workspaceInfo.identity_hash}</code>
                  </div>
                )}
                <div className="meta-row">
                  <strong>Drift Status:</strong>{" "}
                  {workspaceInfo.drift_detected ? (
                    <span className="drift-danger">DRIFT DETECTED (Directory moved or changed)</span>
                  ) : (
                    <span className="drift-ok">Verified Stable (No drift)</span>
                  )}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
