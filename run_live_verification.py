"""Live loopback network runner for SKYRA-C-27 visual scenarios.

- Starts independent mock inference server on 127.0.0.1:49926
- Starts FastAPI backend via Uvicorn on 127.0.0.1:49878 with both proj_visual_01 and proj_analytics
- Starts built frontend static server on 127.0.0.1:49879
- Executes run_visual_scenarios.mjs via Node Playwright
- Copies generated screenshots to artifact directory
- Gracefully terminates all server processes
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent.resolve()
DIST_DIR = HERE / "apps" / "desktop" / "dist"
ARTIFACT_DIR = Path(r"C:\Users\hp\.gemini\antigravity\brain\f8349f3c-459f-43a3-9401-b7db12a028c4")
RESULTS_DIR = HERE / ".results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

PYTHON_EXE = sys.executable

def main():
    print("==================================================")
    print("STARTING SKYRA-C-27 LIVE NETWORK VERIFICATION")
    print("==================================================")

    # 1. Start Mock Inference Server on 127.0.0.1:49926
    print("Starting independent mock inference server on 127.0.0.1:49926...")
    mock_server_script = HERE / "tools" / "mock_inference_server.py"
    mock_proc = subprocess.Popen(
        [PYTHON_EXE, str(mock_server_script), "--port", "49926", "--host", "127.0.0.1"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # 2. Start Python HTTP server for frontend
    print("Starting frontend static server on 127.0.0.1:49879...")
    frontend_proc = subprocess.Popen(
        [PYTHON_EXE, "-m", "http.server", "49879", "--directory", str(DIST_DIR)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # 3. Start Uvicorn API server
    print("Starting FastAPI Uvicorn server on 127.0.0.1:49878...")
    env = os.environ.copy()
    env["PYTHONPATH"] = (
        f"{HERE / 'services' / 'coding' / 'src'};"
        f"{HERE / 'packages' / 'file-skills' / 'src'};"
        f"{HERE.parent / 'skyra-jarvis' / 'services' / 'core' / 'src'};"
        f"{HERE.parent / 'skyra-jarvis' / 'packages' / 'agent-runtime' / 'src'};"
        f"{HERE.parent / 'skyra-jarvis' / 'packages' / 'jarvis-core' / 'src'};"
        f"{HERE.parent / 'skyra-jarvis' / 'workers' / 'coding' / 'src'};"
        f"{HERE.parent / 'skyra-log-hub' / 'services' / 'hub' / 'src'};"
        f"{HERE.parent / 'skyra-log-hub' / 'packages' / 'sdk-py' / 'src'}"
    )
    env["SKYRA_DEV_MODE"] = "1"
    env["SKYRA_HOST"] = "127.0.0.1"
    env["SKYRA_PORT"] = "49878"

    api_script = """
import uvicorn
from skyra_coding_service.app import create_app
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.auth import AuthService
import tempfile
import shutil
from pathlib import Path

tmp = Path(tempfile.gettempdir()) / "c27_live_srv"
if tmp.exists():
    shutil.rmtree(tmp, ignore_errors=True)
tmp.mkdir(parents=True, exist_ok=True)
synth_root = tmp / "synthetic"
synth_root.mkdir(parents=True, exist_ok=True)

# Project 1: Visual Project (Calculator)
ws_dir = synth_root / "workspace"
ws_dir.mkdir(parents=True, exist_ok=True)
(ws_dir / "main.py").write_text("# Main entrypoint\\ndef start():\\n    print('Skyra Coding Agent start')\\n", encoding="utf-8")
(ws_dir / "calculator.py").write_text("def add(a, b):\\n    return a + b\\n\\ndef multiply(a, b):\\n    return a * b\\n", encoding="utf-8")
(ws_dir / "test_calculator.py").write_text("from calculator import add, multiply\\n\\ndef test_add():\\n    assert add(2, 3) == 5\\n", encoding="utf-8")

# Project 2: Analytics Indexer Project
ws_analytics = synth_root / "ws_analytics"
ws_analytics.mkdir(parents=True, exist_ok=True)
indexer_dir = ws_analytics / "indexer"
indexer_dir.mkdir(parents=True, exist_ok=True)
(indexer_dir / "indexer.py").write_text('\"\"\"Analytics event indexing module.\"\"\"\\n\\nclass EventIndexer:\\n    def __init__(self):\\n        self.events = []\\n\\n    def add_event(self, event_id: str, payload: dict):\\n        self.events.append({\"id\": event_id, \"data\": payload})\\n', encoding="utf-8")
(indexer_dir / "storage.py").write_text('\"\"\"In-memory event storage.\"\"\"\\n\\nclass MemoryStorage:\\n    def __init__(self):\\n        self.store = {}\\n', encoding="utf-8")
tests_dir = ws_analytics / "tests"
tests_dir.mkdir(parents=True, exist_ok=True)
(tests_dir / "test_indexer.py").write_text('from indexer.indexer import EventIndexer\\n\\ndef test_indexer():\\n    idx = EventIndexer()\\n    idx.add_event("e1", {"priority": "high"})\\n    assert len(idx.events) == 1\\n', encoding="utf-8")

db = tmp / "coding.sqlite3"
store = CodingStore(str(db))
auth = AuthService(dev_mode=True)
cfg = CodingConfig(
    title="C27 Live Server",
    synthetic_workspace_root=str(synth_root),
    allow_synthetic_delivery=True,
    dev_mode=True,
    trusted_origins=["http://127.0.0.1:49879", "http://localhost:49879"],
)
container = CodingServiceContainer.create(config=cfg, store=store, auth_service=auth)

