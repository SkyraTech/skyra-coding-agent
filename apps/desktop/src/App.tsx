import type { EvidenceSection } from "./OutcomeSummary";

import HistoricalTask from "./HistoricalTask";

import InspectorPane from "./InspectorPane";

import ThemeControl from "./ThemeControl";

import { transport, api } from "./transport";

import useWorkbench from "./useWorkbench";

import { stateLabel, taskProgress } from "./taskPresentation";

import ConversationHistory from "./ConversationHistory";

import RequestChanges from "./RequestChanges";

import { useState, useEffect, lazy, Suspense } from "react";

import ConnectionStatus from "./ConnectionStatus";

import WorkspaceOnboarding, { WorkspaceLocation } from "./WorkspaceOnboarding";

import OwnerSetup from "./OwnerSetup";

import SourceSetup from "./SourceSetup";

import RuntimeSetup from "./RuntimeSetup";

import Settings from "./Settings";

import ProviderCatalogue from "./ProviderCatalogue";

import CredentialStatus from "./CredentialStatus";

import ModelBrowser from "./ModelBrowser";

import ModelBindingSetup from "./ModelBindingSetup";

import ChatSidebar from "./ChatSidebar";

import ProjectSwitcher from "./ProjectSwitcher";

import MessageSearch from "./MessageSearch";

import AuthSessionBar from "./AuthSessionBar";

import ProjectDashboard from "./ProjectDashboard";

import WorkspaceExplorer from "./WorkspaceExplorer";

import ConversationContext from "./ConversationContext";

import TaskConsole from "./TaskConsole";

import ApprovalConsole from "./ApprovalConsole";

import DeliveryStatusView from "./DeliveryStatusView";

import ProposalViewer from "./ProposalViewer";
import CloudModelSettings from "./CloudModelSettings";
import AgentChatView from "./AgentChatView";



const ChatFiles = lazy(() => import("./ChatFiles"));



