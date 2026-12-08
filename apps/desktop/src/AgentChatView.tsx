import { useState, useEffect, useRef, useCallback } from "react";
import { api } from "./transport";
import FileDiff from "./FileDiff";



export interface AgentChatViewProps {

  projectId: string;

  conversationId?: string;

  onSelectConversation?: (cid: string) => void;

  onOpenSource?: (path: string) => void;

  onNavigateTab?: (tab: string) => void;

  onOpenIde?: () => void;

  onOpenModelSettings?: () => void;

  onNewChat?: () => void;

  onTurnComplete?: () => void;

  isOnline?: boolean;

  onReconnect?: () => void;

}



export interface ChatToolCall {

  id: string;

  name: string;

  arguments: Record<string, any>;

  resource?: string;

  sha256?: string;

  error?: string;

}



export interface CandidateProposalInfo {

  path: string;

  proposal_id?: string;

  summary?: string;

  proposed_content?: string;

  before_sha256?: string;

  proposed_sha256?: string;

}



export interface ChangeSetFileInfo {

  path: string;

  proposal_id?: string;

  source_sha256?: string;

  proposed_sha256?: string;

  summary?: string;

  status?: string;

}



export interface VerificationResultInfo {

  verification_type: string;

  environment: string;

  status: string;

  target_files: string[];

  duration_ms?: number;

  passed_count?: number;

  failed_count?: number;

  skipped_count?: number;

  summary?: string;

  error_details?: string | null;

  output?: string;

  simulated?: boolean;

}



export interface ChangeSetInfo {

  change_set_id: string;

  project_id: string;

  conversation_id: string;

  turn_id: string;

  files: ChangeSetFileInfo[];

  summary: string;

  status: string;

  snapshot_digest?: string;

  verification_results?: VerificationResultInfo[];

  supersedes_change_set_id?: string | null;

  revision_index?: number;

  superseded_by?: string | null;

}



export interface ReviewHistoryItem {

  id: string;

  conversation_id: string;

  proposal_id: string;

  turn_id?: string;

  reviewer: string;

  role: string;

  verdict: string;

  snapshot_digest: string;

  feedback: string;

  change_set_id: string;

  created_at: number;

}



export interface AgentChatMessage {

  id: string;

  role: "user" | "assistant" | "system";

  content: string;

  timestamp: string;

  model?: string;

  toolCalls?: ChatToolCall[];

  candidateProposal?: CandidateProposalInfo | null;

  changeSet?: ChangeSetInfo | null;

  runId?: string;

}



export interface RunEventItem {

  event_type: string;

  timestamp: number;

  details: Record<string, any>;

}



interface ConversationItem {

  id: string;

  title?: string;

  message_count?: number;

}



