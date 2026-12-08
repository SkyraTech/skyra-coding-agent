//! Reusable fixed-loopback native transport. No credential values enter renderer state.
use base64::Engine;
use reqwest::{Client, Method};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{io::Read, path::PathBuf, time::Duration};

#[derive(Debug, Serialize)]
pub struct BridgeError {
    pub code: &'static str,
    pub uncertain: bool,
}
fn error(code: &'static str, uncertain: bool) -> BridgeError {
    BridgeError { code, uncertain }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Config {
    port: u16,
    controller_token_dpapi: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ServiceRequest {
    pub method: String,
    pub path: String,
    pub body: Option<Value>,
}
struct Credentials {
    port: u16,
    token: String,
}
pub struct Bridge {
    credentials: Option<Credentials>,
    client: Option<Client>,
}

fn id(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 64
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
}

/// The renderer cannot choose a host, credential, file path, generic process or policy.
pub fn allowed(method: &str, path: &str) -> bool {
    if path.len() > 512 || !path.is_ascii() {
        return false;
    }
    let (route, query) = path
        .split_once('?')
        .map_or((path, None), |(r, q)| (r, Some(q)));
    let parts: Vec<_> = route.split('/').collect();
    let get = match parts.as_slice() {
        ["", "v1", "projects"
        | "coding-service"
        | "health"
        | "model-providers"
        | "provider-credentials"
        | "provider-models"] => true,
        ["", "v1", "projects", p, "dashboard" | "coding-connections" | "build-jobs" | "coding-workspace" | "coding-setup"
        | "source-setup" | "source-activation" | "model-bindings"] => id(p),
        ["", "v1", "projects", p, "model-binding-requests", r] => id(p) && id(r),
        ["", "v1", "conversations", s, "messages" | "coding-history" | "message-page" | "message-window" | "model-turns"
        | "attachments"] => id(s),
        ["", "v1", "projects", p, "chats", s] => id(p) && id(s),
        ["", "v1", "model-turns", t] => id(t),
        ["", "v1", "model-turns", t, "dispatch"] => id(t),
        ["", "v1", "conversations", s, "goals"] => id(s),
        ["", "v1", "conversations", s, "goals", g, "requests", r] => id(s) && id(g) && id(r),
        ["", "v1", "conversations", s, "goal-runs", r] => id(s) && id(r),
        ["", "v1", "conversations", s, "goal-runs", r, "followup" | "outcome"] => id(s) && id(r),
        ["", "v1", "conversations", s, "goal-runs", r, "failure-policy" | "verification-policy", "review"] => {
            id(s) && id(r)
        }
        ["", "v1", "conversations", s, "goal-runs", r, "followup" | "outcome" | "failure-policy" | "verification-policy", "requests", i] => {
            id(s) && id(r) && id(i)
        }
        ["", "v1", "conversations", s, "attachments", a] => id(s) && id(a),
        ["", "v1", "conversations", s, "attachments", a, "content"] => id(s) && id(a),
        ["", "v1", "conversations", s, "documents", j]
        | ["", "v1", "conversations", s, "documents", j, "artifacts" | "content"] => id(s) && id(j),
        ["", "v1", "conversations", s, "changes", p] => id(s) && id(p),
        ["", "v1", "conversations", s, "changes", p, "requests", r] => id(s) && id(p) && id(r),
        ["", "v1", "conversations", s, "changes", p, "delivery"] => id(s) && id(p),
        ["", "v1", "conversations", s, "changes", p, "delivery", "requests", r] => {
            id(s) && id(p) && id(r)
        }
        ["", "v1", "conversations", s, "changes", p, "delivery", "recovery"] => id(s) && id(p),
        ["", "v1", "conversations", s, "changes", p, "delivery", "recovery", "requests", r] => {
            id(s) && id(p) && id(r)
        }
        ["", "v1", "coding-tasks", t, "source-delivery" | "revision"] => id(t),
        ["", "v1", "coding-tasks" | "build-jobs" | "repair-proposals" | "approvals" | "coding-runs", t] => {
            id(t)
        }
        _ => false,
    };
    if method == "GET" && get {
        if matches!(
            parts.as_slice(),
            ["", "v1", "conversations", _, "documents", _, "content"]
        ) {
            let Some(query) = query else {
                return false;
            };
            let mut seen = std::collections::HashSet::new();
            let valid = query.split('&').all(|part| {
                let Some((key, value)) = part.split_once('=') else {
                    return false;
                };
                if !seen.insert(key) {
                    return false;
                }
                if key == "name" {
                    return matches!(
                        value,
                        "original.docx"
                            | "output.docx"
                            | "output.pdf"
                            | "content.md"
                            | "content.json"
                            | "document.json"
                    ) || (1..=10).any(|page| value == format!("preview-{page:03}.png"));
                }
                if value.is_empty() || !value.bytes().all(|b| b.is_ascii_digit()) {
                    return false;
                }
                match value.parse::<u64>() {
                    Ok(number) => match key {
                        "offset" => number <= 24_000_000,
                        "limit" => (1..=32768).contains(&number),
                        _ => false,
                    },
                    Err(_) => false,
                }
            });
            return valid && seen.contains("name");
        }
        let Some(query) = query else {
            return true;
        };
        let mut seen = std::collections::HashSet::new();
        return query.split('&').all(|part| {
            let Some((key, value)) = part.split_once('=') else {
                return false;
            };
            if value.is_empty() || !value.bytes().all(|b| b.is_ascii_digit()) || !seen.insert(key) {
                return false;
            }
            let Ok(number) = value.parse::<u64>() else {
                return false;
            };
            if number > i64::MAX as u64 {
                return false;
            }
            match parts.as_slice() {
                ["", "v1", "conversations", _, "messages"] => match key {
                    "after" => true,
                    "limit" => (1..=200).contains(&number),
                    _ => false,
                },
                ["", "v1", "conversations", _, "message-page"] => match key {
                    "before" => true,
                    "limit" => (1..=50).contains(&number),
                    _ => false,
                },
                ["", "v1", "conversations", _, "message-window"] => match key {
                    "message" => number > 0 && number <= 9007199254740991,
                    "limit" => (1..=50).contains(&number),
                    _ => false,
                },
                ["", "v1", "conversations", _, "attachments"] => match key {
                    "before" => number <= 9007199254740991,
                    "limit" => (1..=50).contains(&number),
                    _ => false,
                },
                ["", "v1", "conversations", _, "attachments", _, "content"] => match key {
                    "offset" => number <= 1048576,
                    "limit" => (1..=32768).contains(&number),
                    _ => false,
                },
                ["", "v1", "conversations", _, "coding-history"] => key == "before",
                _ => false,
            }
        });
    }
    if method != "POST" || query.is_some() {
        return false;
    }
    match parts.as_slice() {
        ["", "v1", "projects", p, "model-bindings", "create"] => id(p),
        ["", "v1", "projects", p, "model-bindings", b, "disable"] => id(p) && id(b),
        ["", "v1", "model-providers", "create"] => true,
        ["", "v1", "model-providers", p, "update"] => id(p),
        ["", "v1", "coding-workspaces", "preview" | "register"] => true,
        ["", "v1", "projects", p, "coding-setup", "preview" | "confirm" | "request" | "withdraw"] => {
            id(p)
        }
        ["", "v1", "projects", p, "source-setup", "preview" | "prepare" | "request" | "withdraw"] => {
            id(p)
        }
        ["", "v1", "projects", p, "source-activation", "preview" | "confirm" | "request" | "withdraw"] => {
            id(p)
        }
        ["", "v1", "projects", p, "conversations" | "chat-catalog" | "message-search"] => id(p),
        ["", "v1", "conversations", s, "chat-metadata" | "model-turns" | "response-status"] => {
            id(s)
        }
        ["", "v1", "model-turns", t, "start" | "stop"] => id(t),
        ["", "v1", "conversations", s, "goals", g, "review" | "confirm" | "withdraw"] => {
            id(s) && id(g)
        }
        ["", "v1", "conversations", s, "goal-runs", r, "control"] => id(s) && id(r),
        ["", "v1", "conversations", s, "goal-runs", r, "failure-policy" | "verification-policy", "revoke"] => {
            id(s) && id(r)
        }
        ["", "v1", "conversations", s, "goal-runs", r, "followup" | "outcome" | "failure-policy" | "verification-policy", "confirm" | "withdraw"] => {
            id(s) && id(r)
        }
        ["", "v1", "conversations", s, "attachments"] => id(s),
        ["", "v1", "conversations", s, "attachments", "cleanup-preview" | "cleanup"] => id(s),
        ["", "v1", "conversations", s, "attachments", a, "chunks" | "remove"] => id(s) && id(a),
        ["", "v1", "conversations", s, "documents", j, "stop"] => id(s) && id(j),
        ["", "v1", "conversations", s, "changes", p, "confirm" | "withdraw" | "control" | "approve-step"] => {
            id(s) && id(p)
        }
        ["", "v1", "conversations", s, "changes", p, "delivery", "confirm" | "withdraw" | "cancel" | "approve"] => {
            id(s) && id(p)
        }
        ["", "v1", "conversations", s, "changes", p, "delivery", "recovery", "confirm" | "withdraw"] => {
            id(s) && id(p)
        }
        ["", "v1", "conversations", s, "coding-commands" | "coding-command-request" | "coding-command-withdraw"] => {
            id(s)
        }
        ["", "v1", "conversations", s, "coding-tasks", t, "observe" | "cancel"] => id(s) && id(t),
        ["", "v1", "coding-tasks", t, "source-delivery", "preview" | "confirm" | "request" | "withdraw"] => {
            id(t)
        }
        ["", "v1", "build-jobs", t, "accept-proposal"] => id(t),
        ["", "v1", "coding-tasks", t, "revision"] => id(t),
        ["", "v1", "approvals", t, "decision"] => id(t),
        _ => false,
    }
}

// HTTP verb and side-effect uncertainty are independent (catalogue POST is a read).
fn dispatch_policy(method: &str, path: &str) -> (Method, bool) {
    (
        if method == "POST" {
            Method::POST
        } else {
            Method::GET
        },
        method == "POST"
            && !path.ends_with("/chat-catalog")
            && !path.ends_with("/message-search")
            && !path.ends_with("/response-status")
            && !(path.starts_with("/v1/conversations/")
                && path.contains("/goals/")
                && path.ends_with("/review")),
    )
}

fn token_valid(value: &str) -> bool {
    (32..=256).contains(&value.len())
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
}

#[cfg(windows)]
fn decrypt(value: &str) -> Result<String, BridgeError> {
    #[repr(C)]
    struct Blob {
        len: u32,
        data: *mut u8,
    }
    #[link(name = "crypt32")]
    extern "system" {
        fn CryptUnprotectData(
            input: *const Blob,
            description: *mut *mut u16,
            entropy: *const Blob,
            reserved: *mut std::ffi::c_void,
            prompt: *const std::ffi::c_void,
            flags: u32,
            output: *mut Blob,
        ) -> i32;
    }
    #[link(name = "kernel32")]
    extern "system" {
        fn LocalFree(memory: *mut std::ffi::c_void) -> *mut std::ffi::c_void;
    }
    let mut bytes = base64::engine::general_purpose::STANDARD
        .decode(value)
        .map_err(|_| error("not_configured", false))?;
    if bytes.is_empty() || bytes.len() > 8192 {
        return Err(error("not_configured", false));
    }
    let input = Blob {
        len: bytes.len() as u32,
        data: bytes.as_mut_ptr(),
    };
    let mut output = Blob {
        len: 0,
        data: std::ptr::null_mut(),
    };
    if unsafe {
        CryptUnprotectData(
            &input,
            std::ptr::null_mut(),
            std::ptr::null(),
            std::ptr::null_mut(),
            std::ptr::null(),
            1,
            &mut output,
        )
    } == 0
    {
        return Err(error("not_configured", false));
    }
    let result = if output.data.is_null() || !(32..=256).contains(&output.len) {
        Err(error("not_configured", false))
    } else {
        // Copy exactly the validated allocation and free it once, including decode failures.
        String::from_utf8(
            unsafe { std::slice::from_raw_parts(output.data, output.len as usize) }.to_vec(),
        )
        .map_err(|_| error("not_configured", false))
    };
    if !output.data.is_null() {
        unsafe {
            LocalFree(output.data.cast());
        }
    }
    let token = result?;
    if !token_valid(&token) {
        return Err(error("not_configured", false));
    }
    Ok(token)
}
#[cfg(not(windows))]
fn decrypt(_: &str) -> Result<String, BridgeError> {
    Err(error("not_configured", false))
}

fn load_credentials() -> Result<Credentials, BridgeError> {
    let path = if let Some(path) = std::env::var_os("SKYRA_CODE_CONNECTION_FILE") {
        PathBuf::from(path)
    } else {
        PathBuf::from(
            std::env::var_os("LOCALAPPDATA").ok_or_else(|| error("not_configured", false))?,
        )
        .join("SkyraTech/CodingAgent/connection.json")
    };
    if !path.is_absolute() {
        return Err(error("not_configured", false));
    }
    let mut bytes = Vec::new();
    std::fs::File::open(path)
        .map_err(|_| error("not_configured", false))?
        .take(16385)
        .read_to_end(&mut bytes)
        .map_err(|_| error("not_configured", false))?;
    if bytes.len() > 16384 {
        return Err(error("not_configured", false));
    }
    let config: Config =
        serde_json::from_slice(&bytes).map_err(|_| error("not_configured", false))?;
    if config.port < 1024 {
        return Err(error("not_configured", false));
    }
    Ok(Credentials {
        port: config.port,
        token: decrypt(&config.controller_token_dpapi)?,
    })
}

impl Bridge {
    pub fn load() -> Self {
        Self {
            credentials: load_credentials().ok(),
            client: Client::builder()
                .no_proxy()
                .redirect(reqwest::redirect::Policy::none())
                .retry(reqwest::retry::never())
                .connect_timeout(Duration::from_secs(3))
                .timeout(Duration::from_secs(30))
                .build()
                .ok(),
        }
    }
    pub fn status(&self) -> Value {
        json!({"configured": self.credentials.is_some() && self.client.is_some()})
    }
    pub async fn dispatch(&self, request: ServiceRequest) -> Result<Value, BridgeError> {
        if !allowed(&request.method, &request.path)
            || (request.method == "GET" && request.body.is_some())
        {
            return Err(error("invalid_input", false));
        }
        let credentials = self
            .credentials
            .as_ref()
            .ok_or_else(|| error("not_configured", false))?;
        let client = self
            .client
            .as_ref()
            .ok_or_else(|| error("disconnected", false))?;
        let (method, mutation) = dispatch_policy(&request.method, &request.path);
        let data = request
            .body
            .as_ref()
            .map(serde_json::to_vec)
            .transpose()
            .map_err(|_| error("invalid_input", false))?;
        if data.as_ref().is_some_and(|b| b.len() > 65536) {
            return Err(error("invalid_input", false));
        }
        let mut call = client
            .request(
                method,
                format!("http://127.0.0.1:{}{}", credentials.port, request.path),
            )
            .bearer_auth(&credentials.token);
        if let Some(data) = data {
            call = call.header("Content-Type", "application/json").body(data);
        }
        let mut response = call
            .send()
            .await
            .map_err(|_| error("connection_failed", mutation))?;
        let status = response.status();
        if !status.is_success() {
            let code = match status.as_u16() {
                401 => "unauthenticated",
                403 => "forbidden",
                404 => "not_found",
                409 => "conflict",
                422 => "invalid_input",
                429 => "capacity_reached",
                503 => "service_unavailable",
                _ => "service_error",
            };
            return Err(error(
                code,
                mutation && (status.is_server_error() || status.is_redirection()),
            ));
        }
        let mut bytes = Vec::new();
        while let Some(chunk) = response
            .chunk()
            .await
            .map_err(|_| error("connection_failed", mutation))?
        {
            if bytes.len() + chunk.len() > 1048576 {
                return Err(error("response_too_large", mutation));
            }
            bytes.extend_from_slice(&chunk);
        }
        let value: Value =
            serde_json::from_slice(&bytes).map_err(|_| error("invalid_response", mutation))?;
        if !value.is_object() {
            return Err(error("invalid_response", mutation));
        }
        Ok(value)
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn goal_routes_are_narrow_and_only_review_is_read_only_post() {
        let checks = "/v1/conversations/chat/goal-runs/run/verification-policy";
        assert!(super::allowed("GET", &format!("{checks}/review")));
        assert!(super::allowed("GET", &format!("{checks}/requests/intent")));
        for action in ["confirm", "withdraw", "revoke"] {
            let path = format!("{checks}/{action}");
            assert!(super::allowed("POST", &path));
            assert!(super::dispatch_policy("POST", &path).1);
        }
        assert!(!super::allowed("POST", &format!("{checks}/execute")));
        assert!(!super::allowed("POST", &format!("{checks}/review")));
        let policy = "/v1/conversations/chat/goal-runs/run/failure-policy";
        assert!(super::allowed("GET", &format!("{policy}/review")));
        assert!(super::allowed("GET", &format!("{policy}/requests/intent")));
        for action in ["confirm", "withdraw", "revoke"] {
            let path = format!("{policy}/{action}");
            assert!(super::allowed("POST", &path));
            assert!(super::dispatch_policy("POST", &path).1);
        }
        assert!(!super::allowed("POST", &format!("{policy}/review")));
        assert!(!super::allowed("POST", &format!("{policy}/execute")));
        let outcome = "/v1/conversations/chat/goal-runs/run/outcome";
        assert!(super::allowed("GET", outcome));
        assert!(super::allowed("GET", &format!("{outcome}/requests/intent")));
        for action in ["confirm", "withdraw"] {
            let path = format!("{outcome}/{action}");
            assert!(super::allowed("POST", &path));
            assert!(super::dispatch_policy("POST", &path).1);
        }
        assert!(!super::allowed("POST", outcome));
        assert!(!super::allowed("POST", &format!("{outcome}/force")));
        let followup = "/v1/conversations/chat/goal-runs/run/followup";
        assert!(super::allowed("GET", followup));
        assert!(super::allowed(
            "GET",
            &format!("{followup}/requests/intent")
        ));
        for action in ["confirm", "withdraw"] {
            let path = format!("{followup}/{action}");
            assert!(super::allowed("POST", &path));
            assert!(super::dispatch_policy("POST", &path).1);
        }
        assert!(!super::allowed("POST", &format!("{followup}/force")));
        let base = "/v1/conversations/chat/goals/goal";
        assert!(super::allowed("GET", "/v1/conversations/chat/goals"));
        assert!(super::allowed("GET", &format!("{base}/requests/intent")));
        for action in ["review", "confirm", "withdraw"] {
            let path = format!("{base}/{action}");
            assert!(super::allowed("POST", &path));
            assert_eq!(super::dispatch_policy("POST", &path).1, action != "review");
        }
        assert!(super::allowed(
            "GET",
            "/v1/conversations/chat/goal-runs/run"
        ));
        assert!(super::allowed(
            "POST",
            "/v1/conversations/chat/goal-runs/run/control"
        ));
        for path in [
            "/v1/conversations/chat/goal-runs/run/execute",
            "/v1/conversations/chat/goals/goal/force",
            "/v1/conversations/chat/goals?force=1",
        ] {
            assert!(!super::allowed("POST", path));
        }
    }
    #[test]
    fn proposal_verification_routes_are_narrow_and_mutations_uncertain() {
        let base = "/v1/conversations/chat/changes/proposal";
        assert!(allowed("GET", &format!("{base}/delivery")));
        assert!(allowed("GET", &format!("{base}/delivery/requests/request")));
        for action in ["confirm", "withdraw", "cancel", "approve"] {
            let path = format!("{base}/delivery/{action}");
            assert!(allowed("POST", &path));
            assert!(dispatch_policy("POST", &path).1);
        }
        assert!(!allowed("POST", &format!("{base}/delivery/execute")));
        assert!(allowed("GET", &format!("{base}/delivery/recovery")));
        assert!(allowed(
            "GET",
            &format!("{base}/delivery/recovery/requests/request")
        ));
        for action in ["confirm", "withdraw"] {
            let path = format!("{base}/delivery/recovery/{action}");
            assert!(allowed("POST", &path));
            assert!(dispatch_policy("POST", &path).1);
        }
        assert!(!allowed(
            "POST",
            &format!("{base}/delivery/recovery/replay")
        ));
        assert!(allowed("GET", base));
        assert!(allowed("GET", &format!("{base}/requests/request")));
        for action in ["confirm", "withdraw", "control", "approve-step"] {
            let path = format!("{base}/{action}");
            assert!(allowed("POST", &path));
            assert!(dispatch_policy("POST", &path).1);
            assert!(!allowed("GET", &path));
        }
        for suffix in [
            "/apply",
            "/execute",
            "/source",
            "/confirm/extra",
            "/requests/../other",
        ] {
            assert!(!allowed("POST", &format!("{base}{suffix}")));
            assert!(!allowed("GET", &format!("{base}{suffix}")));
        }
        assert!(!allowed("DELETE", base));
    }
    use super::*;
    #[test]
    fn fixed_service_routes_only() {
        for (method, path) in [
            ("GET", "/v1/coding-tasks/task/source-delivery"),
            ("POST", "/v1/coding-tasks/task/source-delivery/preview"),
            ("POST", "/v1/coding-tasks/task/source-delivery/confirm"),
            ("POST", "/v1/coding-tasks/task/source-delivery/request"),
            ("GET", "/v1/projects"),
            ("GET", "/v1/projects/project/dashboard"),
            ("POST", "/v1/conversations/session/coding-commands"),
            ("POST", "/v1/conversations/session/coding-tasks/task/cancel"),
            ("POST", "/v1/build-jobs/task/accept-proposal"),
            ("GET", "/v1/coding-tasks/task/revision"),
            ("POST", "/v1/coding-tasks/task/revision"),
            ("POST", "/v1/approvals/approval/decision"),
            ("POST", "/v1/conversations/s/model-turns"),
            ("GET", "/v1/conversations/s/model-turns"),
            ("GET", "/v1/model-turns/t"),
            ("GET", "/v1/model-turns/t/dispatch"),
            ("POST", "/v1/model-turns/t/start"),
            ("POST", "/v1/model-turns/t/stop"),
            ("POST", "/v1/coding-workspaces/preview"),
            ("POST", "/v1/coding-workspaces/register"),
            ("GET", "/v1/projects/project/coding-workspace"),
        ] {
            assert!(allowed(method, path), "{path}");
        }
    }
    #[test]
    fn renderer_cannot_bypass_the_chat_dispatcher() {
        assert!(!allowed("POST", "/v1/model-turns/t/generate"));
        assert!(!allowed("POST", "/v1/model-turns/t/interrupt"));
        assert!(allowed("POST", "/v1/model-turns/t/start"));
        assert!(allowed("POST", "/v1/model-turns/t/stop"));
    }

    #[test]
    fn attachment_catalogue_and_download_are_bounded_read_only_routes() {
        assert!(allowed(
            "GET",
            "/v1/conversations/chat/attachments?before=0&limit=20"
        ));
        assert!(allowed(
            "GET",
            "/v1/conversations/chat/attachments/file/content?offset=0&limit=32768"
        ));
        for path in [
            "/v1/conversations/chat/attachments?limit=51",
            "/v1/conversations/chat/attachments?name=secret",
            "/v1/conversations/chat/attachments/file/content?offset=1048577",
            "/v1/conversations/chat/attachments/file/content?limit=32769",
            "/v1/conversations/chat/attachments/file/content?offset=0&offset=1",
        ] {
            assert!(!allowed("GET", path));
        }
        assert!(!allowed(
            "POST",
            "/v1/conversations/chat/attachments/file/content"
        ));
        assert!(!allowed(
            "GET",
            "/v1/conversations/chat/attachments/%2e%2e/content"
        ));
    }

    #[test]
    fn document_routes_allow_only_bounded_owned_outputs_and_stop() {
        let base = "/v1/conversations/chat/documents/job";
        assert!(allowed("GET", base));
        assert!(allowed("GET", &format!("{base}/artifacts")));
        assert!(allowed("POST", &format!("{base}/stop")));
        assert!(allowed(
            "GET",
            &format!("{base}/content?name=output.docx&offset=0&limit=32768")
        ));
        for suffix in [
            "/content",
            "/content?name=../outside",
            "/content?name=output.exe",
            "/content?name=output.docx&offset=24000001",
            "/content?name=output.docx&limit=32769",
            "/content?name=output.docx&name=original.docx",
            "/content?name=preview-011.png",
        ] {
            assert!(!allowed("GET", &format!("{base}{suffix}")));
        }
        assert!(!allowed("POST", base));
        assert!(!allowed("POST", &format!("{base}/stop?force=1")));
    }

    #[test]
    fn attachments_have_only_scoped_supported_routes() {
        assert!(allowed(
            "POST",
            "/v1/conversations/chat/attachments/cleanup-preview"
        ));
        assert!(allowed(
            "POST",
            "/v1/conversations/chat/attachments/cleanup"
        ));
        assert!(!allowed(
            "POST",
            "/v1/conversations/chat/attachments/cleanup?path=C:/"
        ));
        assert!(allowed("POST", "/v1/conversations/chat/attachments"));
        assert!(allowed("GET", "/v1/conversations/chat/attachments/file"));
        assert!(allowed(
            "POST",
            "/v1/conversations/chat/attachments/file/chunks"
        ));
        assert!(allowed(
            "POST",
            "/v1/conversations/chat/attachments/file/remove"
        ));
        assert!(allowed("GET", "/v1/conversations/chat/attachments"));
        assert!(!allowed("POST", "/v1/conversations/chat/attachments/file"));
        assert!(!allowed(
            "DELETE",
            "/v1/conversations/chat/attachments/file"
        ));
        assert!(!allowed(
            "POST",
            "/v1/conversations/chat/attachments/%2e%2e/chunks"
        ));
    }
    #[test]
    fn paths_cannot_broaden_authority() {
        for path in [
            "http://evil/v1/projects",
            "//evil/v1/projects",
            "/v1/projects/../dashboard",
            "/v1/projects/%2e%2e/dashboard",
            "/v1/projects/p/policy",
            "/v1/tasks",
            "/v1/deliveries/task/advance",
            "/v1/coding-tasks/task/source-delivery/execute",
            "/v1/projects/p/coding-connections",
            "/v1/worker/tick",
            "/v1/coding-workspaces/register?force=1",
            "/v1/coding-workspaces/execute",
        ] {
            assert!(!allowed("POST", path), "{path}");
        }
        assert!(!allowed("DELETE", "/v1/projects"));
    }
    #[test]
    fn read_post_preserves_http_verb_without_mutation_uncertainty() {
        let (method, mutation) = dispatch_policy("POST", "/v1/projects/p/chat-catalog");
        assert_eq!(method, Method::POST);
        assert!(!mutation);
        let (method, mutation) = dispatch_policy("POST", "/v1/conversations/s/chat-metadata");
        assert_eq!(method, Method::POST);
        assert!(mutation);
        let (method, mutation) = dispatch_policy("GET", "/v1/conversations/s/message-page");
        assert_eq!(method, Method::GET);
        assert!(!mutation);
    }
    #[test]
    fn message_search_and_context_routes_keep_read_semantics() {
        assert!(allowed("POST", "/v1/conversations/s/response-status"));
        assert!(!dispatch_policy("POST", "/v1/conversations/s/response-status").1);
        assert!(!allowed(
            "POST",
            "/v1/conversations/s/response-status?force=1"
        ));
        assert!(allowed("POST", "/v1/projects/p/message-search"));
        let (method, mutation) = dispatch_policy("POST", "/v1/projects/p/message-search");
        assert_eq!(method, Method::POST);
        assert!(!mutation);
        assert!(allowed("GET", "/v1/projects/p/chats/s"));
        assert!(allowed(
            "GET",
            "/v1/conversations/s/message-window?message=7&limit=20"
        ));
        for path in [
            "/v1/conversations/s/message-window?message=0",
            "/v1/conversations/s/message-window?message=1&limit=51",
            "/v1/conversations/s/message-window?message=1&message=2",
            "/v1/conversations/s/message-window?message=%31",
            "/v1/projects/p/chats/s?force=1",
        ] {
            assert!(!allowed("GET", path), "{path}");
        }
        assert!(!allowed("POST", "/v1/conversations/s/message-window"));
        assert!(!allowed("POST", "/v1/projects/p/message-search?force=1"));
    }
    #[test]
    fn bounded_history_queries_only() {
        assert!(allowed("POST", "/v1/projects/p/chat-catalog"));
        assert!(allowed("POST", "/v1/conversations/s/chat-metadata"));
        assert!(!allowed("GET", "/v1/projects/p/chat-catalog"));
        assert!(!allowed(
            "POST",
            "/v1/conversations/s/chat-metadata?force=1"
        ));

        assert!(allowed(
            "GET",
            "/v1/conversations/s/message-page?before=42&limit=20"
        ));
        for path in [
            "/v1/conversations/s/message-page?after=2",
            "/v1/conversations/s/message-page?limit=51",
            "/v1/conversations/s/message-page?before=1&before=2",
            "/v1/conversations/s/message-page?before=-1",
        ] {
            assert!(!allowed("GET", path), "{path}");
        }
        assert!(!allowed("POST", "/v1/conversations/s/message-page"));

        assert!(allowed(
            "GET",
            "/v1/conversations/s/messages?after=200&limit=100"
        ));
        assert!(allowed(
            "GET",
            "/v1/conversations/s/coding-history?before=2"
        ));
        for path in [
            "/v1/projects?token=secret",
            "/v1/conversations/s/messages?limit=201",
            "/v1/conversations/s/messages?after=-1",
            "/v1/conversations/s/messages?after=1&after=2",
            "/v1/conversations/s/messages?after=9223372036854775808",
            "/v1/conversations/s/messages?after=%31",
        ] {
            assert!(!allowed("GET", path), "{path}");
        }
    }
    #[test]
    fn strict_config_and_credential_shape() {
        assert!(serde_json::from_str::<Config>(
            r#"{"port":15000,"controller_token_dpapi":"wrapped","token":"raw"}"#
        )
        .is_err());
        assert!(token_valid(&"a".repeat(40)));
        assert!(!token_valid("short"));
        assert!(!token_valid(&" ".repeat(40)));
        assert!(serde_json::from_str::<ServiceRequest>(
            r#"{"method":"GET","path":"/v1/projects","token":"raw"}"#
        )
        .is_err());
    }
    #[test]
    fn historical_run_reads_do_not_grant_workflow_control() {
        assert!(allowed("GET", "/v1/coding-runs/run_1"));
        for path in [
            "/v1/coding-runs/run_1",
            "/v1/coding-runs/run_1/advance",
            "/v1/coding-runs/run_1/cancel",
        ] {
            assert!(!allowed("POST", path));
        }
        assert!(!allowed("GET", "/v1/coding-runs/run_1?project=1"));
        assert!(!allowed("GET", "/v1/coding-runs/%72un_1"));
    }
    #[test]
    fn provider_catalogue_exposes_metadata_routes_only() {
        assert!(allowed("GET", "/v1/model-providers"));
        assert!(allowed("GET", "/v1/provider-credentials"));
        assert!(allowed("GET", "/v1/provider-models"));
        assert!(!allowed("POST", "/v1/provider-credentials"));
        assert!(!allowed("POST", "/v1/provider-models"));
        assert!(!allowed("GET", "/v1/provider-credentials/key_1/plaintext"));
        assert!(allowed("POST", "/v1/model-providers/create"));
        assert!(allowed("POST", "/v1/model-providers/provider_1/update"));
        assert!(dispatch_policy("POST", "/v1/model-providers/create").1);
        for path in [
            "/v1/model-providers?token=x",
            "/v1/model-providers/provider_1/keys",
            "/v1/model-providers/provider_1/execute",
        ] {
            assert!(!allowed("GET", path));
            assert!(!allowed("POST", path));
        }
        assert!(!allowed("DELETE", "/v1/model-providers/provider_1"));
        assert!(allowed("GET", "/v1/projects/p/model-bindings"));
        assert!(allowed("POST", "/v1/projects/p/model-bindings/create"));
        assert!(allowed("POST", "/v1/projects/p/model-bindings/b/disable"));
        assert!(allowed("GET", "/v1/projects/p/model-binding-requests/r"));
        assert!(!allowed("POST", "/v1/projects/p/model-bindings/b/execute"));
    }
}
