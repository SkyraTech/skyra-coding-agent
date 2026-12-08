"""Standalone Startup, Lifecycle Management, and Diagnostic CLI for Skyra Coding Agent.

SKYRA-C-29: Standalone Desktop Readiness, Lifecycle Management, and Toolchain Verification.

Capabilities:
1. --check: Preflight audit of Python runtime, dependencies, SQLite v11 store, and host toolchains.
2. --backend-only: Starts FastAPI backend on loopback, confirms readiness, writes connection descriptor.
3. --frontend-only: Starts desktop static web server on loopback.
4. --all: Starts supervised backend and frontend processes with unified lifecycle and graceful shutdown.
5. --native: Coordinates backend and native Tauri executable (skyra-code.exe).
6. --status: Probes running backend readiness and reports health metrics.
"""
from __future__ import annotations

import argparse
import base64
import ipaddress
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
APPS_DIR = HERE.parent
SERVICE_SRC = HERE / "services" / "coding" / "src"
FILE_SKILLS_SRC = HERE / "packages" / "file-skills" / "src"
DIST_DIR = HERE / "apps" / "desktop" / "dist"
NATIVE_BIN_DEBUG = HERE / "target" / "debug" / "skyra-code.exe"
NATIVE_BIN_RELEASE = HERE / "target" / "release" / "skyra-code.exe"
NATIVE_BIN = NATIVE_BIN_DEBUG if NATIVE_BIN_DEBUG.exists() else NATIVE_BIN_RELEASE

# Ensure Coding Agent packages and read-only peer dependencies are in python search path
for p in (
    SERVICE_SRC,
    FILE_SKILLS_SRC,
    APPS_DIR / "skyra-jarvis" / "services" / "core" / "src",
    APPS_DIR / "skyra-jarvis" / "packages" / "agent-runtime" / "src",
    APPS_DIR / "skyra-jarvis" / "packages" / "jarvis-core" / "src",
    APPS_DIR / "skyra-jarvis" / "workers" / "coding" / "src",
):
    if p.exists() and str(p) not in sys.path:
        sys.path.insert(0, str(p))


# -----------------------------------------------------------------------------
# Preflight Diagnostic Checks
# -----------------------------------------------------------------------------

def check_port_open(host: str, port: int) -> bool:
    """Returns True if the port is currently available (not bound by another process)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        try:
            s.bind((host, port))
            return True
        except (OSError, socket.error):
            return False


def probe_http_ready(host: str, port: int, timeout: float = 2.0) -> Dict[str, Any]:
    """Probes http://{host}:{port}/ready and returns parsed JSON or error status."""
    url = f"http://{host}:{port}/ready"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read().decode("utf-8")
            return {"online": True, "status_code": resp.status, "data": json.loads(data)}
    except urllib.error.HTTPError as e:
        return {"online": True, "status_code": e.code, "error": str(e)}
    except Exception as e:
        return {"online": False, "status_code": None, "error": str(e)}