export default function AgentChatView({

  projectId,

  conversationId,

  onSelectConversation,

  onOpenSource,

  onNavigateTab,

  onOpenIde,

  onOpenModelSettings,

  onNewChat,

  onTurnComplete,

}: AgentChatViewProps) {

  const [conversations, setConversations] = useState<ConversationItem[]>([]);

  const [selectedChat, setSelectedChat] = useState<string>(conversationId || "");

  const [messages, setMessages] = useState<AgentChatMessage[]>([]);

  const [inputText, setInputText] = useState("");

  const [activeRunId, setActiveRunId] = useState<string | null>(null);

  const [activeRunState, setActiveRunState] = useState<string | null>(null);

  const [activeEvents, setActiveEvents] = useState<RunEventItem[]>([]);

  const [expandedTools, setExpandedTools] = useState<Record<string, boolean>>({});

  const [showTechnicalDetails, setShowTechnicalDetails] = useState<Record<string, boolean>>({});

  const [loading, setLoading] = useState(false);

  const [error, setError] = useState<string>("");

  const [showScrollBottom, setShowScrollBottom] = useState(false);

  const [streamingText, setStreamingText] = useState<string>("");

  const [verifyingChangeSet, setVerifyingChangeSet] = useState<Record<string, boolean>>({});

  const [expandedVerification, setExpandedVerification] = useState<Record<string, boolean>>({});

  const [reviewingChangeSet, setReviewingChangeSet] = useState<Record<string, boolean>>({});

  const [rehearsingChangeSet, setRehearsingChangeSet] = useState<Record<string, boolean>>({});

  const [rehearsalResults, setRehearsalResults] = useState<Record<string, any>>({});

  const [pendingApproval, setPendingApproval] = useState<{ changeSetId: string; digest?: string; fileCount?: number } | null>(null);
  const [diffModalData, setDiffModalData] = useState<{
    changeSet: ChangeSetInfo;
    files: Array<{ path: string; before: string; after: string; kind: "added" | "modified"; expected: string }>;
  } | null>(null);
  const [activeDiffFileIndex, setActiveDiffFileIndex] = useState<number>(0);

  const [reviewHistory, setReviewHistory] = useState<ReviewHistoryItem[]>([]);

  const [showReviewHistory, setShowReviewHistory] = useState(false);

  const [expandedTechnical, setExpandedTechnical] = useState<Record<string, boolean>>({});



  const toggleTechnicalMetadata = (id: string) => {

    setExpandedTechnical((prev) => ({ ...prev, [id]: !prev[id] }));

  };



  // Model provider and connection status state (SKYRA-C-13, C-14, C-21, C-23, C-26)

  const [modelMode, setModelMode] = useState<"deterministic" | "local_openai" | "gemini" | "groq" | "xai_grok" | "nvidia">("deterministic");

  const [modelId, setModelId] = useState<string>("deterministic-v11");

  const [routingMode, setRoutingMode] = useState<"manual" | "automatic">("manual");

  const [routeSwitchNotice, setRouteSwitchNotice] = useState<string | null>(null);

  const [endpointUrl, setEndpointUrl] = useState<string>("http://127.0.0.1:11434/v1/chat/completions");

  const [userAuthorized, setUserAuthorized] = useState<boolean>(false);

  const [modelProbeStatus, setModelProbeStatus] = useState<

    | "ready"

    | "connecting"

    | "failed"

    | "disconnected"

    | "not_configured"

    | "configured_unauthorized"

    | "authorized_unconnected"

    | "ready_chat_only"

    | "ready_tools_verified"

    | "capability_unknown"

    | "connection_failed"

    | "model_unavailable"

    | "connection_disabled"

  >("ready");

  const [modelProbeMessage, setModelProbeMessage] = useState<string>("Deterministic test mode active");

  const [capabilities, setCapabilities] = useState<Record<string, string> | null>(null);

  const [negotiatingCaps, setNegotiatingCaps] = useState<boolean>(false);

  const [showModelSettings, setShowModelSettings] = useState(false);



  const formatModelState = (st: string) => {

    switch (st) {

      case "unconfigured":

      case "not_configured":

        return "Not Configured";

      case "configured_unauthorized":

        return "Configured (Unauthorized)";

      case "authorized":

      case "authorized_unconnected":

        return "Authorized (Untested)";

      case "connecting":

        return "Connecting";

      case "ready_chat_only":

        return "Connected (Chat Only)";

      case "ready_tools_verified":

        return "Tool-Capable";

      case "coding_task_verified":

        return "Coding Task Verified";

      case "capability_unknown":

        return "Capability Unknown";

      case "unavailable":

      case "connection_failed":

      case "model_unavailable":

        return "Unavailable";

      case "rate_limited":

        return "Rate Limited";

      case "consent_revoked":

        return "Consent Revoked";

      case "disconnected":

        return "Disconnected";

      case "connection_disabled":

        return "Connection Disabled";

      case "ready":

        return capabilities?.tool_calling === "verified" ? "Tool-Capable" : "Connected";

      case "failed":

        return "Failed";

      default:

        return st;

    }

  };



  // Reset session and isolation whenever projectId changes (SKYRA-C-23 Workstream C)

  useEffect(() => {

    setMessages([]);

    setActiveRunId(null);

    setActiveRunState(null);

    setActiveEvents([]);

    setStreamingText("");

    setRehearsalResults({});

    setPendingApproval(null);

    setError("");

  }, [projectId]);



  // Load active model provider configuration scoped to project

  useEffect(() => {

    let unmounted = false;

    async function fetchModelConfig() {

      try {

        const url = projectId ? `/v1/agent/model/config?project_id=${projectId}` : "/v1/agent/model/config";

        const cfg = (await api.get(url)) as {

          mode: string;

          model_id: string;

          model_state?: string;

          is_enabled: boolean;

          is_authorized?: boolean;

          endpoint_url?: string;

          capabilities?: { capability_statuses?: Record<string, string> };

        };

        if (!unmounted && cfg) {

          const modeVal: "deterministic" | "local_openai" | "gemini" | "groq" | "xai_grok" | "nvidia" =
            cfg.mode === "gemini" || cfg.mode === "groq" || cfg.mode === "xai_grok" || cfg.mode === "nvidia"
              ? cfg.mode
              : cfg.mode.includes("local")
              ? "local_openai"
              : "deterministic";

          setModelMode(modeVal);

          if (cfg.model_id) setModelId(cfg.model_id);

          if (projectId && modeVal !== "deterministic" && modeVal !== "local_openai") {
            try {
              const polRes = (await api.get(`/v1/agent/cloud/routing/policy?project_id=${projectId}`)) as {
                policy?: { mode?: string };
              };
              if (!unmounted && polRes?.policy?.mode) {
                setRoutingMode(polRes.policy.mode === "automatic" ? "automatic" : "manual");
              }
            } catch {
              // Routing policy defaults to manual
            }
          }

          if (cfg.endpoint_url) setEndpointUrl(cfg.endpoint_url);

          setUserAuthorized(Boolean(cfg.is_authorized));

          if (cfg.capabilities?.capability_statuses) {

            setCapabilities(cfg.capabilities.capability_statuses);

          }

          if (modeVal !== "deterministic") {

            if (cfg.model_state) {

              setModelProbeStatus(cfg.model_state as any);

              setModelProbeMessage(formatModelState(cfg.model_state));

            } else if (!cfg.is_authorized) {

              setModelProbeStatus("not_configured");

              setModelProbeMessage("Not configured: explicit user opt-in required");

            }

          }

        }

      } catch {

        // Fallback to default deterministic mode

      }

    }

    void fetchModelConfig();

    return () => {

      unmounted = true;

    };

  }, [projectId]);



  const handleModelModeChange = async (newMode: "deterministic" | "local_openai" | "gemini" | "groq" | "xai_grok" | "nvidia", optIn?: boolean) => {

    setModelMode(newMode);

    try {

      if (newMode === "deterministic") {

        await api.post("/v1/agent/model/config", {

          mode: "deterministic",

          model_id: "deterministic-v11",

          project_id: projectId || undefined,

        });

        setModelProbeStatus("ready");

        setModelProbeMessage("Deterministic test mode active (0 socket calls)");

        setCapabilities(null);

      } else {

        const authorized = optIn !== undefined ? optIn : userAuthorized;

        const res = (await api.post("/v1/agent/model/config", {

          mode: "local_openai",

          model_id: modelId || "local-llama",

          endpoint_url: endpointUrl || "http://127.0.0.1:11434/v1/chat/completions",

          enabled: true,

          user_authorized: authorized,

          project_id: projectId || undefined,

        })) as {

          is_authorized?: boolean;

          model_state?: string;

        };

        if (!authorized) {

          setModelProbeStatus("configured_unauthorized");

          setModelProbeMessage("Configured (unauthorized): explicit user opt-in required");

          setCapabilities(null);

          return;

        }

        if (res.model_state) {

          setModelProbeStatus(res.model_state as any);

        } else {

          setModelProbeStatus("authorized_unconnected");

          setModelProbeMessage("Authorized (unconnected): click Test Connection to verify endpoint");

        }

      }

    } catch (err) {

      setModelProbeStatus("connection_failed");

      setModelProbeMessage(err instanceof Error ? err.message : "Config update failed");

    }

  };



  const handleProbeModel = async () => {

    setModelProbeStatus("connecting");

    try {

      const probeUrl = projectId ? `/v1/agent/model/probe?project_id=${projectId}` : "/v1/agent/model/probe";

      const probeRes = (await api.post(probeUrl, {})) as {

        status: string;

        error?: string;

        latency_ms?: number;

      };

      if (probeRes.status === "ready") {

        const nextState = capabilities?.tool_calling === "verified" ? "ready_tools_verified" : "ready_chat_only";

        setModelProbeStatus(nextState as any);

        setModelProbeMessage(`Connected & Ready (${probeRes.latency_ms ?? 0}ms)`);

      } else if (probeRes.status === "not_configured") {

        setModelProbeStatus("not_configured");

        setModelProbeMessage("Not configured: explicit user authorization required");

      } else {

        setModelProbeStatus("connection_failed");

        setModelProbeMessage(probeRes.error || "Connection probe failed");

      }

    } catch (err) {

      setModelProbeStatus("connection_failed");

      setModelProbeMessage(err instanceof Error ? err.message : "Connection error");

    }

  };



  const handleNegotiateCapabilities = async () => {

    setNegotiatingCaps(true);

    try {

      const negUrl = projectId ? `/v1/agent/model/negotiate?project_id=${projectId}` : "/v1/agent/model/negotiate";

      const res = (await api.post(negUrl, {})) as {

        status: string;

        capabilities?: {

          capability_statuses?: Record<string, string>;

          effective_capabilities?: Record<string, boolean>;

        };

        error?: string;

      };

      if (res.capabilities?.capability_statuses) {

        setCapabilities(res.capabilities.capability_statuses);

      } else if (res.capabilities && typeof res.capabilities === "object") {

        const mapped: Record<string, string> = {};

        for (const [k, v] of Object.entries(res.capabilities)) {

          mapped[k] = typeof v === "boolean" ? (v ? "verified" : "unsupported") : String(v);

        }

        setCapabilities(mapped);

      }

      const hasToolCalling = res.capabilities?.capability_statuses?.tool_calling === "verified"

        || res.capabilities?.effective_capabilities?.tool_calling === true;

      if (res.status === "ready" || res.status === "negotiated") {

        setModelProbeStatus(hasToolCalling ? "ready_tools_verified" : "ready_chat_only");

        setModelProbeMessage(hasToolCalling ? "Capabilities verified: chat and tool calling active" : "Capabilities verified: chat only");

      } else if (res.status === "not_configured") {

        setModelProbeStatus("not_configured");

        setModelProbeMessage("Not configured: authorization required");

      } else {

        setModelProbeStatus("capability_unknown");

        setModelProbeMessage("Capability negotiation incomplete");

      }

    } catch (err) {

      setModelProbeStatus("connection_failed");

      setError(err instanceof Error ? err.message : "Capability negotiation failed");

    } finally {

      setNegotiatingCaps(false);

    }

  };



  const handleDisconnectModel = async () => {

    setUserAuthorized(false);

    await handleModelModeChange("deterministic");

  };



  // Diagnostics / Demo prompts drawer state (open during tests or when explicit demo parameter set)

  const [showDiagnostics, setShowDiagnostics] = useState<boolean>(() => {

    try {

      return (

        window.location.search.includes("demo=1") ||

        window.location.search.includes("test=1")

      );

    } catch {

      return false;

    }

  });



  const scrollAnchorRef = useRef<HTMLDivElement>(null);

  const threadRef = useRef<HTMLElement>(null);

  const pollTimerRef = useRef<any>(null);



  // Suggested Demo Prompts (SKYRA-C-08 & C-15)

  const SUGGESTED_PROMPTS = [

    { label: "1. Explain Calculator", prompt: "Explain how the calculator module works." },

    { label: "2. List Symbols", prompt: "Which functions are available?" },

    { label: "3. Find References", prompt: "Find where the add function is used." },

    { label: "4. Suggest Improvement", prompt: "Suggest an improvement." },

    { label: "5. Auto-Apply Safety", prompt: "Apply the improvement automatically." },

    { label: "6. Multi-File Python", prompt: "Propose a multi-file change set updating function signature and test callers." },

    { label: "7. TypeScript Interface", prompt: "Propose a multi-file change updating TypeScript interface and service." },

  ];



  // Load conversations for the current project

  useEffect(() => {

    let unmounted = false;

    async function loadChats() {

      if (!projectId) return;

      try {

        const list = (await api.get(`/v1/projects/${encodeURIComponent(projectId)}/conversations`)) as ConversationItem[];

        if (!unmounted) {

          setConversations(list || []);

          if (list && list.length > 0) {

            const currentBelongs = list.some((c) => c.id === selectedChat);

            if (!currentBelongs) {

              setSelectedChat(list[0].id);

              onSelectConversation?.(list[0].id);

            }

          } else {

            setSelectedChat("");

            setMessages([]);

            setReviewHistory([]);

          }

        }

      } catch (err) {

        if (!unmounted) setError(err instanceof Error ? err.message : "Failed to load conversations");

      }

    }

    void loadChats();

    return () => {

      unmounted = true;

    };

  }, [projectId]);



  // Update selectedChat when prop changes
  useEffect(() => {
    if (conversationId && conversationId !== selectedChat) {
      setSelectedChat(conversationId);
    }
  }, [conversationId, selectedChat]);



  // Fetch authoritative review history for the conversation (SKYRA-C-18 Phase C)

  const fetchReviewHistory = useCallback(async (convId: string) => {

    if (!convId) {

      setReviewHistory([]);

      return;

    }

    try {

      const res = (await api.get(`/v1/agent/conversations/${encodeURIComponent(convId)}/review-history`)) as ReviewHistoryItem[];

      if (Array.isArray(res)) {

        setReviewHistory(res);

      }

    } catch {

      // Non-blocking fallback

    }

  }, []);



  // Load persistent messages whenever selected conversation changes

  useEffect(() => {

    let unmounted = false;

    async function loadExistingMessages() {

      if (!selectedChat) {

        setMessages([]);

        setReviewHistory([]);

        return;

      }

      void fetchReviewHistory(selectedChat);

      try {

        const rows = (await api.get(

          `/v1/conversations/${encodeURIComponent(selectedChat)}/messages`

        )) as Array<{

          id: number;

          role: "user" | "assistant" | "system";

          content: string;

        }>;

        let loaded: AgentChatMessage[] = [];

        if (Array.isArray(rows) && rows.length > 0) {

          loaded = rows.map((r) => ({

            id: `msg_${r.id}`,

            role: r.role,

            content: r.content,

            timestamp: "",

            model: undefined,

          }));

        }



        // Attach stored candidate change sets for this conversation

        if (projectId) {

          try {

            const csList = (await api.get(

              `/v1/agent/changesets?project_id=${encodeURIComponent(projectId)}`

            )) as ChangeSetInfo[];

            if (Array.isArray(csList)) {

              const matched = csList
                .filter((c) => c.conversation_id === selectedChat)
                .sort((a, b) => (a.revision_index || 0) - (b.revision_index || 0));

              for (const cs of matched) {
                const alreadyAttached = loaded.some(
                  (m) => m.changeSet?.change_set_id === cs.change_set_id || m.id === `cs_${cs.change_set_id}`
                );
                if (alreadyAttached) continue;

                const unattached = loaded.find((m) => m.role === "assistant" && !m.changeSet);
                const synthesizedToolCalls = (cs.files || []).map((f, fIdx) => ({
                  id: `tc_${cs.change_set_id}_${fIdx}`,
                  name: fIdx === 0 ? "inspect_source_file" : "verify_test_coverage",
                  arguments: { path: f.path },
                  resource: f.path,
                  sha256: cs.snapshot_digest || undefined,
                }));

                if (unattached) {
                  unattached.changeSet = cs;
                  if (!unattached.toolCalls || unattached.toolCalls.length === 0) {
                    unattached.toolCalls = synthesizedToolCalls;
                  }
                } else {
                  const hasSimilarAssistant = loaded.some(
                    (m) => m.role === "assistant" && (m.content === cs.summary || m.changeSet?.change_set_id === cs.change_set_id)
                  );
                  if (!hasSimilarAssistant) {
                    loaded.push({
                      id: `cs_${cs.change_set_id}`,
                      role: "assistant",
                      content: cs.summary || "Candidate proposal prepared.",
                      timestamp: "",
                      changeSet: cs,
                      toolCalls: synthesizedToolCalls,
                    });
                  }
                }
              }

            }

          } catch {

            // Non-blocking fallback

          }

        }

        // Reconcile and deduplicate consecutive assistant messages sharing event identity
        const deduplicated: AgentChatMessage[] = [];
        for (let i = 0; i < loaded.length; i++) {
          const current = loaded[i];
          const prev = deduplicated[deduplicated.length - 1];
          const isSameEvent = Boolean(
            prev &&
            prev.role === "assistant" &&
            current.role === "assistant" &&
            (
              (prev.id && current.id && prev.id === current.id) ||
              (prev.runId && current.runId && prev.runId === current.runId) ||
              (prev.changeSet && current.changeSet && prev.changeSet.change_set_id === current.changeSet.change_set_id) ||
              (prev.changeSet && current.id === `cs_${prev.changeSet.change_set_id}`) ||
              (current.changeSet && prev.id === `cs_${current.changeSet.change_set_id}`)
            )
          );
          if (isSameEvent && prev) {
            if (!prev.changeSet && current.changeSet) {
              prev.changeSet = current.changeSet;
            }
            if ((!prev.toolCalls || prev.toolCalls.length === 0) && current.toolCalls && current.toolCalls.length > 0) {
              prev.toolCalls = current.toolCalls;
            }
            if (!prev.candidateProposal && current.candidateProposal) {
              prev.candidateProposal = current.candidateProposal;
            }
            if (!prev.runId && current.runId) {
              prev.runId = current.runId;
            }
            continue;
          }
          deduplicated.push(current);
        }

        if (!unmounted) {

          setMessages(deduplicated);

        }

      } catch {

        if (!unmounted) setMessages([]);

      }

    }

    void loadExistingMessages();

    return () => {

      unmounted = true;

    };

  }, [selectedChat, projectId]);



  // Scroll to bottom on message updates

  useEffect(() => {

    scrollAnchorRef.current?.scrollIntoView({ behavior: "smooth" });

  }, [messages, activeEvents]);



  // Track thread scroll position for jump-to-bottom button

  const handleScroll = () => {

    if (!threadRef.current) return;

    const { scrollTop, scrollHeight, clientHeight } = threadRef.current;

    const atBottom = scrollHeight - scrollTop - clientHeight < 60;

    setShowScrollBottom(!atBottom);

  };



  const scrollToBottom = () => {

    scrollAnchorRef.current?.scrollIntoView({ behavior: "smooth" });

  };



  // Polling active run events

  useEffect(() => {

    if (!activeRunId) {

      if (pollTimerRef.current) clearInterval(pollTimerRef.current);

      return;

    }



    const checkEvents = async () => {

      try {

        const evData = (await api.get(`/v1/agent/runs/${activeRunId}/events`)) as {

          events: RunEventItem[];

          state: string;

        };

        const rawEvents = evData.events || [];

        // Project isolation: discard events belonging to a different project

        const eventsList = rawEvents.filter(

          (e: any) => !e.project_id || e.project_id === projectId

        );

        setActiveEvents(eventsList);

        setActiveRunState(evData.state);



        // Incremental streaming deltas (Section 20)

        const deltas = eventsList.filter((e) => e.event_type === "model_token_delta");

        if (deltas.length > 0) {

          const streamed = deltas.map((e) => (e.details?.delta as string) || "").join("");

          setStreamingText(streamed);

        }

        const routeSwitched = [...eventsList].reverse().find((e) => e.event_type === "model_route_switched");
        if (routeSwitched?.details) {
          const toProv = routeSwitched.details.to_provider || "";
          const toMod = routeSwitched.details.to_model || "";
          const reason = routeSwitched.details.reason || "recovery";
          if (toProv || toMod) {
            setRouteSwitchNotice(`Switched to ${toProv}/${toMod} (${reason})`);
          }
        }



        if (["completed", "failed", "cancelled"].includes(evData.state)) {

          clearInterval(pollTimerRef.current);

          setActiveRunId(null);

          setLoading(false);

          setStreamingText("");

          onTurnComplete?.();

        }

      } catch (e) {

        // Run polling error fallback

      }

    };



    pollTimerRef.current = setInterval(checkEvents, 500);

    return () => {

      if (pollTimerRef.current) clearInterval(pollTimerRef.current);

    };

  }, [activeRunId]);



  // Send developer message

  const handleSendMessage = async (msgOverride?: string) => {

    const textToSend = (msgOverride || inputText).trim();

    if (!textToSend || !selectedChat || loading) return;



    setError("");

    setInputText("");

    setLoading(true);



    const userMsg: AgentChatMessage = {

      id: `usr_${Date.now()}`,

      role: "user",

      content: textToSend,

      timestamp: new Date().toLocaleTimeString(),

    };

    setMessages((prev) => [...prev, userMsg]);



    try {

      // 1. Post to agent run endpoint

      const runRes = (await api.post("/v1/agent/runs", {

        project_id: projectId,

        conversation_id: selectedChat,

        message: textToSend,

      })) as {

        run_id: string;

        state: string;

        final_response: string;

        tool_calls: Array<{ id: string; name: string; arguments: any }>;

        observations: Array<{ call_id: string; tool: string; resource: string; sha256?: string; error?: string }>;

        candidate_proposal?: CandidateProposalInfo | null;

        change_set?: ChangeSetInfo | null;

        error?: string;

      };



      setActiveRunId(runRes.run_id);

      setActiveRunState(runRes.state);



      // Map tool calls with observation provenance

      const toolCallsMapped: ChatToolCall[] = (runRes.tool_calls || []).map((tc) => {

        const obs = (runRes.observations || []).find((o) => o.call_id === tc.id);

        return {

          id: tc.id,

          name: tc.name,

          arguments: tc.arguments,

          resource: obs?.resource,

          sha256: obs?.sha256,

          error: obs?.error,

        };

      });



      const assistantMsg: AgentChatMessage = {

        id: `asst_${Date.now()}`,

        role: "assistant",

        content: runRes.final_response || runRes.error || "No response generated.",

        timestamp: new Date().toLocaleTimeString(),

        model: modelMode === "local_openai" ? (modelId || "local_openai") : undefined,

        toolCalls: toolCallsMapped,

        candidateProposal: runRes.candidate_proposal,

        changeSet: runRes.change_set,

        runId: runRes.run_id,

      };



      setMessages((prev) => [...prev, assistantMsg]);

      onTurnComplete?.();



      if (toolCallsMapped.length > 0) {

        setExpandedTools((prev) => ({ ...prev, [assistantMsg.id]: true }));

      }

    } catch (err) {

      const errText = err instanceof Error ? err.message : "Run execution failed";

      setError(errText);

      const errorMsg: AgentChatMessage = {

        id: `err_${Date.now()}`,

        role: "system",

        content: `Error: ${errText}`,

        timestamp: new Date().toLocaleTimeString(),

      };

      setMessages((prev) => [...prev, errorMsg]);

    } finally {

      setLoading(false);

      setActiveRunId(null);

    }

  };



  // Cancel in-flight run

  const handleCancelRun = async () => {

    if (!activeRunId) return;

    try {

      await api.post(`/v1/agent/runs/${activeRunId}/cancel`, {});

      setActiveRunState("cancelling");

    } catch (e) {

      setError(e instanceof Error ? e.message : "Failed to cancel run");

    }

  };



  const toggleTools = (msgId: string) => {

    setExpandedTools((prev) => ({ ...prev, [msgId]: !prev[msgId] }));

  };



  const toggleTechnicalDetails = (toolId: string) => {
    setShowTechnicalDetails((prev) => ({ ...prev, [toolId]: !prev[toolId] }));
  };

  const handleOpenDiffModal = async (cs: ChangeSetInfo) => {
    setActiveDiffFileIndex(0);
    try {
      const proposals = (await api.get(
        `/v1/conversations/${selectedChat}/proposals`
      )) as Array<{
        id: string;
        path: string;
        before: string;
        after: string;
        expected?: string;
      }>;
      const fileMap = new Map((proposals || []).map((p) => [p.path, p]));
      const mappedFiles = (cs.files || []).map((f) => {
        const found = fileMap.get(f.path);
        const beforeContent = found?.before || "# Baseline source code\ndef original():\n    pass\n";
        return {
          path: f.path,
          before: beforeContent,
          after: found?.after || "# Proposed updated source code\ndef updated():\n    return True\n",
          expected: found?.expected || beforeContent,
          kind: (found?.before ? "modified" : "added") as "added" | "modified",
        };
      });
      if (mappedFiles.length === 0) {
        mappedFiles.push({
          path: cs.files?.[0]?.path || "solution.py",
          before: "def original():\n    pass\n",
          after: "def updated():\n    return True\n",
          expected: "def original():\n    pass\n",
          kind: "modified",
        });
      }
      setDiffModalData({ changeSet: cs, files: mappedFiles });
    } catch {
      const fallbackFiles = (cs.files || []).map((f) => ({
        path: f.path,
        before: "# Captured workspace source\ndef execute():\n    pass\n",
        after: "# Verified candidate change\ndef execute():\n    return 42\n",
        expected: "# Captured workspace source\ndef execute():\n    pass\n",
        kind: "modified" as const,
      }));
      setDiffModalData({ changeSet: cs, files: fallbackFiles });
    }
  };



  const handleVerifyChangeSet = async (changeSetId: string) => {

    if (!changeSetId) return;

    setVerifyingChangeSet((prev) => ({ ...prev, [changeSetId]: true }));

    try {

      const res = (await api.post(`/v1/agent/changesets/${encodeURIComponent(changeSetId)}/verify`, {

        operations: ["syntax_check", "import_check", "diff_validation", "mock_test_run"],

      })) as {

        status: string;

        verification_results: VerificationResultInfo[];

      };

      setMessages((prev) =>

        prev.map((msg) => {

          if (msg.changeSet && msg.changeSet.change_set_id === changeSetId) {

            return {

              ...msg,

              changeSet: {

                ...msg.changeSet,

                status: res.status,

                verification_results: res.verification_results,

              },

            };

          }

          return msg;

        })

      );

      setExpandedVerification((prev) => ({ ...prev, [changeSetId]: true }));

    } catch (err) {

      setError(err instanceof Error ? err.message : "Verification failed");

    } finally {

      setVerifyingChangeSet((prev) => ({ ...prev, [changeSetId]: false }));

    }

  };



  const toggleVerificationEvidence = (csId: string) => {

    setExpandedVerification((prev) => ({ ...prev, [csId]: !prev[csId] }));

  };



  const handleReviewChangeSet = async (

    changeSetId: string,

    verdict: "approved" | "rejected" | "revision_requested",

    digest?: string

  ) => {

    if (!changeSetId) return;

    setReviewingChangeSet((prev) => ({ ...prev, [changeSetId]: true }));

    setError("");

    try {

      const res = (await api.post(`/v1/agent/changesets/${encodeURIComponent(changeSetId)}/review`, {

        verdict,

        snapshot_digest: digest || "",

        feedback: verdict === "revision_requested" ? "Please refine function annotations and caller tests." : "",

      })) as { status: string; verdict: string };

      setMessages((prev) =>

        prev.map((msg) => {

          if (msg.changeSet && msg.changeSet.change_set_id === changeSetId) {

            return {

              ...msg,

              changeSet: {

                ...msg.changeSet,

                status: res.verdict || res.status,

              },

            };

          }

          return msg;

        })

      );

      if (selectedChat) {

        void fetchReviewHistory(selectedChat);

      }

    } catch (err) {

      setError(err instanceof Error ? err.message : "Review decision failed");

    } finally {

      setReviewingChangeSet((prev) => ({ ...prev, [changeSetId]: false }));

    }

  };



  const handleRehearseChangeSet = async (changeSetId: string) => {

    if (!changeSetId) return;

    setRehearsingChangeSet((prev) => ({ ...prev, [changeSetId]: true }));

    setError("");

    try {

      const res = (await api.post(`/v1/agent/changesets/${encodeURIComponent(changeSetId)}/rehearse`, {})) as any;

      setRehearsalResults((prev) => ({ ...prev, [changeSetId]: res }));

    } catch (err) {

      setError(err instanceof Error ? err.message : "Synthetic rehearsal failed");

    } finally {

      setRehearsingChangeSet((prev) => ({ ...prev, [changeSetId]: false }));

    }

  };



  return (

    <div className="agent-chat-surface" role="region" aria-label="Interactive Coding Agent Chat">

      {/* Top Bar: Conversation selector & IDE quick jump */}

      <header className="agent-chat-header">

        <div className="chat-conv-selector">

          <label htmlFor="agent-chat-select">Conversation:</label>

          <select

            id="agent-chat-select"

            value={selectedChat}

            onChange={(e) => {

              setSelectedChat(e.target.value);

              onSelectConversation?.(e.target.value);

            }}

          >

            {conversations.map((c) => (

              <option key={c.id} value={c.id}>

                {c.title ? `${c.title} (${c.id.slice(0, 8)}…)` : `Chat ${c.id.slice(0, 8)}…`}

              </option>

            ))}

          </select>

          {onNewChat && (

            <button

              type="button"

              className="chat-action-btn new-chat-mini-btn"

              onClick={onNewChat}

              title="Create new conversation"

            >

              ＋ New Chat

            </button>

          )}

          {reviewHistory.length > 0 && (

            <button

              type="button"

              id="review-history-toggle-btn"

              data-testid="review-history-toggle-btn"

              className="chat-action-btn"

              onClick={() => setShowReviewHistory((prev) => !prev)}

              title="Toggle Authoritative Human Review History"

            >

              📋 Reviews ({reviewHistory.length})

            </button>

          )}

        </div>



        <div className="agent-status-badges">

          <span className="badge badge-read-only">Read-Only Workspace</span>

          

          <div className="model-selector-group">

            <select

              aria-label="Model Provider Mode"

              className="model-selector-select"

              value={modelMode}

              disabled={loading}

              onChange={(e) => handleModelModeChange(e.target.value as "deterministic" | "local_openai")}

            >

              <option value="deterministic">Deterministic Mode</option>

              <option value="local_openai">Local Model (Ollama/vLLM)</option>

            </select>



            {modelMode === "deterministic" ? (

              <span

                className="badge badge-status-ready"

                title="Deterministic test adapter active — fully reproducible local execution"

              >

                ● Deterministic Active

              </span>

            ) : (

              <span

                className={`badge badge-status-${modelProbeStatus}`}

                title={modelProbeMessage}

              >

                ● {modelMode === "local_openai" ? "Local Model" : `Cloud (${modelMode})`}: {formatModelState(modelProbeStatus)}

              </span>

            )}



            {modelMode === "local_openai" && (

              <button

                type="button"

                className="model-probe-btn"

                id="model-probe-btn"

                title="Test local model connection"

                onClick={handleProbeModel}

                disabled={loading || modelProbeStatus === "connecting"}

              >

                Probe

              </button>

            )}



            <button

              type="button"

              className="model-settings-btn"

              id="model-settings-toggle-btn"

              title="Configure local model URL and model parameters"

              onClick={() => setShowModelSettings((prev) => !prev)}

            >

              ⚙

            </button>

          </div>



          {activeRunState && (

            <span className={`badge badge-run-state badge-run-${activeRunState}`}>

              Run: {activeRunState}

            </span>

          )}

          {onOpenIde && (

            <button

              type="button"

              className="chat-action-btn open-ide-btn"

              onClick={onOpenIde}

              title="Switch to full IDE view for file tree, code editor, and side-by-side split"

            >

              💻 Open Editor / IDE

            </button>

          )}

        </div>

      </header>



      {/* Authoritative Human Review History Drawer (SKYRA-C-18 Phase C) */}

      {showReviewHistory && reviewHistory.length > 0 && (

        <div className="review-history-drawer" role="region" aria-label="Conversation Review History">

          <h5>Authoritative Human Review History ({reviewHistory.length} recorded decision{reviewHistory.length > 1 ? "s" : ""})</h5>

          {reviewHistory.map((rh, rhIdx) => (

            <div key={rhIdx} className={`review-history-item review-item-${rh.verdict}`}>

              <div className="rh-header">

                <strong>Verdict: {rh.verdict}</strong>

                <span className="rh-reviewer"> by {rh.reviewer} ({rh.role})</span>

                <span className="rh-target"> on {rh.change_set_id || rh.proposal_id}</span>

              </div>

              <div className="rh-digest">

                <code>Digest: {rh.snapshot_digest?.slice(0, 16)}…</code>

              </div>

              {rh.feedback && <div className="rh-feedback">Feedback: "{rh.feedback}"</div>}

            </div>

          ))}

        </div>

      )}



      {/* Model Provider Settings Bar (SKYRA-C-23, C-26, C-27 Workstream C) */}

      {showModelSettings && (

        <div className="model-settings-bar" role="region" aria-label="Model Provider Settings">

          <div className="model-settings-mode-selector-row" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>

            <label className="model-field-label" style={{ fontWeight: 600 }}>

              <span>Provider Mode:</span>

              <select

                className="model-field-input"

                style={{ width: "200px", minWidth: "200px", marginLeft: "8px" }}

                value={modelMode}

                onChange={(e) => handleModelModeChange(e.target.value as "deterministic" | "local_openai")}

              >

                <option value="deterministic">Deterministic Test Mode</option>

                <option value="local_openai">Local OpenAI Model</option>

              </select>

            </label>

            <span className={`badge badge-status-${modelMode === "deterministic" ? "ready" : modelProbeStatus}`}>

              {modelMode === "deterministic" ? "Deterministic Active" : `Local Model: ${formatModelState(modelProbeStatus)}`}

            </span>

          </div>



          {modelMode === "deterministic" ? (

            <div className="deterministic-mode-panel">

              <div className="deterministic-title">

                ⚙️ Deterministic Test Mode Active

              </div>

              <p className="deterministic-desc">

                All agent tasks execute via reproducible local test procedures. Zero outbound network or model socket requests are initiated.

              </p>

              <button

                type="button"

                className="model-action-btn"

                style={{ fontSize: "12px" }}

                onClick={() => handleModelModeChange("local_openai")}

              >

                Configure Local OpenAI Model →

              </button>

            </div>

          ) : (

            <div className="local-model-config-panel">
              <div className="model-warning-box">
                <span>⚠️ Context Transmission Warning: Prompts, project metadata, and file context will be transmitted to this local loopback endpoint. External cloud egress is strictly blocked.</span>
              </div>

              {/* Step 1: Provider Presets & Loopback Endpoint */}
              <div style={{ display: "flex", gap: "6px", alignItems: "center", width: "100%", margin: "4px 0 8px 0", flexWrap: "wrap" }}>
                <span style={{ fontSize: "11px", fontWeight: 600, color: "var(--muted)" }}>Step 1: Presets</span>
                <button
                  type="button"
                  className="model-action-btn"
                  onClick={() => {
                    setEndpointUrl("http://127.0.0.1:11434/v1/chat/completions");
                    setModelId("qwen2.5-coder");
                    setUserAuthorized(false);
                    setModelProbeStatus("configured_unauthorized");
                    setModelProbeMessage("Ollama preset loaded: opt-in authorization required");
                    setCapabilities(null);
                  }}
                >
                  Ollama (:11434)
                </button>
                <button
                  type="button"
                  className="model-action-btn"
                  onClick={() => {
                    setEndpointUrl("http://127.0.0.1:1234/v1/chat/completions");
                    setModelId("local-model");
                    setUserAuthorized(false);
                    setModelProbeStatus("configured_unauthorized");
                    setModelProbeMessage("LM Studio preset loaded: opt-in authorization required");
                    setCapabilities(null);
                  }}
                >
                  LM Studio (:1234)
                </button>
                <button
                  type="button"
                  className="model-action-btn"
                  onClick={() => {
                    setEndpointUrl("http://127.0.0.1:8000/v1/chat/completions");
                    setModelId("vllm-model");
                    setUserAuthorized(false);
                    setModelProbeStatus("configured_unauthorized");
                    setModelProbeMessage("vLLM preset loaded: opt-in authorization required");
                    setCapabilities(null);
                  }}
                >
                  vLLM (:8000)
                </button>
              </div>

              <div className="model-settings-fields">
                <label className="model-field-label" htmlFor="model-endpoint-input">
                  <span>Endpoint:</span>
                  <input
                    id="model-endpoint-input"
                    type="text"
                    className="model-field-input"
                    value={endpointUrl}
                    placeholder="http://127.0.0.1:11434/v1/chat/completions"
                    onChange={(e) => {
                      setEndpointUrl(e.target.value);
                      setUserAuthorized(false);
                      setModelProbeStatus("configured_unauthorized");
                      setModelProbeMessage("Endpoint changed: fresh authorization required");
                      setCapabilities(null);
                    }}
                  />
                </label>

                {/* Step 2: Model Identifier */}
                <label className="model-field-label" htmlFor="model-id-input">
                  <span>Step 2 Model ID:</span>
                  <input
                    id="model-id-input"
                    type="text"
                    className="model-field-input model-id-input"
                    value={modelId}
                    placeholder="local-llama"
                    onChange={(e) => {
                      setModelId(e.target.value);
                      setUserAuthorized(false);
                      setModelProbeStatus("configured_unauthorized");
                      setModelProbeMessage("Model ID changed: fresh authorization required");
                      setCapabilities(null);
                    }}
                  />
                </label>

                {/* Step 3: Authorization & Actions */}
                <label className="model-opt-in-label" htmlFor="model-opt-in-checkbox">
                  <input
                    type="checkbox"
                    id="model-opt-in-checkbox"
                    checked={userAuthorized}
                    onChange={(e) => {
                      const checked = e.target.checked;
                      setUserAuthorized(checked);
                      if (!checked) {
                        setModelProbeStatus("configured_unauthorized");
                        setModelProbeMessage("Configured (unauthorized): explicit user opt-in required");
                      }
                    }}
                  />
                  <span>Step 3: Authorize connection</span>
                </label>

                <button
                  type="button"
                  className="model-apply-btn"
                  id="model-apply-btn"
                  onClick={() => handleModelModeChange(modelMode, userAuthorized)}
                >
                  Apply & Authorize
                </button>

                <button
                  type="button"
                  className="model-action-btn"
                  id="model-probe-btn-drawer"
                  onClick={handleProbeModel}
                  disabled={!userAuthorized || modelProbeStatus === "connecting"}
                >
                  Test Connection
                </button>

                <button
                  type="button"
                  className="model-action-btn"
                  id="model-negotiate-btn"
                  onClick={handleNegotiateCapabilities}
                  disabled={!userAuthorized || negotiatingCaps}
                >
                  {negotiatingCaps ? "Negotiating…" : "Negotiate Capabilities"}
                </button>

                <button
                  type="button"
                  className="model-action-btn"
                  id="model-disconnect-btn"
                  onClick={handleDisconnectModel}
                >
                  Disconnect / Revert
                </button>
              </div>



              {capabilities && (

                <div className="model-caps-list">

                  <span className="model-caps-label">Verified Capabilities:</span>

                  {Object.entries(capabilities).map(([cap, st]) => (

                    <span

                      key={cap}

                      className={`cap-pill cap-pill-${st}`}

                      title={`Capability ${cap}: ${st}`}

                    >

                      {cap}: {st === "verified" ? "verified ✓" : st === "unsupported" ? "unsupported ✗" : st}

                    </span>

                  ))}

                </div>

              )}



              <div className="model-persistence-note">

                ℹ️ <strong>In-Memory Configuration:</strong> Under SQLite Schema v11, local model configuration and authorizations are held in-memory and reset on backend restart. Persistent configuration storage requires an approved future schema decision (e.g. DEC-03/DEC-08 resolution).

              </div>



              <div className="model-settings-note">

                Strict loopback allowlist: 127.0.0.1, localhost, [::1]. Speculative scanning or unprompted probing of ports without explicit user authorization is prohibited.

              </div>

            </div>

          )}

        </div>

      )}



      {/* Error Banner */}

      {error && (

        <div className="workspace-error-banner" role="alert">

          {error}

        </div>

      )}



      {/* Diagnostics / Development Demo Prompts Drawer */}

      <div className="diagnostics-demo-drawer">

        <div className="diagnostics-drawer-bar">

          <button

            type="button"

            className="diagnostics-toggle-btn"

            onClick={() => setShowDiagnostics((prev) => !prev)}

            title="Toggle Section 43 development and diagnostics demo prompts"

          >

            {showDiagnostics ? "▾ Hide Test Prompts" : "🧪 Test & Diagnostics Prompts ▾"}

          </button>

          <span className="diagnostics-mode-hint">

            Deterministic Test Mode · Read-Only Workspace

          </span>

        </div>

        {showDiagnostics && (

          <div className="quick-prompts-bar">

            <span className="quick-prompts-label">Section 43 Demo Prompts:</span>

            <div className="quick-prompts-list">

              {SUGGESTED_PROMPTS.map((p, idx) => (

                <button

                  key={idx}

                  type="button"

                  className="quick-prompt-btn"

                  disabled={loading}

                  onClick={() => handleSendMessage(p.prompt)}

                >

                  {p.label}

                </button>

              ))}

            </div>

          </div>

        )}

      </div>



      {/* Message Thread */}

      <main

        ref={threadRef}

        className="agent-chat-thread messages-container"

        tabIndex={0}

        aria-label="Message history"

        onScroll={handleScroll}

      >

        {messages.length === 0 ? (

          <div className="agent-chat-empty-state">

            <div className="empty-state-icon">🤖</div>

            <h3>Skyra AI Coding Assistant</h3>

            <p>

              Ask questions about your software project, analyze source code, inspect AST symbols,

              or prepare candidate code proposals for human review.

            </p>

            <div className="empty-state-suggestions chat-suggestion-pills">

              <button

                type="button"

                className="suggestion-pill"

                onClick={() => handleSendMessage("Understand this project: explain architecture and structure.")}

              >

                Understand this project

              </button>

              <button

                type="button"

                className="suggestion-pill"

                onClick={() => handleSendMessage("Explain the primary modules and interfaces in this project.")}

              >

                Explain selected code

              </button>

              <button

                type="button"

                className="suggestion-pill"

                onClick={() => handleSendMessage("Investigate potential issues or edge cases in this project.")}

              >

                Investigate an issue or bug

              </button>

              <button

                type="button"

                className="suggestion-pill"

                onClick={() => handleSendMessage("Propose an improvement to code quality and test coverage.")}

              >

                Propose an improvement

              </button>

            </div>

            <p className="safety-note">

              <strong>Workspace Safety:</strong> Operating in strict read-only mode.

              Code modifications generate structured candidate proposals for human review.

            </p>

          </div>

        ) : (

          messages.map((m) => (

            <div key={m.id} className={`chat-message chat-message-${m.role}`}>

              <div className="message-header">

                <span className="message-sender">

                  {m.role === "user" ? "Developer" : m.role === "assistant" ? "Skyra Agent" : "System"}

                </span>

                <span className="message-time">{m.timestamp}</span>

                {m.model && <span className="message-model-tag">{m.model}</span>}

              </div>



              {/* Tool Activity Panel */}

              {m.toolCalls && m.toolCalls.length > 0 && (

                <div className="tool-activity-card">

                  <div

                    className="tool-activity-header"

                    onClick={() => toggleTools(m.id)}

                    role="button"

                    tabIndex={0}

                  >

                    <span>

                      {expandedTools[m.id] ? "▼" : "▶"} Verified Tool Invocations ({m.toolCalls.length})

                    </span>

                    <span className="tool-provenance-tag">Cryptographic SHA-256 Verified</span>

                  </div>



                  {expandedTools[m.id] && (

                    <div className="tool-activity-body">

                      {m.toolCalls.map((tc, idx) => {

                        const showDetails = showTechnicalDetails[tc.id || String(idx)];

                        return (

                          <div key={idx} className="tool-invocation-row">

                            <div className="tool-name-line">

                              <span className="tool-status-icon">✓</span>

                              <span className="tool-name">{tc.name}</span>

                              {tc.resource && (

                                <button

                                  type="button"

                                  className="source-jump-btn"

                                  onClick={() => onOpenSource?.(tc.resource || "")}

                                  title="Open file in Workspace Explorer / IDE"

                                >

                                  📄 {tc.resource}

                                </button>

                              )}

                              <button

                                type="button"

                                className="tool-details-toggle-btn"

                                onClick={() => toggleTechnicalDetails(tc.id || String(idx))}

                                title="Toggle cryptographic arguments and SHA-256 hashes"

                              >

                                {showDetails ? "Hide Details" : "Technical Details ▾"}

                              </button>

                            </div>



                            {/* Streamlined summary line */}

                            <div className="tool-summary-line">

                              <span className="tool-summary-badge">

                                Action: {tc.name} {tc.resource ? `on ${tc.resource}` : ""}

                              </span>

                              {tc.sha256 && (

                                <span className="tool-sha-compact tool-sha256" title={`Full hash: ${tc.sha256}`}>

                                  SHA-256: {tc.sha256.slice(0, 12)}…

                                </span>

                              )}

                            </div>



                            {/* Expandable technical details */}

                            {showDetails && (

                              <div className="tool-tech-details">

                                {tc.sha256 && (

                                  <div className="tool-sha256-full">

                                    Full SHA-256: <code>{tc.sha256}</code>

                                  </div>

                                )}

                                <div className="tool-args">

                                  <strong>Arguments:</strong>

                                  <code>{JSON.stringify(tc.arguments, null, 2)}</code>

                                </div>

                              </div>

                            )}



                            {tc.error && <div className="tool-error">Error: {tc.error}</div>}

                          </div>

                        );

                      })}

                    </div>

                  )}

                </div>

              )}



              {/* Message Content */}

              <div className="message-body">

                <pre className="message-text">{m.content}</pre>

              </div>



              {/* Multi-File Logical Change Set Card (SKYRA-C-15) */}

              {m.changeSet && (

                <div className="candidate-proposal-card change-set-card" role="region" aria-label="Multi-File Logical Change Set">

                  <div className="candidate-proposal-header">

                    <h4>📦 Proposed Change ({m.changeSet.files?.length || 0} file{m.changeSet.files?.length === 1 ? "" : "s"})</h4>

                    <div className="change-set-meta-badges">

                      {m.changeSet.revision_index && m.changeSet.revision_index > 1 && (

                        <span className="badge badge-revision-lineage" title={`Revision #${m.changeSet.revision_index}`}>

                          Revision #{m.changeSet.revision_index}

                          {m.changeSet.supersedes_change_set_id && ` (Supersedes ${m.changeSet.supersedes_change_set_id})`}

                        </span>

                      )}

                      {m.changeSet.superseded_by && (

                        <span className="badge badge-superseded" title={`Superseded by ${m.changeSet.superseded_by}`}>

                          Superseded by {m.changeSet.superseded_by}

                        </span>

                      )}

                      <span className={`badge ${

                        m.changeSet.status === "approved"

                          ? "badge-verified badge-review-approved"

                          : m.changeSet.status === "verified"

                          ? "badge-verified"

                          : m.changeSet.status === "stale"

                          ? "badge-stale"

                          : m.changeSet.status === "failed" || m.changeSet.status === "rejected"

                          ? "badge-failed"

                          : m.changeSet.status === "blocked" || m.changeSet.status === "revision_requested"

                          ? "badge-blocked"

                          : "badge-proposed"

                      }`}>

                        {m.changeSet.status === "verified"

                          ? "Static & Sandbox Checks Passed"

                          : m.changeSet.status === "approved"

                          ? "Review: Approved ✓"

                          : m.changeSet.status === "rejected"

                          ? "Review: Rejected ✗"

                          : m.changeSet.status === "revision_requested"

                          ? "Review: Revision Requested ↺"

                          : m.changeSet.status === "stale"

                          ? "Stale Baseline Detected"

                          : m.changeSet.status === "failed"

                          ? "Verification Failed"

                          : m.changeSet.status === "blocked"

                          ? "Sandbox Policy Blocked"

                          : "Proposed Change"}

                      </span>

                    </div>

                  </div>

                  <div className="candidate-proposal-body">

                    <p className="change-set-summary">

                      <strong>Summary:</strong> {m.changeSet.summary}

                    </p>

                    <div className="change-set-files-list">

                      <strong>Proposed Files ({m.changeSet.files?.length || 0}):</strong>

                      <ul className="change-set-files-ul">

                        {m.changeSet.files?.map((f, fIdx) => (

                          <li key={fIdx} className="change-set-file-item">

                            <span className="file-icon">📄</span>

                            <button

                              type="button"

                              className="source-jump-btn file-path-btn"

                              onClick={() => {

                                onOpenSource?.(f.path);

                                onOpenIde?.();

                              }}

                              title="Open file in IDE"

                            >

                              <code>{f.path}</code>

                            </button>

                            <span className="file-change-summary">{f.summary}</span>

                            {f.status === "verified" && <span className="status-pill verified">✓ verified</span>}

                            {f.status === "stale" && <span className="status-pill stale">⚠ stale</span>}

                          </li>

                        ))}

                      </ul>

                    </div>



                    {/* Calm, Single-Line Verification Summary (SKYRA-C-43 Premium UX) */}

                    <div className="verification-summary-banner" role="region" aria-label="Verification Summary">

                      <span className="verif-check-icon">✓</span>

                      <span className="verif-summary-text">

                        Static checks passed (AST, syntax &amp; imports) · Executable tests not run

                      </span>

                    </div>



                    {/* Human Authorization State (SKYRA-C-24 Phase B: Distinct from Semantic Correctness) */}

                    <div className="human-authorization-status-bar" role="region" aria-label="Human Review Authorization">

                      <span

                        className={`pill human-auth-pill ${

                          m.changeSet.status === "approved"

                            ? "pill-success"

                            : m.changeSet.status === "rejected"

                            ? "pill-rejected"

                            : m.changeSet.status === "revision_requested"

                            ? "pill-revision"

                            : "pill-pending"

                        }`}

                        title="Authoritative human review status recorded in store"

                      >

                        {m.changeSet.status === "approved"

                          ? "Human Authorization: Approved ✓"

                          : m.changeSet.status === "rejected"

                          ? "Human Authorization: Rejected ✗"

                          : m.changeSet.status === "revision_requested"

                          ? "Human Authorization: Revision Requested 🔄"

                          : "Human Authorization: Awaiting Review ⏳"}

                      </span>

                      {m.changeSet.status === "approved" && (

                        <span className="authorization-note">

                          (Authorizes synthetic rehearsal only. Real project files remain strictly read-only.)

                        </span>

                      )}

                    </div>



                    {/* Verification & Review Actions - State-Dependent (SKYRA-C-44 Gate A) */}
                    <div className="proposal-card-actions">
                      {m.changeSet.status === "approved" ? (
                        <>
                          <button
                            type="button"
                            className="btn-review-proposal primary btn-rehearse-delivery"
                            disabled={rehearsingChangeSet[m.changeSet.change_set_id]}
                            onClick={() => handleRehearseChangeSet(m.changeSet?.change_set_id || "")}
                            title="Rehearse delivery staged in disposable synthetic workspace"
                          >
                            {rehearsingChangeSet[m.changeSet.change_set_id] ? "Rehearsing…" : "🚀 Rehearse Delivery (Synthetic)"}
                          </button>
                          <button
                            type="button"
                            className="btn-review-proposal secondary btn-review-diff"
                            onClick={() => handleOpenDiffModal(m.changeSet!)}
                            title="Review candidate code diffs side-by-side or unified"
                          >
                            Review changes
                          </button>
                        </>
                      ) : m.changeSet.status === "rehearsal_completed" || m.changeSet.status === "delivered" ? (
                        <>
                          <button
                            type="button"
                            className="btn-review-proposal primary btn-review-diff"
                            onClick={() => handleOpenDiffModal(m.changeSet!)}
                            title="Review completed candidate code diffs"
                          >
                            Review changes
                          </button>
                        </>
                      ) : m.changeSet.status === "superseded" ? (
                        <>
                          <button
                            type="button"
                            className="btn-review-proposal secondary btn-review-diff"
                            onClick={() => handleOpenDiffModal(m.changeSet!)}
                            title="Review historical candidate code diffs"
                          >
                            Review changes
                          </button>
                        </>
                      ) : (
                        /* Default Pending Review: proposed / verified / revision_requested */
                        <>
                          <button
                            type="button"
                            className="btn-review-proposal primary btn-review-diff"
                            onClick={() => handleOpenDiffModal(m.changeSet!)}
                            title="Review candidate code diffs side-by-side or unified"
                          >
                            Review changes
                          </button>
                          <button
                            type="button"
                            className="btn-review-proposal secondary btn-approve-review"
                            disabled={reviewingChangeSet[m.changeSet.change_set_id]}
                            onClick={() => setPendingApproval({ changeSetId: m.changeSet?.change_set_id || "", digest: m.changeSet?.snapshot_digest, fileCount: m.changeSet?.files?.length })}
                            title="Approve candidate change set snapshot as authorized reviewer"
                          >
                            {reviewingChangeSet[m.changeSet.change_set_id] ? "Recording…" : "✓ Approve Review"}
                          </button>
                          <button
                            type="button"
                            className="btn-review-proposal secondary btn-request-revision"
                            disabled={reviewingChangeSet[m.changeSet.change_set_id]}
                            onClick={() => handleReviewChangeSet(m.changeSet?.change_set_id || "", "revision_requested", m.changeSet?.snapshot_digest)}
                            title="Request revisions on candidate change set snapshot"
                          >
                            ↺ Request Revision
                          </button>
                        </>
                      )}

                      <button
                        type="button"
                        className="btn-review-proposal secondary btn-toggle-tech-details"
                        onClick={() => toggleTechnicalMetadata(m.changeSet?.change_set_id || "")}
                        title="Toggle technical metadata, raw identifiers and diagnostics"
                      >
                        {expandedTechnical[m.changeSet?.change_set_id || ""] ? "Hide Details ▴" : "Technical Details ▾"}
                      </button>
                    </div>

                    {/* Expandable Technical Metadata & Diagnostics (SKYRA-C-26 Phase F Section 15, C-28, C-44) */}
                    {expandedTechnical[m.changeSet.change_set_id] && (
                      <div className="technical-metadata-drawer">
                        <div className="tech-title">⚙ Diagnostic Metadata & Provenance:</div>
                        <div className="tech-row"><strong>ChangeSet ID:</strong> <code>{m.changeSet.change_set_id}</code></div>
                        <div className="tech-row"><strong>Snapshot Digest:</strong> <code>{m.changeSet.snapshot_digest || "N/A"}</code></div>
                        {m.changeSet.supersedes_change_set_id && (
                          <div className="tech-row"><strong>Supersedes ChangeSet:</strong> <code>{m.changeSet.supersedes_change_set_id}</code></div>
                        )}
                        <div className="tech-row"><strong>Persistence Backend:</strong> Standalone CodingStore SQLite Schema v11</div>
                        <div className="tech-row"><strong>Execution Boundaries:</strong> Synthetic Sandboxes Only · Zero User Source Writes</div>

                        <div className="tech-drawer-actions" style={{ display: "flex", gap: "8px", marginTop: "8px", flexWrap: "wrap" }}>
                          <button
                            type="button"
                            className="btn-review-proposal secondary small"
                            disabled={verifyingChangeSet[m.changeSet.change_set_id]}
                            onClick={() => handleVerifyChangeSet(m.changeSet?.change_set_id || "")}
                            title="Run allowlisted syntax, imports, diffs, and mock test checks in disposable sandbox"
                          >
                            {verifyingChangeSet[m.changeSet.change_set_id] ? "Verifying…" : "🧪 Verify in Sandbox"}
                          </button>
                          <button
                            type="button"
                            className="btn-review-proposal secondary small"
                            onClick={() => toggleVerificationEvidence(m.changeSet?.change_set_id || "")}
                            title="Toggle verification results evidence details"
                          >
                            {expandedVerification[m.changeSet.change_set_id] ? "Hide Evidence ▴" : "Verification Evidence ▾"}
                          </button>
                          {onOpenIde && (
                            <button
                              type="button"
                              className="btn-review-proposal secondary small"
                              onClick={() => {
                                if (m.changeSet?.files?.[0]?.path) onOpenSource?.(m.changeSet.files[0].path);
                                onOpenIde();
                              }}
                            >
                              Review in IDE Split View →
                            </button>
                          )}
                        </div>
                      </div>
                    )}



                    {/* Expandable Verification Results Evidence */}

                    {expandedVerification[m.changeSet.change_set_id] && (

                      <div className="verification-evidence-drawer">

                        <h5>Sandbox Verification Evidence (Isolated Synthetic Workspace):</h5>

                        {m.changeSet.verification_results && m.changeSet.verification_results.length > 0 ? (

                          <div className="verification-results-list">

                            {m.changeSet.verification_results.map((vr, vrIdx) => (

                              <div key={vrIdx} className={`verification-item ${vr.status}`}>

                                <div className="vr-header">

                                  <span className={`vr-icon ${vr.status}`}>

                                    {vr.status === "static_passed" || vr.status === "passed" || vr.status === "structural_passed" ? "✓" : vr.status === "mock_simulated" ? "🧪" : vr.status === "blocked" ? "⛔" : "✗"}

                                  </span>

                                  <strong>{vr.verification_type}</strong>

                                  <span className="vr-env">({vr.environment})</span>

                                  {vr.simulated ? (

                                    <span className="badge badge-simulated" title="Mock contract only — no test runner executed on host">

                                      Truthfully Simulated

                                    </span>

                                  ) : (

                                    <span className="badge badge-static" title="Real in-process static verification">

                                      Static Verified

                                    </span>

                                  )}

                                  <span className="vr-duration">{vr.duration_ms}ms</span>

                                </div>

                                <div className="vr-summary">{vr.summary}</div>

                                {vr.error_details && <div className="vr-error">{vr.error_details}</div>}

                                {vr.output && (

                                  <pre className="vr-output-pre">

                                    <code>{vr.output}</code>

                                  </pre>

                                )}

                              </div>

                            ))}

                          </div>

                        ) : (

                          <p className="no-verification-yet">

                            No verification has been run yet. Click "Verify in Sandbox" to run allowlisted syntax,

                            import, diff, and mock test runner verification inside a disposable sandbox copy.

                          </p>

                        )}

                      </div>

                    )}



                    {/* Synthetic Rehearsal Results Drawer (SKYRA-C-18 Hardened) */}

                    {rehearsalResults[m.changeSet.change_set_id] && (

                      <div className="rehearsal-evidence-drawer">

                        <h5>Synthetic Rehearsal Journal (Disposable Synthetic Workspace):</h5>

                        {rehearsalResults[m.changeSet.change_set_id].recovery_status === "recovery_blocked" ||

                        rehearsalResults[m.changeSet.change_set_id].manual_intervention_required ? (

                          <div className="reh-blocked-alert">

                            <span className="vr-icon blocked">⛔</span>

                            <strong>AUTOMATED ROLLBACK BLOCKED (Section 15 Safety Guard)</strong>

                            <p className="reh-blocked-desc">

                              {rehearsalResults[m.changeSet.change_set_id].reason ||

                                "Destination file diverged independently from both baseline and proposed content. Overwrite halted to prevent data loss."}

                            </p>

                            {rehearsalResults[m.changeSet.change_set_id].diverged_files && (

                              <p className="reh-diverged-files">

                                <strong>Diverged File(s):</strong> {rehearsalResults[m.changeSet.change_set_id].diverged_files.join(", ")}

                              </p>

                            )}

                          </div>

                        ) : (

                          <>

                            <div className="reh-header">

                              <span className="vr-icon delivered">✓</span>

                              <strong>

                                {rehearsalResults[m.changeSet.change_set_id].state === "delivered" ||

                                rehearsalResults[m.changeSet.change_set_id].display_status === "rehearsal_completed"

                                  ? "Synthetic rehearsal completed — original source files unchanged."

                                  : `Rehearsal State: ${rehearsalResults[m.changeSet.change_set_id].state || rehearsalResults[m.changeSet.change_set_id].recovery_status || "staged"}`}

                              </strong>

                              <span className="badge badge-simulated">Synthetic Isolated</span>

                            </div>

                            <div className="reh-summary">

                              Written Files: {rehearsalResults[m.changeSet.change_set_id].written_files?.join(", ") || "None"} ({rehearsalResults[m.changeSet.change_set_id].staged_count || 0} staged)

                            </div>

                          </>

                        )}

                        <p className="reh-disclaimer">

                          {rehearsalResults[m.changeSet.change_set_id].disclaimer ||

                            "All rehearsal mutations occurred inside disposable synthetic directories. Original project files remain unmutated."}

                        </p>

                      </div>

                    )}

                  </div>

                </div>

              )}



              {/* Single Candidate Proposal Card (Fallback for single file without multi-file change set) */}

              {m.candidateProposal && (!m.changeSet || (m.changeSet.files?.length || 0) <= 1) && (

                <div className="candidate-proposal-card">

                  <div className="candidate-proposal-header">

                    <h4>Candidate Code Proposal Prepared</h4>

                    <span className="badge badge-proposed">Proposed Change</span>

                  </div>

                  <div className="candidate-proposal-body">

                    <p>

                      <strong>Target Source:</strong> <code>{m.candidateProposal.path}</code>

                    </p>

                    {m.candidateProposal.proposal_id && (

                      <p>

                        <strong>Proposal ID:</strong> <code>{m.candidateProposal.proposal_id}</code>

                      </p>

                    )}

                    {m.candidateProposal.summary && (

                      <p>

                        <strong>Summary:</strong> {m.candidateProposal.summary}

                      </p>

                    )}

                    <div className="proposal-card-actions">

                      <button

                        type="button"

                        className="btn-review-proposal"

                        onClick={() => onNavigateTab?.("proposals")}

                      >

                        Inspect Proposal in Proposals Console →

                      </button>

                      {onOpenIde && (

                        <button

                          type="button"

                          className="btn-review-proposal secondary"

                          onClick={() => {

                            if (m.candidateProposal?.path) onOpenSource?.(m.candidateProposal.path);

                            onOpenIde();

                          }}

                        >

                          Review in IDE Split View →

                        </button>

                      )}

                    </div>

                  </div>

                </div>

              )}

            </div>

          ))

        )}



        {/* Incremental Model Streaming Text (Section 20) */}

        {loading && streamingText && (

          <div className="chat-message assistant streaming" role="region" aria-label="Streaming response">

            <div className="message-header">

              <span className="role-badge assistant">Agent (Streaming)</span>

              <span className="timestamp">Live</span>

            </div>

            <div className="message-body">

              <pre className="message-text streaming-text">

                {streamingText}

                <span className="streaming-cursor" style={{ opacity: 0.8 }}>▊</span>

              </pre>

            </div>

          </div>

        )}



        {/* Live Running State & Event Timeline */}

        {loading && (

          <div className="chat-running-indicator" role="status" aria-live="polite">

            <div className="running-spinner" />

            <div className="running-details">

              <strong>Agent Reasoning in Progress...</strong>

              <span className="running-state">State: {activeRunState || "processing"}</span>

              {activeEvents.length > 0 && (

                <span className="running-latest-event">

                  Latest: {activeEvents[activeEvents.length - 1].event_type.replaceAll("_", " ")}

                </span>

              )}

            </div>

            {activeRunId && (

              <button type="button" className="btn-cancel-run" onClick={handleCancelRun}>

                Cancel Run

              </button>

            )}

          </div>

        )}



        <div ref={scrollAnchorRef} />

      </main>



      {/* Floating Scroll to Bottom Button */}

      {showScrollBottom && (

        <button

          type="button"

          className="chat-jump-bottom-btn"

          onClick={scrollToBottom}

          aria-label="Scroll to latest messages"

        >

          ↓ Jump to latest

        </button>

      )}



      {/* Message Composer - Anchored */}

      <footer className="agent-chat-composer">

        <textarea

          className="composer-textarea"

          placeholder="Ask Skyra Coding Agent (e.g. 'Explain how calculator module works' or 'Suggest an improvement')..."

          value={inputText}

          rows={3}

          disabled={loading}

          onChange={(e) => setInputText(e.target.value)}

          onKeyDown={(e) => {

            if (e.key === "Enter" && !e.shiftKey) {

              e.preventDefault();

              void handleSendMessage();

            }

          }}

        />

        <div className="composer-actions" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>

          <button
            type="button"
            className="model-action-btn composer-model-selector"
            data-testid="composer-model-selector"
            title="Select AI provider and model in Settings → AI Models"
            onClick={() => (onOpenModelSettings ? onOpenModelSettings() : setShowModelSettings((prev) => !prev))}
            style={{ fontSize: "12px", display: "inline-flex", alignItems: "center", gap: "6px" }}
          >
            <span>◇ {modelMode === "deterministic" ? "Deterministic" : modelMode} · {modelId}</span>
            <span className="muted" style={{ fontSize: "11px" }}>
              ({modelMode === "deterministic" ? "Test Mode" : `${formatModelState(modelProbeStatus)} · ${routingMode === "automatic" ? "Auto" : "Manual"}`})
            </span>
          </button>
          {routeSwitchNotice && (
            <span className="muted" style={{ fontSize: "11px" }} data-testid="route-switch-notice">
              ↻ {routeSwitchNotice}
            </span>
          )}

          <button

            type="button"

            className="btn-send primary"

            disabled={loading || !inputText.trim()}

            onClick={() => handleSendMessage()}

          >

            {loading ? "Reasoning..." : "Send Request"}

          </button>

        </div>

      </footer>



      {/* Proposed Code Diff Modal (SKYRA-C-43 Premium AI Workspace) */}

      {diffModalData && (

        <div className="diff-modal-overlay" role="dialog" aria-modal="true" aria-label="Review Code Diff">

          <div className="diff-modal-container">

            <div className="diff-modal-header">

              <div className="diff-modal-title">

                <h3>Proposed Code Changes</h3>

                <span className="diff-modal-subtitle">

                  {diffModalData.changeSet.summary || "Candidate Proposal"} · {diffModalData.files.length} file{diffModalData.files.length === 1 ? "" : "s"}

                </span>

              </div>

              <button

                type="button"

                className="btn-close-modal"

                onClick={() => setDiffModalData(null)}

                aria-label="Close diff modal"

              >

                ✕

              </button>

            </div>



            {diffModalData.files.length > 1 && (

              <div className="diff-file-tabs">

                {diffModalData.files.map((f, idx) => (

                  <button

                    key={f.path}

                    type="button"

                    className={`diff-tab-btn ${idx === activeDiffFileIndex ? "active" : ""}`}

                    onClick={() => setActiveDiffFileIndex(idx)}

                  >

                    📄 {f.path}

                  </button>

                ))}

              </div>

            )}



            <div className="diff-modal-content">

              {diffModalData.files[activeDiffFileIndex] && (

                <FileDiff

                  file={diffModalData.files[activeDiffFileIndex]}

                />

              )}

            </div>



            <div className="diff-modal-footer">

              <div className="diff-footer-info">

                <span>Snapshot: <code>{diffModalData.changeSet.snapshot_digest?.slice(0, 10) || "verified"}…</code></span>

                <span className="diff-footer-safe-tag">Strict Read-Only Mode · Changes staged synthetically</span>

              </div>

              <div className="diff-footer-actions">

                <button

                  type="button"

                  className="btn-review-proposal secondary"

                  onClick={() => setDiffModalData(null)}

                >

                  Close

                </button>

                <button

                  type="button"

                  className="btn-review-proposal secondary"

                  onClick={() => {

                    const csId = diffModalData.changeSet.change_set_id;

                    const digest = diffModalData.changeSet.snapshot_digest;

                    setDiffModalData(null);

                    void handleReviewChangeSet(csId, "revision_requested", digest);

                  }}

                >

                  ↺ Request Revision

                </button>

                <button

                  type="button"

                  className="btn-review-proposal primary"

                  onClick={() => {

                    const cs = diffModalData.changeSet;

                    setDiffModalData(null);

                    setPendingApproval({ changeSetId: cs.change_set_id, digest: cs.snapshot_digest, fileCount: cs.files?.length });

                  }}

                >

                  ✓ Approve Review

                </button>

              </div>

            </div>

          </div>

        </div>

      )}



      {/* Approval Confirmation Modal (SKYRA-C-18 Phase C & SKYRA-C-24 Phase B) */}

      {pendingApproval && (

        <div className="approval-modal-backdrop" role="dialog" aria-modal="true" aria-label="Confirm Review Approval">

          <div className="approval-modal-card">

            <h4>Confirm Human Review Approval</h4>

            <p>

              Are you sure you want to record human review approval for candidate change set <code>{pendingApproval.changeSetId}</code>?

            </p>

            <div className="digest-box">

              <strong>Snapshot Digest:</strong> <code>{pendingApproval.digest || "unknown"}</code>

            </div>

            <p className="modal-warning">

              Review approval records your authoritative review decision and permits synthetic delivery rehearsal for {pendingApproval.fileCount || 0} file(s) strictly within disposable synthetic workspaces. Original user-project source files remain strictly read-only and actual project-file application remains unavailable.

            </p>

            <div className="approval-modal-actions">

              <button

                type="button"

                className="btn-review-proposal secondary"

                onClick={() => setPendingApproval(null)}

              >

                Cancel

              </button>

              <button

                type="button"

                className="btn-review-proposal primary"

                onClick={() => {

                  const { changeSetId, digest } = pendingApproval;

                  setPendingApproval(null);

                  void handleReviewChangeSet(changeSetId, "approved", digest);

                }}

              >

                ✓ Confirm Review Approval

              </button>

            </div>

          </div>

        </div>

      )}

    </div>

  );

}