actor = "skyra_dev"
project_id = "proj_visual_01"
conv_id = "0123456789abcdef0123456789abcdef"
try:
    # Seed Project 1
    store.create_project(actor=actor, name="Visual Project", project_id=project_id)
    store.set_policy(actor=actor, project_id=project_id, mode="full", resources=["main.py", "calculator.py", "test_calculator.py"])
    container.workspace_service.register_workspace(actor=actor, project_id=project_id, directory=str(ws_dir))
    store.create_conversation(actor=actor, project_id=project_id, conversation_id=conv_id)

    # Seed Project 2 (Analytics Indexer)
    proj_analytics = "proj_analytics"
    conv_analytics = "a0123456789abcdef0123456789abcde"
    store.create_project(actor=actor, name="Analytics Indexer", project_id=proj_analytics)
    store.set_policy(actor=actor, project_id=proj_analytics, mode="full", resources=["indexer/indexer.py", "indexer/storage.py", "tests/test_indexer.py"])
    container.workspace_service.register_workspace(actor=actor, project_id=proj_analytics, directory=str(ws_analytics))
    store.create_conversation(actor=actor, project_id=proj_analytics, conversation_id=conv_analytics)
    store.append_message(actor, conv_analytics, "user", "Implement filter_by_priority for EventIndexer", "req_msg_analytics_u1")
    store.append_message(actor, conv_analytics, "assistant", "Proposed implementation for filter_by_priority in indexer/indexer.py. Static checks completed. Awaiting human review.", "req_msg_analytics_a1")

    # Seed candidate proposal on Project 2
    turn_id = store.create_model_turn(
        actor=actor,
        conversation_id=conv_analytics,
        content="Implement filter_by_priority for EventIndexer",
        mode="chat",
        provider="local_openai",
        model="mock-llama",
        request_id="req_turn_analytics_01",
        digest="a" * 64,
        context={"project_id": proj_analytics},
    )
    store.start_model_turn(actor, turn_id)
    store.complete_model_turn(actor, turn_id, reply="Proposed implementation for filter_by_priority in indexer/indexer.py. Static checks completed. Awaiting human review.")
    cs = container.agent_service.change_set_service.create_change_set(
        actor=actor,
        project_id=proj_analytics,
        conversation_id=conv_analytics,
        turn_id=turn_id,
        request_id="req_cs_analytics_01",
        candidate_proposals=[{
            "path": "indexer/indexer.py",
            "proposed_content": (
                '\"\"\"Analytics event indexing module.\"\"\"\\n\\n'
                'class EventIndexer:\\n'
                '    def __init__(self):\\n'
                '        self.events = []\\n\\n'
                '    def add_event(self, event_id: str, payload: dict):\\n'
                '        self.events.append({\"id\": event_id, \"data\": payload})\\n\\n'
                '    def filter_by_priority(self, priority: str) -> list:\\n'
                '        \"\"\"Filter stored events by payload priority.\"\"\"\\n'
                '        return [e for e in self.events if e.get(\"data\", {}).get(\"priority\") == priority]\\n'
            ),
            "summary": "Add filter_by_priority method to EventIndexer",
        }],
    )
    import asyncio
    asyncio.run(
        container.agent_service.verify_change_set(
            actor=actor,
            change_set_id=cs.change_set_id,
            operations=["syntax_check", "baseline_check", "path_confinement"],
        )
    )
except Exception as e:
    print("Seed error:", e)

app = create_app(container=container)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=49878, log_level="warning")
"""
    api_script_path = HERE / "_run_live_api_tmp.py"
    api_script_path.write_text(api_script, encoding="utf-8")

    api_proc = subprocess.Popen(
        [PYTHON_EXE, str(api_script_path)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        # Wait for servers to be up
        print("Waiting for servers to initialize...")
        time.sleep(3)

        # 4. Run visual scenarios
        print("Executing Playwright visual runner...")
        vis_env = os.environ.copy()
        vis_env["CLIENT_URL"] = "http://127.0.0.1:49879"
        vis_env["API_URL"] = "http://127.0.0.1:49878"
        vis_env["SCREENSHOT_DIR"] = str(RESULTS_DIR)
        vis_env["TEST_MAIN_PY"] = str(Path(tempfile.gettempdir()) / "c27_live_srv" / "synthetic" / "workspace" / "main.py")

        vis_proc = subprocess.run(
            ["node", str(HERE / "run_visual_scenarios.mjs")],
            env=vis_env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        print("Visual Runner Output:")
        print(vis_proc.stdout)
        if vis_proc.stderr:
            print("Visual Runner Errors:")
            print(vis_proc.stderr)

        # 5. Copy screenshots to artifact directory
        print("Copying screenshots to artifact directory...")
        copied = 0
        for png in RESULTS_DIR.glob("*.png"):
            dest = ARTIFACT_DIR / png.name
            shutil.copy2(png, dest)
            copied += 1
        print(f"Copied {copied} screenshots to {ARTIFACT_DIR}")

    finally:
        print("Terminating server processes...")
        frontend_proc.terminate()
        api_proc.terminate()
        mock_proc.terminate()
        try:
            frontend_proc.wait(timeout=2)
        except Exception:
            frontend_proc.kill()
        try:
            api_proc.wait(timeout=2)
        except Exception:
            api_proc.kill()
        try:
            mock_proc.wait(timeout=2)
        except Exception:
            mock_proc.kill()
        if api_script_path.exists():
            try:
                api_script_path.unlink()
            except Exception:
                pass
        print("Server processes terminated cleanly.")

if __name__ == "__main__":
    main()