export default function App() {

  const [historyView, setHistoryView] = useState<{

    id: string;

    project: string;

    session: string;

    section: EvidenceSection;

    ticket: number;

  } | null>(null);

  const [chatListReset, setChatListReset] = useState(0);



  const [settings, setSettings] = useState(false);

  const [settingsSection, setSettingsSection] = useState<"appearance" | "models" | "project">("appearance");

  const [ownerSetup, setOwnerSetup] = useState(false);

  const [preferredProvider, setPreferredProvider] = useState<string | undefined>(undefined);

  const [sourceSetup, setSourceSetup] = useState(false);

  const [runtimeSetup, setRuntimeSetup] = useState(false);



  // Layout and view state

  const [mainTab, setMainTab] = useState<

    "dashboard" | "split" | "workspace" | "agent_chat" | "chat" | "proposals" | "tasks" | "approvals" | "deliveries" | "workbench"

  >("agent_chat");

  const [inspectorTab, setInspectorTab] = useState<"proposals" | "approvals" | "tasks" | "deliveries" | "overview">("proposals");

  const [sidebarTab, setSidebarTab] = useState<"explorer" | "chats">("chats");

  const [activeSourceFile, setActiveSourceFile] = useState<string>("calculator.py");

  const [activeSourceLine] = useState<number | null>(null);



  // Resizable workbench panel dimensions & collapse states (SKYRA-C-10 Workstream A)

  const [sidebarWidth, setSidebarWidth] = useState<number>(240);

  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(false);

  const [inspectorWidth, setInspectorWidth] = useState<number>(340);

  const [editorSplitRatio, setEditorSplitRatio] = useState<number>(50);

  const [moreMenuOpen, setMoreMenuOpen] = useState<boolean>(false);



  const [currentDevProject, setCurrentDevProject] = useState<string>(() => {
    try {
      const raw = localStorage.getItem("skyra-code.selection.v1");
      if (raw) {
        const parsed = JSON.parse(raw);
        if (typeof parsed.project === "string" && parsed.project) return parsed.project;
      }
    } catch {}
    return "";
  });

  const [currentDevSession, setCurrentDevSession] = useState<string>(() => {
    try {
      const raw = localStorage.getItem("skyra-code.selection.v1");
      if (raw) {
        const parsed = JSON.parse(raw);
        if (typeof parsed.session === "string" && parsed.session) return parsed.session;
      }
    } catch {}
    return "";
  });

  const [sessionRev, setSessionRev] = useState(0);

  const [linkedAttachmentPath, setLinkedAttachmentPath] = useState<string | null>(null);



  // Shared workspace state across Sidebar Explorer and WorkspaceExplorer (SKYRA-C-10 Workstream B)

  const [workspaceFiles, setWorkspaceFiles] = useState<Array<{ name: string; path: string }>>([

    { name: "calculator.py", path: "calculator.py" },

    { name: "main.py", path: "main.py" },

    { name: "src/engine.py", path: "src/engine.py" },

    { name: "src/server.ts", path: "src/server.ts" },

  ]);



  const [onboarding, setOnboarding] = useState(() => {

    try {

      return !!localStorage.getItem("skyra-code.workspace-intent.v1");

    } catch {

      return false;

    }

  });



  const {

    openRegisteredProject,

    ready,
    refreshReadiness,

    error,
    clearError,

    notice,

    projects,

    project,

    data,

    session,

    messages,

    messageFocus,

    openMessage,

    more,

    jobs,

    task,

    busy,

    inspector,

    preview,

    current,

    setProject,

    setSession,

    setConnection,

    setInspector,

    setTab,

    action,

    projectData,

    loadMessages,

    refreshTask,

    retryChat,

    pendingChat,

    chatActivity,

  } = useWorkbench();



  const effectiveProjectId =
    (currentDevProject && projects.some((p) => p.id === currentDevProject))
      ? currentDevProject
      : (project || (projects.length > 0 ? projects[0].id : (currentDevProject || "")));

  const effectiveSessionId = currentDevSession || session || "";

  useEffect(() => {
    if (effectiveProjectId) {
      try {
        localStorage.setItem(
          "skyra-code.selection.v1",
          JSON.stringify({ project: effectiveProjectId, session: effectiveSessionId })
        );
      } catch {}
    }
  }, [effectiveProjectId, effectiveSessionId]);



  // Sync workspace file tree from authoritative backend

  useEffect(() => {

    let active = true;

    async function syncTree() {

      if (!effectiveProjectId) return;

      try {

        const tree = (await api.get(

          `/v1/projects/${encodeURIComponent(effectiveProjectId)}/workspace/tree?max_depth=6&max_entries=500`

        )) as { entries?: Array<{ path: string; type: string }> };

        if (active && tree && tree.entries) {

          const filesOnly = tree.entries

            .filter((e) => e.type === "file")

            .map((e) => ({ name: e.path.split("/").pop() || e.path, path: e.path }));

          if (filesOnly.length > 0) {

            setWorkspaceFiles(filesOnly);

            setActiveSourceFile((prev) => {

              if (prev && filesOnly.some((f) => f.path === prev)) {

                return prev;

              }

              return filesOnly[0]?.path || "";

            });

          }

        }

      } catch {

        // Retain synthetic defaults if workspace is not yet registered

      }

    }

    void syncTree();

    return () => {

      active = false;

    };

  }, [effectiveProjectId, sessionRev]);



  // Keyboard shortcut Ctrl+B / Cmd+B for sidebar toggle

  useEffect(() => {

    const handleKeyDown = (e: KeyboardEvent) => {

      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "b") {

        e.preventDefault();

        setSidebarCollapsed((prev) => !prev);

      }

    };

    window.addEventListener("keydown", handleKeyDown);

    return () => window.removeEventListener("keydown", handleKeyDown);

  }, []);



  // Panel Resizer Drag Handlers

  const startSidebarResize = (e: React.MouseEvent) => {

    e.preventDefault();

    const onMouseMove = (moveEvent: MouseEvent) => {

      const newWidth = Math.max(180, Math.min(450, moveEvent.clientX));

      setSidebarWidth(newWidth);

    };

    const onMouseUp = () => {

      window.removeEventListener("mousemove", onMouseMove);

      window.removeEventListener("mouseup", onMouseUp);

    };

    window.addEventListener("mousemove", onMouseMove);

    window.addEventListener("mouseup", onMouseUp);

  };



  const startInspectorResize = (e: React.MouseEvent) => {

    e.preventDefault();

    const onMouseMove = (moveEvent: MouseEvent) => {

      const newWidth = Math.max(260, Math.min(550, window.innerWidth - moveEvent.clientX));

      setInspectorWidth(newWidth);

    };

    const onMouseUp = () => {

      window.removeEventListener("mousemove", onMouseMove);

      window.removeEventListener("mouseup", onMouseUp);

    };

    window.addEventListener("mousemove", onMouseMove);

    window.addEventListener("mouseup", onMouseUp);

  };



  const startSplitResize = (e: React.MouseEvent) => {

    e.preventDefault();

    const onMouseMove = (moveEvent: MouseEvent) => {

      const container = document.querySelector(".ide-split-view");

      if (!container) return;

      const rect = container.getBoundingClientRect();

      const ratio = ((moveEvent.clientX - rect.left) / rect.width) * 100;

      setEditorSplitRatio(Math.max(25, Math.min(75, ratio)));

    };

    const onMouseUp = () => {

      window.removeEventListener("mousemove", onMouseMove);

      window.removeEventListener("mouseup", onMouseUp);

    };

    window.addEventListener("mousemove", onMouseMove);

    window.addEventListener("mouseup", onMouseUp);

  };



  const newChat = () =>

    void action(async () => {

      const p = project || currentDevProject;

      const raw = (await transport.post(`/v1/projects/${encodeURIComponent(p)}/conversations`)) as {

        conversation_id: string;

      };

      const id = raw.conversation_id;

      await projectData(p);

      if (current.current.project === p) {

        setSession(id);

        setCurrentDevSession(id);

        setChatListReset((value) => value + 1);

      }

    });



  const activeHistory = historyView?.project === project && historyView.session === session ? historyView : null;



  function openTaskHistory(id: string, section: EvidenceSection = "overview") {

    setHistoryView((old) => ({ id, project, session, section, ticket: (old?.ticket || 0) + 1 }));

    setInspector(true);

  }



  const workbenchClasses = [

    "workbench",

    sidebarCollapsed ? "sidebar-hidden" : "",

    inspector ? "" : "inspector-hidden",

  ]

    .filter(Boolean)

    .join(" ");



  const workbenchStyle: React.CSSProperties = {

    "--sidebar-width": `${sidebarWidth}px`,

    "--inspector-width": `${inspectorWidth}px`,

  } as React.CSSProperties;



  return (

    <div className="app-root-container">

      {/* Unified IDE Header */}

      <header className="app-header-container">

        <div className="brand-and-project-cluster">

          <button

            type="button"

            className="sidebar-toggle-btn"

            aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}

            aria-pressed={!sidebarCollapsed}

            onClick={() => setSidebarCollapsed(!sidebarCollapsed)}

            title={sidebarCollapsed ? "Expand Sidebar (Ctrl+B)" : "Collapse Sidebar (Ctrl+B)"}

          >

            {sidebarCollapsed ? "⇥" : "⇤"}

          </button>



          <a

            className="brand"

            href="#"

            onClick={(e) => {

              e.preventDefault();

              setMainTab("dashboard");

            }}

          >

            <span className="brand-symbol" aria-hidden="true">

              &lt;/&gt;

            </span>

            <span>

              skyra<span className="brand-product">CODE</span>

            </span>

          </a>



          {/* Streamlined Primary & Overflow Navigation (SKYRA-C-40) */}

          <nav className="main-nav-tabs primary-modes-group" role="tablist" aria-label="Main Navigation">

            <button

              role="tab"

              aria-selected={mainTab === "agent_chat"}

              className={`nav-tab-btn ${mainTab === "agent_chat" ? "active" : ""}`}

              onClick={() => {

                setMainTab("agent_chat");

                setMoreMenuOpen(false);

              }}

              title="Interactive AI-First Coding Assistant"

            >

              💬 Agent Chat

            </button>

            <button

              role="tab"

              aria-selected={mainTab === "split"}

              className={`nav-tab-btn ${mainTab === "split" ? "active" : ""}`}

              onClick={() => {

                setMainTab("split");

                setMoreMenuOpen(false);

              }}

              title="Side-by-side IDE: Source Code + Agent Chat"

            >

              💻 Split View (IDE)

            </button>

            <button

              role="tab"

              aria-selected={mainTab === "workspace"}

              className={`nav-tab-btn ${mainTab === "workspace" ? "active" : ""}`}

              onClick={() => {

                setMainTab("workspace");

                setMoreMenuOpen(false);

              }}

              title="Full Directory Tree, AST & Symbol Viewer"

            >

              📁 Workspace & Source

            </button>



            {/* Overflow Secondary Menu */}

            <div className="nav-dropdown-wrapper">

              <button

                type="button"

                className={`nav-more-trigger ${

                  ["dashboard", "chat", "proposals", "tasks", "approvals", "deliveries", "workbench"].includes(mainTab)

                    ? "active"

                    : ""

                }`}

                aria-haspopup="true"

                aria-expanded={moreMenuOpen}

                onClick={() => setMoreMenuOpen(!moreMenuOpen)}

                title="Access secondary views: Dashboard, Conversations, Proposals, Tasks, Deliveries, Workbench"

              >

                {mainTab === "dashboard"

                  ? "••• Dashboard ▾"

                  : mainTab === "chat"

                    ? "••• Conversations ▾"

                    : mainTab === "proposals"

                      ? "••• Proposals ▾"

                      : mainTab === "tasks"

                        ? "••• Tasks ▾"

                        : mainTab === "approvals"

                          ? "••• Approvals ▾"

                          : mainTab === "deliveries"

                            ? "••• Deliveries ▾"

                            : mainTab === "workbench"

                              ? "••• Workbench ▾"

                              : "••• More ▾"}

              </button>

              {moreMenuOpen && (

                <div className="nav-more-dropdown" role="menu">

                  <button

                    type="button"

                    role="menuitem"

                    className={`nav-more-item ${mainTab === "dashboard" ? "active" : ""}`}

                    onClick={() => {

                      setMainTab("dashboard");

                      setMoreMenuOpen(false);

                    }}

                  >

                    📊 Dashboard

                  </button>

                  <button

                    type="button"

                    role="menuitem"

                    className={`nav-more-item ${mainTab === "chat" ? "active" : ""}`}

                    onClick={() => {

                      setMainTab("chat");

                      setMoreMenuOpen(false);

                    }}

                  >

                    💬 Conversations & Attachments

                  </button>

                  <button

                    type="button"

                    role="menuitem"

                    className={`nav-more-item ${mainTab === "proposals" ? "active" : ""}`}

                    onClick={() => {

                      setMainTab("proposals");

                      setInspector(true);

                      setInspectorTab("proposals");

                      setMoreMenuOpen(false);

                    }}

                  >

                    📋 Proposals

                  </button>

                  <button

                    type="button"

                    role="menuitem"

                    className={`nav-more-item ${mainTab === "tasks" ? "active" : ""}`}

                    onClick={() => {

                      setMainTab("tasks");

                      setInspector(true);

                      setInspectorTab("tasks");

                      setMoreMenuOpen(false);

                    }}

                  >

                    ⚡ Tasks

                  </button>

                  <button

                    type="button"

                    role="menuitem"

                    className={`nav-more-item ${mainTab === "approvals" ? "active" : ""}`}

                    onClick={() => {

                      setMainTab("approvals");

                      setInspector(true);

                      setInspectorTab("approvals");

                      setMoreMenuOpen(false);

                    }}

                  >

                    ✓ Approvals

                  </button>

                  <button

                    type="button"

                    role="menuitem"

                    className={`nav-more-item ${mainTab === "deliveries" ? "active" : ""}`}

                    onClick={() => {

                      setMainTab("deliveries");

                      setInspector(true);

                      setInspectorTab("deliveries");

                      setMoreMenuOpen(false);

                    }}

                  >

                    🚀 Deliveries

                  </button>

                  <button

                    type="button"

                    role="menuitem"

                    className={`nav-more-item ${mainTab === "workbench" ? "active" : ""}`}

                    onClick={() => {

                      setMainTab("workbench");

                      setMoreMenuOpen(false);

                    }}

                  >

                    🛠 Workbench

                  </button>

                </div>

              )}

            </div>

          </nav>

        </div>



        <div className="header-right-cluster" style={{ display: "flex", alignItems: "center", gap: "10px" }}>

          <button

            type="button"

            className="inspector-toggle"

            aria-label="Toggle inspector details panel"

            aria-pressed={inspector}

            onClick={() => setInspector(!inspector)}

            title="Toggle Right Inspector details panel"

          >

            {inspector ? "▥ Inspector (Open)" : "▥ Inspector"}

          </button>

          <AuthSessionBar
            onSessionChange={async () => {
              setSessionRev((r) => r + 1);
              clearError();
              await refreshReadiness();
              if (effectiveProjectId) {
                try {
                  await projectData(effectiveProjectId);
                } catch {}
              }
            }}
          />

          <ThemeControl />

        </div>

      </header>



      {/* Unified 3-Column IDE Layout with Resizable Panels */}

      <div className={workbenchClasses} style={workbenchStyle}>

        {/* Left Column: Sidebar */}

        {!sidebarCollapsed && (

          <aside className="sidebar">

            <div className="sidebar-project-header">

              <ProjectSwitcher

                projects={projects}

                project={effectiveProjectId}

                busy={busy}

                select={(pid) => {

                  setCurrentDevProject(pid);

                  setCurrentDevSession("");

                  setProject(pid);

                  setSession("");

                }}

                openFolder={() => setOnboarding(true)}

              />

            </div>



            <div className="sidebar-mode-tabs" role="tablist" aria-label="Sidebar Mode">

              <button

                type="button"

                role="tab"

                aria-selected={sidebarTab === "explorer"}

                className={`sidebar-tab-btn ${sidebarTab === "explorer" ? "active" : ""}`}

                onClick={() => setSidebarTab("explorer")}

              >

                📁 Explorer

              </button>

              <button

                type="button"

                role="tab"

                aria-selected={sidebarTab === "chats"}

                className={`sidebar-tab-btn ${sidebarTab === "chats" ? "active" : ""}`}

                onClick={() => setSidebarTab("chats")}

              >

                💬 Chats

              </button>

            </div>



            {sidebarTab === "explorer" ? (

              <div className="sidebar-explorer-view">

                <span className="sidebar-section-caption">WORKSPACE SOURCE ({workspaceFiles.length})</span>

                <div className="sidebar-file-list">

                  {workspaceFiles.map((item) => (

                    <button

                      key={item.path}

                      type="button"

                      className={`sidebar-file-item ${activeSourceFile === item.path ? "active" : ""}`}

                      onClick={() => {

                        setActiveSourceFile(item.path);

                        if (mainTab !== "split" && mainTab !== "workspace") {

                          setMainTab("split");

                        }

                      }}

                    >

                      <span className="file-icon">📄</span>

                      <span className="file-name">{item.name}</span>

                    </button>

                  ))}

                </div>

                <div style={{ marginTop: "16px" }}>

                  <button

                    type="button"

                    className="open-folder"

                    onClick={() => setMainTab("workspace")}

                    style={{ width: "100%", fontSize: "11px" }}

                  >

                    Full File Tree & Symbols →

                  </button>

                </div>

              </div>

            ) : (

              <div className="sidebar-chats-view">

                <button

                  className="new-chat"

                  disabled={!effectiveProjectId || busy}

                  onClick={newChat}

                >

                  ＋ New chat

                </button>

                <button

                  className="open-folder"

                  disabled={!ready || busy}

                  onClick={() => setOnboarding(true)}

                >

                  ＋ Open project folder

                </button>

                <MessageSearch

                  key={`search-${effectiveProjectId}`}

                  project={effectiveProjectId}

                  name={

                    projects.find((row) => row.id === effectiveProjectId)?.name ||

                    "Selected project"

                  }

                  busy={busy}

                  choose={(result) => {

                    openMessage(result.conversation_id, result.message_id);

                  }}

                />

                <ChatSidebar

                  key={`chatsidebar-${sessionRev}-${effectiveProjectId}`}

                  project={effectiveProjectId}

                  session={effectiveSessionId}

                  busy={busy}

                  refreshKey={String(messages.at(-1)?.id || 0)}

                  resetKey={chatListReset}

                  select={(cid) => {

                    setSession(cid);

                    setCurrentDevSession(cid);

                  }}

                  titleChanged={() => {}}

                />

              </div>

            )}



            <div className="sidebar-bottom">

              <button className="settings-button" onClick={() => setSettings(true)}>

                ⚙ Settings

              </button>

              <small>

                <span className="connection-dot" />

                {ready ? "Connected locally" : "Connection required"}

              </small>

            </div>

          </aside>

        )}



        {/* Resizer Handle: Sidebar <-> Main */}

        {!sidebarCollapsed && (

          <div

            className="resizer-handle sidebar-resizer"

            onMouseDown={startSidebarResize}

            onDoubleClick={() => setSidebarWidth(240)}

            title="Drag to resize sidebar (double-click to reset)"

          />

        )}



        {/* Center Column: Main Canvas */}

        <main className="main">

          <header className="topbar">

            <span className="breadcrumb">

              {projects.find((p) => p.id === effectiveProjectId)?.name || data?.project.name || effectiveProjectId}

              <span>/</span>

              {mainTab === "agent_chat" || mainTab === "chat"

                ? "Chat"

                : activeSourceFile

                  ? activeSourceFile

                  : effectiveSessionId

                    ? "Chat"

                    : "Workspace"}

            </span>

            <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>

              {mainTab === "split" && (

                <button

                  type="button"

                  className="back-to-chat-btn"

                  onClick={() => setMainTab("agent_chat")}

                  title="Return to primary AI Chat view"

                >

                  💬 Back to AI Chat

                </button>

              )}

              <span className="mode-badge">

                {data?.project.mode === "full"

                  ? "Full access"

                  : data?.project.mode === "ask"

                    ? "Ask for approval"

                    : "Read only"}

              </span>

            </div>

          </header>



          <div className="canvas-content-surface">

            {mainTab === "dashboard" && (

              <ProjectDashboard

                key={`dashboard-${sessionRev}-${effectiveProjectId}`}

                currentProjectId={effectiveProjectId}

                sessionRev={sessionRev}

                onSelectProject={(pid) => {

                  setCurrentDevProject(pid);

                  setCurrentDevSession("");

                  setProject(pid);

                  setSession("");

                }}

                onNavigateTab={(tab) => {

                  if (tab === "proposals" || tab === "tasks" || tab === "approvals" || tab === "deliveries") {

                    setInspector(true);

                    setInspectorTab(tab as any);

                  }

                  setMainTab(tab as any);

                }}

              />

            )}



            {mainTab === "split" && (

              <div

                className="ide-split-view"

                style={{ "--editor-split-width": `${editorSplitRatio}%` } as React.CSSProperties}

              >

                <div

                  className="ide-split-pane ide-editor-pane"

                  style={{ flex: `0 0 ${editorSplitRatio}%`, width: `${editorSplitRatio}%` }}

                >

                  <WorkspaceExplorer

                    key={`workspace-split-${sessionRev}-${effectiveProjectId}`}

                    projectId={effectiveProjectId}

                    activeFilePath={activeSourceFile}

                    targetLine={activeSourceLine}

                    onFileSelect={(f) => setActiveSourceFile(f)}

                    onLinkAttachment={(path) => {

                      setLinkedAttachmentPath(path);

                      setMainTab("chat");

                    }}

                  />

                </div>

                <div

                  className="resizer-handle split-resizer"

                  onMouseDown={startSplitResize}

                  onDoubleClick={() => setEditorSplitRatio(50)}

                  title="Drag to adjust split ratio (double-click to reset 50/50)"

                />

                <div

                  className="ide-split-pane ide-chat-pane"

                  style={{ flex: `1 1 0`, minWidth: "250px" }}

                >

                  <AgentChatView

                    key={`agent-chat-split-${sessionRev}-${effectiveProjectId}`}

                    projectId={effectiveProjectId}

                    conversationId={effectiveSessionId}

                    onOpenModelSettings={() => {

                      setSettingsSection("models");

                      setSettings(true);

                    }}

                    onSelectConversation={(cid) => {

                      setCurrentDevSession(cid);

                      setSession(cid);

                    }}

                    onOpenSource={(path) => {

                      setActiveSourceFile(path);

                    }}

                    onNavigateTab={(t) => {

                      if (t === "proposals" || t === "tasks" || t === "approvals" || t === "deliveries") {

                        setInspector(true);

                        setInspectorTab(t as any);

                      }

                      setMainTab(t as any);

                    }}

                    onNewChat={newChat}

                    onTurnComplete={() => setChatListReset((v) => v + 1)}

                    isOnline={ready}

                    onReconnect={refreshReadiness}

                  />

                </div>

              </div>

            )}



            {mainTab === "workspace" && (

              <WorkspaceExplorer

                key={`workspace-${sessionRev}-${effectiveProjectId}`}

                projectId={effectiveProjectId}

                activeFilePath={activeSourceFile}

                targetLine={activeSourceLine}

                onFileSelect={(f) => setActiveSourceFile(f)}

                onLinkAttachment={(path) => {

                  setLinkedAttachmentPath(path);

                  setMainTab("chat");

                }}

              />

            )}



            {mainTab === "agent_chat" && (

              <AgentChatView

                key={`agent-chat-${sessionRev}-${effectiveProjectId}`}

                projectId={effectiveProjectId}

                conversationId={effectiveSessionId}

                onOpenModelSettings={() => {

                  setSettingsSection("models");

                  setSettings(true);

                }}

                onSelectConversation={(cid) => {

                  setCurrentDevSession(cid);

                  setSession(cid);

                }}

                onOpenSource={(path) => {

                  setActiveSourceFile(path);

                  setMainTab("split");

                }}

                onNavigateTab={(t) => {

                  if (t === "proposals" || t === "tasks" || t === "approvals" || t === "deliveries") {

                    setInspector(true);

                    setInspectorTab(t as any);

                  }

                  setMainTab(t as any);

                }}

                onOpenIde={() => setMainTab("split")}

                onNewChat={newChat}

                onTurnComplete={() => setChatListReset((v) => v + 1)}

                isOnline={ready}

                onReconnect={refreshReadiness}

              />

            )}



            {mainTab === "chat" && (

              <ConversationContext

                key={`chat-${sessionRev}-${effectiveProjectId}`}

                projectId={effectiveProjectId}

                activeConversationId={effectiveSessionId}

                onSelectConversation={(cid) => {

                  setCurrentDevSession(cid);

                  setSession(cid);

                }}

                externalLinkPath={linkedAttachmentPath}

                onClearLinkPath={() => setLinkedAttachmentPath(null)}

              />

            )}



            {mainTab === "proposals" && (

              <ProposalViewer

                key={`proposals-${sessionRev}-${effectiveProjectId}`}

                conversationId={effectiveSessionId}

                projectId={effectiveProjectId}

              />

            )}



            {mainTab === "tasks" && (

              <TaskConsole

                key={`tasks-${sessionRev}-${effectiveProjectId}`}

                projectId={effectiveProjectId}

              />

            )}



            {mainTab === "approvals" && (

              <ApprovalConsole

                key={`approvals-${sessionRev}-${effectiveProjectId}`}

                projectId={effectiveProjectId}

              />

            )}



            {mainTab === "deliveries" && (

              <DeliveryStatusView

                key={`deliveries-${sessionRev}-${effectiveProjectId}`}

                projectId={effectiveProjectId}

              />

            )}



            {mainTab === "workbench" && (

              <div className="legacy-workbench-container">

                {preview && (

                  <div className="preview-banner">

                    Design preview · fixture data · no live model or project changes

                  </div>

                )}

                <div className="conversation-heading">

                  <h1>{session ? "Conversation" : "Your coding workspace"}</h1>

                </div>

                {error && (

                  <div className="alert" role="alert">

                    {error}

                  </div>

                )}

                {notice && (

                  <div className="notice" role="status">

                    {notice}

                  </div>

                )}

                {session ? (

                  <>

                    <Suspense fallback={null}>

                      <ChatFiles key={"files:" + effectiveProjectId + ":" + session} project={effectiveProjectId} chat={session} />

                    </Suspense>

                    <ConversationHistory

                      key={`${effectiveProjectId}:${session}`}

                      session={session}

                      messages={messages}

                      focus={messageFocus?.session === session && messageFocus.project === project ? messageFocus : undefined}

                      more={more}

                      busy={busy}

                      pendingMessage={pendingChat?.content}

                      retryPending={() => void action(retryChat)}

                      working={chatActivity?.label}

                      older={() => action(() => loadMessages(session, true), { preserveFeedback: true })}

                      task={task}

                      project={effectiveProjectId}

                      openTask={openTaskHistory}

                      inspect={() => {

                        setHistoryView(null);

                        setInspector(true);

                        setTab(task?.state === "waiting_approval" ? "approvals" : task?.state === "waiting_review" ? "changes" : "overview");

                      }}

                    />

                  </>

                ) : (

                  <section className="empty">

                    <h2>Select a session or start a new chat</h2>

                    <p>Use the sidebar to pick a conversation or use Agent Chat for interactive reasoning.</p>

                  </section>

                )}

              </div>

            )}

          </div>

        </main>



        {/* Resizer Handle: Main <-> Inspector */}

        {inspector && (

          <div

            className="resizer-handle inspector-resizer"

            onMouseDown={startInspectorResize}

            onDoubleClick={() => setInspectorWidth(340)}

            title="Drag to resize inspector (double-click to reset)"

          />

        )}



        {/* Right Column: Inspector Details Panel */}

        {inspector && (

          <InspectorPane

            title={

              inspectorTab === "proposals"

                ? "Code Proposals & Diffs"

                : inspectorTab === "approvals"

                ? "Human Approval Console"

                : inspectorTab === "tasks"

                ? "Task Queue & Worker Leases"

                : inspectorTab === "deliveries"

                ? "Deliveries & Recovery Journal"

                : activeHistory

                ? "Task details"

                : "Task Workspace"

            }

            close={() => setInspector(false)}

          >

            {activeHistory ? (

              <HistoricalTask

                key={`${project}:${session}:${activeHistory.id}:${activeHistory.ticket}`}

                initialSection={activeHistory.section}

                id={activeHistory.id}

                project={project}

                session={session}

                goal={jobs.find((job) => job.id === activeHistory.id)?.goal}

                back={() => setHistoryView(null)}

              />

            ) : (

              <>

                <div className="tabs" role="tablist" aria-label="Inspector Tabs">

                  <button

                    type="button"

                    role="tab"

                    aria-selected={inspectorTab === "proposals"}

                    className={`inspector-tab-btn ${inspectorTab === "proposals" ? "active" : ""}`}

                    onClick={() => setInspectorTab("proposals")}

                  >

                    Proposals

                  </button>

                  <button

                    type="button"

                    role="tab"

                    aria-selected={inspectorTab === "approvals"}

                    className={`inspector-tab-btn ${inspectorTab === "approvals" ? "active" : ""}`}

                    onClick={() => setInspectorTab("approvals")}

                  >

                    Approvals

                    {!!data?.approvals.length && <span className="count">{data.approvals.length}</span>}

                  </button>

                  <button

                    type="button"

                    role="tab"

                    aria-selected={inspectorTab === "tasks"}

                    className={`inspector-tab-btn ${inspectorTab === "tasks" ? "active" : ""}`}

                    onClick={() => setInspectorTab("tasks")}

                  >

                    Tasks

                  </button>

                  <button

                    type="button"

                    role="tab"

                    aria-selected={inspectorTab === "deliveries"}

                    className={`inspector-tab-btn ${inspectorTab === "deliveries" ? "active" : ""}`}

                    onClick={() => setInspectorTab("deliveries")}

                  >

                    Deliveries

                  </button>

                  <button

                    type="button"

                    role="tab"

                    aria-selected={inspectorTab === "overview"}

                    className={`inspector-tab-btn ${inspectorTab === "overview" ? "active" : ""}`}

                    onClick={() => setInspectorTab("overview")}

                  >

                    Overview

                  </button>

                </div>



                <div className="inspector-tab-content">

                  {inspectorTab === "proposals" && (

                    <ProposalViewer

                      key={`inspector-proposals-${sessionRev}`}

                      conversationId={effectiveSessionId}

                      projectId={effectiveProjectId}

                    />

                  )}

                  {inspectorTab === "approvals" && (

                    <ApprovalConsole

                      key={`inspector-approvals-${sessionRev}`}

                      projectId={effectiveProjectId}

                    />

                  )}

                  {inspectorTab === "tasks" && (

                    <TaskConsole

                      key={`inspector-tasks-${sessionRev}`}

                      projectId={effectiveProjectId}

                    />

                  )}

                  {inspectorTab === "deliveries" && (

                    <DeliveryStatusView

                      key={`inspector-deliveries-${sessionRev}`}

                      projectId={effectiveProjectId}

                    />

                  )}

                  {inspectorTab === "overview" && (

                    <div className="inspector-overview-panel">

                      {task ? (

                        <section className="task-card">

                          <span className={`status status-${task.state}`}>{stateLabel(task)}</span>

                          <h2>{task.phase.replaceAll("_", " ")}</h2>

                          <small>

                            Task {task.task_id.slice(0, 8)} · {task.origin}

                          </small>

                          <div className="task-observation" aria-label="Task progress observation">

                            {taskProgress(task).map((m) => (

                              <p key={m}>{m}</p>

                            ))}

                          </div>

                          <div className="metrics">

                            <div>

                              <strong>{task.calls}</strong>

                              <span>call reservations</span>

                            </div>

                            <div>

                              <strong>{task.steps}</strong>

                              <span>engine steps</span>

                            </div>

                          </div>

                          <RequestChanges

                            key={task.task_id}

                            task={task}

                            recoveryOnly

                            changed={async () => {

                              await refreshTask();

                              await loadMessages(session);

                            }}

                          />

                        </section>

                      ) : (

                        <div className="quiet-card">

                          <p>No active engine task</p>

                          <small>Submit a goal or execute an agent conversation.</small>

                        </div>

                      )}

                    </div>

                  )}

                </div>



                <footer className="inspector-footer">

                  LOCAL WORKSPACE<span>Native secrets · scoped execution</span>

                </footer>

              </>

            )}

          </InspectorPane>

        )}



        {/* Bottom Status Bar */}

        <footer className="statusbar">

          <span className="statusbar-left">

            <i className="connection-dot-inline" />

            <ConnectionStatus configured={ready} />

            <span className="separator">/</span>

            <span className="statusbar-project-label">

              Project: {projects.find((p) => p.id === effectiveProjectId)?.name || data?.project.name || effectiveProjectId}

            </span>

            {activeSourceFile && mainTab !== "agent_chat" && mainTab !== "chat" && (

              <>

                <span className="separator">/</span>

                <span className="statusbar-file-label">📄 {activeSourceFile}</span>

              </>

            )}

          </span>

          <span className="statusbar-right">

            <span className="statusbar-agent-state">{task ? stateLabel(task) : "Ready when you are"}</span>

            <span className="separator">/</span>

            <span>Skyra Tech (Schema v11)</span>

          </span>

        </footer>

      </div>



      {/* Modals & Dialogs */}

      {settings && (

        <Settings

          initialSection={settingsSection}

          close={() => {

            setSettings(false);

            setSettingsSection("appearance");

          }}

          appearance={<ThemeControl />}

          providers={

            <>

              <ProviderCatalogue />

              <CredentialStatus />

            </>

          }

          models={
            <CloudModelSettings
              projectId={effectiveProjectId || project}
              onConfigChanged={() => {
                setSessionRev((prev) => prev + 1);
                if (project) void projectData(project);
              }}
              legacyCatalogueSlot={
                <>
                  <ModelBrowser runtimeModels={data?.models} />
                  {project && (
                    <ModelBindingSetup
                      key={project}
                      project={project}
                      changed={() => projectData(project)}
                      reviewAccess={(alias) => {
                        setPreferredProvider(alias);
                        setSettings(false);
                        setOwnerSetup(true);
                      }}
                    />
                  )}
                </>
              }
            />
          }

          project={

            <>

              <h3>Project & execution</h3>

              <p className="muted">Prepare source, verify tools and approve access for the selected project.</p>

              <WorkspaceLocation project={project} />

              <button

                className="open-folder"

                disabled={!ready || !project || busy}

                onClick={() => {

                  setSettings(false);

                  setRuntimeSetup(true);

                }}

              >

                Activate runtime and tests

              </button>

              <button

                className="open-folder"

                disabled={!ready || !project || busy}

                onClick={() => {

                  setSettings(false);

                  setSourceSetup(true);

                }}

              >

                Prepare source and tests

              </button>

              <button

                className="open-folder"

                disabled={!ready || !project || busy}

                onClick={() => {

                  setSettings(false);

                  setPreferredProvider(undefined);

                  setOwnerSetup(true);

                }}

              >

                Configure coding access

              </button>

            </>

          }

        />

      )}



      {onboarding && (

        <WorkspaceOnboarding close={() => setOnboarding(false)} registered={openRegisteredProject} />

      )}



      {ownerSetup && (

        <OwnerSetup

          initialProvider={preferredProvider}

          project={project}

          close={() => setOwnerSetup(false)}

          approved={async (id) => {

            await projectData(project);

            setConnection(id);

          }}

        />

      )}



      {sourceSetup && <SourceSetup project={project} close={() => setSourceSetup(false)} />}



      {runtimeSetup && (

        <RuntimeSetup

          project={project}

          close={() => setRuntimeSetup(false)}

          activated={async () => {

            await projectData(project);

          }}

        />

      )}

    </div>

  );

}