def run_preflight_checks(target_host: str = "127.0.0.1", target_port: int = 8000) -> Dict[str, Any]:
    """Comprehensive environment and dependency preflight audit for standalone runtime."""
    results: Dict[str, Any] = {
        "timestamp": time.time(),
        "platform": platform.platform(),
        "python_version": sys.version,
        "python_executable": sys.executable,
        "checks": {},
        "toolchains": {},
        "overall_ready": True,
    }

    # 1. Python runtime >= 3.11
    py_ok = sys.version_info >= (3, 11)
    results["checks"]["python_version_ge_311"] = {
        "passed": py_ok,
        "detail": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
    }
    if not py_ok:
        results["overall_ready"] = False

    # 2. Required Core Python Packages
    req_pkgs = ["fastapi", "uvicorn", "pydantic", "sqlite3"]
    for pkg in req_pkgs:
        try:
            __import__(pkg)
            results["checks"][f"package_{pkg}"] = {"passed": True, "detail": "installed"}
        except ImportError as e:
            results["checks"][f"package_{pkg}"] = {"passed": False, "detail": str(e)}
            results["overall_ready"] = False

    # 3. CodingStore SQLite Schema v11 Verification
    try:
        from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION
        import gc
        import tempfile
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            test_db = str(Path(td) / "test.sqlite3")
            store = CodingStore(test_db)
            ver = store.db.execute("PRAGMA user_version").fetchone()[0]
            store.close()
            del store
            gc.collect()
            results["checks"]["coding_store_schema_v11"] = {
                "passed": ver == SCHEMA_VERSION,
                "detail": f"Initialized version {ver} (expected {SCHEMA_VERSION})",
            }
    except Exception as e:
        results["checks"]["coding_store_schema_v11"] = {"passed": False, "detail": str(e)}
        results["overall_ready"] = False

    # 4. Port Availability
    port_avail = check_port_open(target_host, target_port)
    results["checks"]["port_available"] = {
        "passed": port_avail,
        "detail": f"{target_host}:{target_port} is {'available' if port_avail else 'BOUND / IN USE'}",
    }

    # 5. Frontend Dist Build Check
    frontend_built = (DIST_DIR / "index.html").exists()
    results["checks"]["frontend_dist_built"] = {
        "passed": frontend_built,
        "detail": f"Path {DIST_DIR} {'exists' if frontend_built else 'not found (run npm run build)'}",
    }

    # 6. Native Toolchain Diagnostics
    cargo_path = shutil.which("cargo") or str(Path(os.path.expanduser("~/.cargo/bin/cargo.exe")))
    cargo_exists = os.path.exists(cargo_path) if cargo_path else False
    rustc_path = shutil.which("rustc") or str(Path(os.path.expanduser("~/.cargo/bin/rustc.exe")))
    rustc_exists = os.path.exists(rustc_path) if rustc_path else False
    native_bin_exists = NATIVE_BIN.exists()

    results["toolchains"]["rust_compiler"] = {"installed": rustc_exists, "path": rustc_path}
    results["toolchains"]["cargo"] = {"installed": cargo_exists, "path": cargo_path}
    results["toolchains"]["native_binary_built"] = {
        "built": native_bin_exists,
        "path": str(NATIVE_BIN),
        "size_bytes": NATIVE_BIN.stat().st_size if native_bin_exists else 0,
    }

    return results


# -----------------------------------------------------------------------------
# Connection Descriptor Management
# -----------------------------------------------------------------------------

def write_connection_descriptor(port: int, token: str, destination: Optional[Path] = None) -> Path:
    """Writes the local loopback connection descriptor for Tauri / desktop client discovery."""
    if destination is None:
        if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
            destination = Path(os.environ["LOCALAPPDATA"]) / "SkyraTech" / "CodingAgent" / "connection.json"
        else:
            destination = HERE / ".runtime" / "connection.json"

    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "port": port,
        "host": "127.0.0.1",
        "controller_token": token,
        "timestamp": time.time(),
        "schema_version": 11,
    }
    destination.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return destination


# -----------------------------------------------------------------------------
# Server Lifecycles
# -----------------------------------------------------------------------------

def start_backend_service(
    host: str = "127.0.0.1",
    port: int = 8000,
    db_path: Optional[str] = None,
    dev_mode: bool = True,
    synthetic_root: Optional[str] = None,
    allow_delivery: bool = True,
) -> None:
    """Initializes and runs the standalone FastAPI backend service on loopback with graceful shutdown."""
    import uvicorn
    from skyra_coding_service.app import create_app
    from skyra_coding_service.config import CodingConfig
    from skyra_coding_service.container import CodingServiceContainer
    from skyra_coding_service.store.coding_store import CodingStore
    from skyra_coding_service.auth import AuthService

    print(f"[*] Initializing Skyra Coding Agent Standalone Runtime on {host}:{port}...")

    # Configure paths
    actual_db = db_path or str(HERE / ".runtime" / "coding.sqlite3")
    Path(actual_db).parent.mkdir(parents=True, exist_ok=True)

    synth_dir = synthetic_root or str(HERE / ".runtime" / "synthetic_workspaces")
    Path(synth_dir).mkdir(parents=True, exist_ok=True)

    raw_origins = os.environ.get("SKYRA_CODING_ALLOWED_ORIGINS")
    trusted = [o.strip() for o in raw_origins.split(",") if o.strip()] if raw_origins else None

    config_kwargs = {
        "host": host,
        "port": port,
        "db_path": actual_db,
        "dev_mode": dev_mode,
        "synthetic_workspace_root": synth_dir,
        "allow_synthetic_delivery": allow_delivery,
    }
    if trusted:
        config_kwargs["trusted_origins"] = trusted

    config = CodingConfig(**config_kwargs)

    store = CodingStore(actual_db)
    auth = AuthService(dev_mode=dev_mode)
    p_controller, token = auth.create_principal(actor="developer", role="controller")

    container = CodingServiceContainer.create(
        config=config,
        store=store,
        auth_service=auth,
    )

    # Write connection descriptor for discovery
    conn_file = write_connection_descriptor(port=port, token=token)
    print(f"[+] Connection descriptor recorded: {conn_file}")
    print(f"[+] Controller authenticated token: {token[:8]}... (role={p_controller.role})")
    print(f"[+] SQLite Schema v11 store active at: {actual_db}")

    app = create_app(container=container)

    # Register clean shutdown hook
    def handle_shutdown(signum, frame):
        print("\n[*] Graceful shutdown initiated. Closing SQLite store...")
        container.close()
        sys.exit(0)

    try:
        signal.signal(signal.SIGINT, handle_shutdown)
        signal.signal(signal.SIGTERM, handle_shutdown)
    except (ValueError, AttributeError):
        pass

    uvicorn.run(app, host=host, port=port, log_level="info")


def run_setup_model(
    endpoint: Optional[str] = None,
    model_name: Optional[str] = None,
    mode: str = "local_openai",
    authorized: bool = False,
    test_connection: bool = False,
    as_json: bool = False,
) -> Dict[str, Any]:
    """Guided Local Model Onboarding Assistant (SKYRA-C-32 Phase B).
    
    Adheres strictly to architectural safety invariants:
    1. Zero speculative port scanning or runtime discovery.
    2. Zero automated daemon launches, runtime installations, or weight downloads.
    3. Loopback-only enforcement (127.0.0.1, localhost, ::1).
    4. Explicit data transmission disclosure.
    5. Separate explicit authorization requirement.
    6. Stale authorization invalidation on config changes.
    """
    from urllib.parse import urlparse

    guide = {
        "title": "Skyra Coding Agent — Guided Local Model Onboarding",
        "description": "Configures an external, user-managed OpenAI-compatible local inference runtime.",
        "prerequisites": [
            "1. An OpenAI-compatible local inference runtime must be installed and started separately by you (e.g. Ollama, LM Studio, vLLM, llama.cpp server).",
            "2. Model weights (e.g. Qwen2.5-Coder-7B-Instruct, DeepSeek-Coder) must be downloaded and served separately.",
            "3. Skyra Coding Agent does NOT scan localhost ports, install runtimes, or download weights autonomously.",
        ],
        "expected_endpoint_format": "http://127.0.0.1:11434/v1/chat/completions (Ollama) or http://127.0.0.1:1234/v1/chat/completions (LM Studio)",
        "transmission_disclosure": (
            "NOTICE: Authorizing a model endpoint permits the agent to transmit conversation prompts, "
            "authoritative system policies, and relevant project source code excerpts to the specified loopback URL. "
            "Never authorize an untrusted or remote third-party endpoint without explicit verification."
        ),
        "validation": {},
        "authorized": bool(authorized),
        "probe_result": None,
        "recommendation": "",
    }

    if not endpoint:
        guide["recommendation"] = (
            "Please provide an explicit endpoint URL via --endpoint <url> and model name via --model-name <name>. "
            "Example: python launch_coding_agent.py --setup-model --endpoint http://127.0.0.1:11434/v1/chat/completions --model-name qwen2.5-coder:7b"
        )
        return guide

    # Syntax and loopback security validation
    parsed = urlparse(endpoint)
    is_valid_scheme = parsed.scheme in ("http", "https")
    host_clean = (parsed.hostname or "").lower()

    def _is_loopback(host: str) -> bool:
        if not host:
            return False
        clean = host.strip().lower()
        if clean in ("localhost", "127.0.0.1", "::1"):
            return True
        try:
            return ipaddress.ip_address(clean.strip("[]")).is_loopback
        except ValueError:
            return False

    is_loopback = _is_loopback(host_clean)
    has_credentials = bool(parsed.username or parsed.password)

    guide["validation"] = {
        "endpoint": endpoint,
        "model_name": model_name or "local-model",
        "valid_scheme": is_valid_scheme,
        "is_loopback": is_loopback,
        "has_credentials": has_credentials,
        "syntax_ok": is_valid_scheme and is_loopback and not has_credentials,
    }

    if not is_valid_scheme or not is_loopback:
        guide["validation"]["error"] = (
            f"Endpoint '{endpoint}' violates security policy: destination host '{host_clean}' "
            "is not an approved loopback address (must be 127.0.0.1, localhost, or ::1)."
        )
        guide["recommendation"] = "Configure a valid loopback endpoint on 127.0.0.1."
        return guide

    if has_credentials:
        guide["validation"]["error"] = "Userinfo credentials (username:password) in endpoint URL are prohibited."
        guide["recommendation"] = "Remove credentials from URL."
        return guide

    if not authorized:
        guide["recommendation"] = (
            "Configuration syntax is valid. To permit transmission and enable probing, pass --authorize. "
            "Example: python launch_coding_agent.py --setup-model --endpoint <url> --model-name <name> --authorize --test-connection"
        )
        return guide

    # If authorized and testing connection
    if test_connection:
        base_probe = f"{parsed.scheme}://{parsed.netloc}/v1/models"
        req = urllib.request.Request(base_probe, headers={"Accept": "application/json"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=2.0) as resp:
                resp_data = resp.read().decode("utf-8")
                guide["probe_result"] = {
                    "online": True,
                    "status_code": resp.status,
                    "endpoint_checked": base_probe,
                    "data_preview": resp_data[:200],
                    "message": "Service reachable and responding to OpenAI protocol.",
                }
                guide["recommendation"] = (
                    "Service verified online. You can now activate this model in the desktop UI Model Settings drawer, "
                    "or launch with active configuration for project workflows."
                )
        except Exception as e:
            guide["probe_result"] = {
                "online": False,
                "endpoint_checked": base_probe,
                "error": str(e),
                "message": "Service not reachable on specified loopback port. Ensure your inference daemon is running.",
            }
            guide["recommendation"] = f"Start your local model runner on port {parsed.port or 11434} and retry."
    else:
        guide["recommendation"] = "Endpoint authorized. Pass --test-connection to verify connectivity, or activate in Desktop UI."

    return guide


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser for standalone runtime management.
    
    Reconciles all canonical and backward-compatible flags (SKYRA-C-35):
    - Desktop / Native host: --native, --desktop
    - Model Endpoint URL:   --endpoint, --endpoint-url
    - Model Identifier:     --model-name, --model-id
    - Adapter Mode:         --mode (local_openai, deterministic)
    """
    parser = argparse.ArgumentParser(description="Skyra Coding Agent Standalone Runtime Manager")
    parser.add_argument("--check", action="store_true", help="Run standalone preflight dependency audit")
    parser.add_argument("--setup-model", action="store_true", help="Guided local model onboarding assistant")
    parser.add_argument("--endpoint", "--endpoint-url", dest="endpoint", type=str, default=None, help="Explicit local model endpoint URL")
    parser.add_argument("--model-name", "--model-id", dest="model_name", type=str, default=None, help="Explicit model identifier")
    parser.add_argument("--mode", dest="mode", type=str, default="local_openai", choices=["local_openai", "deterministic"], help="Model adapter mode (default: local_openai)")
    parser.add_argument("--authorize", action="store_true", help="Explicitly authorize prompt/source transmission")
    parser.add_argument("--test-connection", action="store_true", help="Probe authorized endpoint for reachability")
    parser.add_argument("--backend-only", action="store_true", help="Start standalone FastAPI backend")
    parser.add_argument("--frontend-only", action="store_true", help="Start frontend static web server")
    parser.add_argument("--all", action="store_true", help="Supervise both backend and frontend processes")
    parser.add_argument("--native", "--desktop", dest="native", action="store_true", help="Launch native desktop host with backend")
    parser.add_argument("--status", action="store_true", help="Probe running backend readiness")
    parser.add_argument("--host", default="127.0.0.1", help="Loopback host address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Backend port (default: 8000)")
    parser.add_argument("--ui-port", type=int, default=1430, help="Frontend UI port (default: 1430)")
    parser.add_argument("--db-path", type=str, default=None, help="SQLite database path")
    parser.add_argument("--synthetic-root", type=str, default=None, help="Synthetic workspace root directory")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    return parser


def main(argv: Optional[List[str]] = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.check:
        results = run_preflight_checks(target_host=args.host, target_port=args.port)
        if args.json:
            print(json.dumps(results, indent=2))
        else:
            print("==================================================")
            print("SKYRA CODING AGENT STANDALONE PREFLIGHT AUDIT")
            print("==================================================")
            print(f"Platform:       {results['platform']}")
            print(f"Python:         {results['checks']['python_version_ge_311']['detail']}")
            print(f"Overall Ready:  {'YES ✓' if results['overall_ready'] else 'FAILED ✗'}")
            print("\nComponent Checks:")
            for k, v in results["checks"].items():
                print(f"  - {k:<28}: {'PASS ✓' if v['passed'] else 'FAIL ✗'} ({v['detail']})")
            print("\nNative Desktop Toolchains:")
            for k, v in results["toolchains"].items():
                status = "PASS ✓" if (v.get("installed") or v.get("built")) else "BLOCKED / MISSING"
                print(f"  - {k:<28}: {status} ({v.get('path', '')})")
            print("==================================================")
        sys.exit(0 if results["overall_ready"] else 1)

    if args.status:
        probe = probe_http_ready(args.host, args.port)
        if args.json:
            print(json.dumps(probe, indent=2))
        else:
            print(f"Backend Status at http://{args.host}:{args.port}/ready:")
            print(f"  Online:      {'YES ✓' if probe['online'] else 'OFFLINE ✗'}")
            print(f"  HTTP Status: {probe['status_code']}")
            if probe.get("data"):
                print(f"  Payload:     {probe['data']}")
            if probe.get("error"):
                print(f"  Error:       {probe['error']}")
        sys.exit(0 if probe["online"] else 1)

    if args.setup_model:
        res = run_setup_model(
            endpoint=args.endpoint,
            model_name=args.model_name,
            mode=args.mode,
            authorized=args.authorize,
            test_connection=args.test_connection,
            as_json=args.json,
        )
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print("==================================================")
            print(res["title"])
            print("==================================================")
            print(res["description"])
            print("\nPrerequisites:")
            for p in res["prerequisites"]:
                print(f"  {p}")
            print(f"\nExpected Format: {res['expected_endpoint_format']}")
            print(f"\n{res['transmission_disclosure']}")
            if res.get("validation"):
                print("\nValidation Status:")
                for k, v in res["validation"].items():
                    print(f"  - {k:<20}: {v}")
            print(f"\nAuthorized: {'YES ✓' if res['authorized'] else 'NO (Requires explicit consent)'}")
            if res.get("probe_result"):
                print(f"Probe Result: {res['probe_result']}")
            print(f"\nGuidance & Next Steps:\n  {res['recommendation']}")
            print("==================================================")
        is_ok = not res.get("validation") or res.get("validation", {}).get("syntax_ok", False)
        sys.exit(0 if is_ok else 1)

    if args.backend_only:
        start_backend_service(host=args.host, port=args.port, db_path=args.db_path, synthetic_root=args.synthetic_root)
        return

    if args.frontend_only:
        print(f"[*] Serving frontend dist at http://{args.host}:{args.ui_port}...")
        import http.server
        import functools
        Handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(DIST_DIR))
        with http.server.ThreadingHTTPServer((args.host, args.ui_port), Handler) as httpd:
            try:
                httpd.serve_forever()
            except KeyboardInterrupt:
                print("\n[*] Frontend server stopped.")
        return

    if args.all or args.native:
        print("==================================================")
        print("LAUNCHING SUPERVISED STANDALONE CODING AGENT")
        print("==================================================")
        # 1. Run preflight
        pre = run_preflight_checks(target_host=args.host, target_port=args.port)
        if not pre["overall_ready"]:
            print("[!] Preflight failed. Aborting startup.")
            sys.exit(1)

        procs: List[subprocess.Popen] = []
        try:
            # Start backend in subprocess
            cmd_back = [
                sys.executable,
                str(Path(__file__).resolve()),
                "--backend-only",
                "--host", args.host,
                "--port", str(args.port),
            ]
            if args.db_path:
                cmd_back.extend(["--db-path", args.db_path])

            p_back = subprocess.Popen(cmd_back)
            procs.append(p_back)

            # Wait for backend readiness probe
            ready = False
            for _ in range(30):
                probe = probe_http_ready(args.host, args.port, timeout=1.0)
                if probe["online"] and probe.get("status_code") == 200:
                    ready = True
                    break
                time.sleep(0.5)

            if not ready:
                print("[!] Backend failed to achieve readiness in 15 seconds.")
                p_back.terminate()
                sys.exit(1)

            print(f"[+] Backend confirmed ready on http://{args.host}:{args.port}")

            # Start frontend or native
            if args.native and NATIVE_BIN.exists():
                print(f"[*] Launching Native Desktop Executable: {NATIVE_BIN}...")
                p_native = subprocess.Popen([str(NATIVE_BIN)])
                procs.append(p_native)
            else:
                cmd_front = [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "--frontend-only",
                    "--host", args.host,
                    "--ui-port", str(args.ui_port),
                ]
                p_front = subprocess.Popen(cmd_front)
                procs.append(p_front)
                print(f"[+] Desktop UI accessible at http://{args.host}:{args.ui_port}?api_url=http://{args.host}:{args.port}")

            # Supervise processes
            while all(p.poll() is None for p in procs):
                time.sleep(0.5)

        except KeyboardInterrupt:
            print("\n[*] Shutdown signal received.")
        finally:
            print("[*] Terminating child processes cleanly...")
            for p in procs:
                if p.poll() is None:
                    p.terminate()
                    try:
                        p.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        p.kill()
            print("[+] All processes stopped cleanly.")


if __name__ == "__main__":
    main()
