"""Standalone Uvicorn API Positive Workflow Smoke Test (SKYRA-C-38).

Executes the complete end-to-end positive coding lifecycle against a real loopback
Uvicorn backend process with zero Jarvis imports on sys.path:
1. Process Startup & Health Checks (/live and /ready under Schema v11).
2. Human Principal Authentication via /v1/auth/dev-session.
3. Disposable Project and Conversation Creation.
4. Read-Only Tool-Backed Source Inspection.
5. Developer Request Execution via /v1/agent/runs synthesizing multi-file candidate change set.
6. Proposal Persistence Verification (proposals count >= 2, non-zero).
7. Review Package Inspection (read-only diff, AST verification, ready_for_review).
8. Authoritative Human Review Decision: revision_requested bound to snapshot digest.
9. Conversation Review History Verification (authoritative records in SQLite).
10. Revision 2 Synthesis: incremented revision_index=2, supersedes prior change set, unapproved.
11. Rehearsal Security Invariant: unapproved change set rehearsal rejected (HTTP 403).
12. Authoritative Human Review Decision 2: approved.
13. Synthetic Delivery Rehearsal Execution on Approved Revision 2.
14. Rehearsal Recovery Non-Destructive Inspection.
15. Cold Process Restart Persistence: database records (projects, proposals, reviews, change sets)
    survive Uvicorn process reboot on Schema v11 SQLite.
16. Source Immutability Verification: real project source files remain 100% byte-for-byte identical (0 bytes modified).
17. Clean Process Shutdown.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
APPS_DIR = HERE.parent.parent
PORT = 8028
HOST = "127.0.0.1"


def http_request(
    method: str,
    path: str,
    body: dict | None = None,
    headers: dict | None = None,
    timeout: float = 8.0,
) -> tuple[int, dict | str]:
    url = f"http://{HOST}:{PORT}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers = {"Accept": "application/json"}
    if body is not None:
        req_headers["Content-Type"] = "application/json"
    if headers:
        req_headers.update(headers)

    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw


def wait_for_ready(timeout: float = 12.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(0.2)
        try:
            st, res = http_request("GET", "/ready")
            if st == 200 and isinstance(res, dict) and res.get("status") == "ready":
                return True
        except Exception:
            pass
    raise RuntimeError(f"Backend failed to become ready within {timeout}s")


def run_positive_smoke_test():
    temp_dir = Path(tempfile.mkdtemp(prefix="skyra_smoke_c38_"))
    db_path = temp_dir / "smoke_c38.sqlite3"
    ws_dir = temp_dir / "workspace"
    ws_dir.mkdir(parents=True, exist_ok=True)
    (ws_dir / "services").mkdir(parents=True, exist_ok=True)
    (ws_dir / "tests").mkdir(parents=True, exist_ok=True)

    synthetic_staging = temp_dir / "synthetic_stage"
    synthetic_staging.mkdir(parents=True, exist_ok=True)
    (synthetic_staging / "services").mkdir(parents=True, exist_ok=True)
    (synthetic_staging / "tests").mkdir(parents=True, exist_ok=True)

    f1_initial = (
        '"""Legacy payment gateway."""\n\n'
        'def process_payment(amount: float, currency: str) -> dict:\n'
        '    return {"status": "pending", "amount": amount, "currency": currency}\n\n'
        'def validate_webhook(payload: dict) -> bool:\n'
        '    return False\n'
    )
    f2_initial = (
        '"""Legacy tests for payment gateway."""\n'
        'from services.payment_gateway import process_payment\n\n'
        'def test_process_payment():\n'
        '    res = process_payment(50.0, "USD")\n'
        '    assert res["status"] == "pending"\n'
    )

    f1_file = ws_dir / "services" / "payment_gateway.py"
    f2_file = ws_dir / "tests" / "test_payment_gateway.py"
    f1_file.write_bytes(f1_initial.encode("utf-8"))
    f2_file.write_bytes(f2_initial.encode("utf-8"))

    (synthetic_staging / "services" / "payment_gateway.py").write_bytes(f1_initial.encode("utf-8"))
    (synthetic_staging / "tests" / "test_payment_gateway.py").write_bytes(f2_initial.encode("utf-8"))

    f1_initial_sha = hashlib.sha256(f1_file.read_bytes()).hexdigest()
    f2_initial_sha = hashlib.sha256(f2_file.read_bytes()).hexdigest()

    python_exe = sys.executable
    launch_script = APPS_DIR / "skyra-coding-agent" / "launch_coding_agent.py"

    log_trace = []
    def log(step: int, msg: str, extra: dict | None = None):
        entry = f"Step {step:02d}: {msg}"
        if extra:
            entry += f" | {extra}"
        print(entry)
        log_trace.append(entry)

    proc = None
    try:
        # Step 1: Start Uvicorn backend process
        env = dict(os.environ)
        env["SKYRA_CODING_DEV_MODE"] = "true"
        proc = subprocess.Popen(
            [
                python_exe,
                str(launch_script),
                "--backend-only",
                "--host", HOST,
                "--port", str(PORT),
                "--db-path", str(db_path),
                "--synthetic-root", str(temp_dir),
            ],
            cwd=str(APPS_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        log(1, f"Started standalone Uvicorn backend process (PID={proc.pid})")
        wait_for_ready(timeout=12.0)

        # Step 2: Verify /live and /ready
        st_ready, res_ready = http_request("GET", "/ready")
        assert st_ready == 200 and res_ready["version"] == 11 and res_ready["status"] == "ready"
        st_live, res_live = http_request("GET", "/live")
        assert st_live == 200 and res_live["status"] == "ok"
        log(2, "Verified /ready (Schema v11) and /live (status: ok)", {"schema": res_ready["version"]})

        # Step 3: Authenticate Controller Principal
        st_auth, res_auth = http_request("POST", "/v1/auth/dev-session", {"actor": "smoke_controller", "role": "controller"})
        assert st_auth == 200 and "token" in res_auth
        token = res_auth["token"]
        headers = {"Authorization": f"Bearer {token}"}
        log(3, "Authenticated controller principal via dev-session", {"actor": res_auth["actor"]})

        # Step 4: Register disposable project
        proj_payload = {"id": "prj_smoke_c38", "name": "Payment Gateway Project", "mode": "full", "version": 1}
        st_proj, res_proj = http_request("POST", "/v1/projects", proj_payload, headers=headers)
        assert st_proj == 201
        log(4, "Registered disposable project", {"project_id": res_proj["id"]})

        # Register workspace directory
        ws_reg_payload = {"directory": str(ws_dir)}
        st_ws, _ = http_request("POST", f"/v1/projects/{res_proj['id']}/workspace", ws_reg_payload, headers=headers)
        log(4, "Registered workspace directory", {"workspace": str(ws_dir)})

        # Step 5: Create a conversation (32 hex characters)
        conv_id = hashlib.sha256(b"c38_smoke_conv_hex32").hexdigest()[:32]
        st_conv, res_conv = http_request("POST", f"/v1/projects/{res_proj['id']}/conversations", {"id": conv_id}, headers=headers)
        assert st_conv == 201
        log(5, "Created project conversation", {"conv_id": conv_id})

        # Step 6: Tool-backed source file exploration
        task_payload = {
            "project": res_proj["id"],
            "action": "read",
            "resource": "services/payment_gateway.py",
            "payload": {"line": 1},
            "conversation": conv_id,
        }
        st_task, res_task = http_request("POST", "/v1/tasks", task_payload, headers=headers)
        assert st_task == 201
        log(6, "Executed authorized source read task", {"task_id": res_task["id"]})

        # Step 7: Developer Request 1 — Execute Agent Reasoning Loop & Synthesize Change Set
        run1_payload = {
            "project_id": res_proj["id"],
            "conversation_id": conv_id,
            "message": "Prepare multi-file change set refactoring payment gateway and tests with fee calculation and webhook validation",
        }
        st_run1, res_run1 = http_request("POST", "/v1/agent/runs", run1_payload, headers=headers)
        if st_run1 != 200 or not res_run1.get("change_set"):
            print("RUN 1 FAILED OR HAS NO CS:")
            print("Status:", st_run1)
            print("Response:", res_run1)
        assert st_run1 == 200, f"Expected 200 on agent run, got {st_run1}: {res_run1}"
        assert res_run1["state"] == "completed"
        cs1 = res_run1.get("change_set")
        assert cs1 is not None, "Expected candidate change set from agent run"
        cs1_id = cs1["change_set_id"]
        cs1_digest = cs1["snapshot_digest"]
        log(7, "Synthesized multi-file candidate change set", {
            "change_set_id": cs1_id,
            "file_count": len(cs1["files"]),
            "snapshot_digest": cs1_digest[:16] + "...",
            "revision_index": cs1["revision_index"],
        })

        # Step 8: Proposal Persistence in Schema v11 Store (Proposals count >= 2, non-zero!)
        st_props, res_props = http_request("GET", f"/v1/conversations/{conv_id}/proposals", headers=headers)
        assert st_props == 200
        assert len(res_props) == 2, f"Expected 2 persisted proposals, got {len(res_props)}"
        log(8, "Verified persisted candidate proposals in SQLite", {"proposals_count": len(res_props)})

        # Step 9: Inspect Change Set Review Package
        st_pkg, res_pkg = http_request("GET", f"/v1/agent/changesets/{cs1_id}/review-package", headers=headers)
        assert st_pkg == 200
        assert res_pkg["ready_for_review"] is True
        assert len(res_pkg["files"]) == 2
        log(9, "Inspected read-only review package and AST validation", {
            "ready_for_review": res_pkg["ready_for_review"],
            "file_count": len(res_pkg["files"]),
        })

        # Step 10: Submit Authoritative Human Review Decision 1 (revision_requested)
        rev1_payload = {
            "verdict": "revision_requested",
            "snapshot_digest": cs1_digest,
            "feedback": "Add fee calculation parameter fee_rate=0.02 and validate signature parameter",
        }
        st_rev1, res_rev1 = http_request("POST", f"/v1/agent/changesets/{cs1_id}/review", rev1_payload, headers=headers)
        assert st_rev1 == 200
        assert res_rev1["status"] == "revision_requested"
        log(10, "Submitted human review decision: revision_requested", {
            "verdict": res_rev1["verdict"],
            "change_set_id": cs1_id,
        })

        # Step 11: Verify Review History
        st_hist1, res_hist1 = http_request("GET", f"/v1/conversations/{conv_id}/review-history", headers=headers)
        assert st_hist1 == 200
        assert len(res_hist1) == 1
        assert res_hist1[0]["verdict"] == "revision_requested"
        log(11, "Verified authoritative review record persisted in SQLite", {"history_count": len(res_hist1)})

        # Step 12: Developer Request 2 — Synthesize Revision 2
        run2_payload = {
            "project_id": res_proj["id"],
            "conversation_id": conv_id,
            "message": "Revise payment gateway with fee calculation and fee rate parameter according to feedback",
        }
        st_run2, res_run2 = http_request("POST", "/v1/agent/runs", run2_payload, headers=headers)
        assert st_run2 == 200
        cs2 = res_run2["change_set"]
        assert cs2 is not None
        cs2_id = cs2["change_set_id"]
        cs2_digest = cs2["snapshot_digest"]
        assert cs2["revision_index"] == 2
        assert cs2["supersedes_change_set_id"] == cs1_id
        assert cs2["status"] == "proposed"  # Approval does NOT carry over
        log(12, "Synthesized Revision 2 with incremented revision_index and lineage link", {
            "change_set_id": cs2_id,
            "revision_index": cs2["revision_index"],
            "supersedes": cs1_id,
            "status": cs2["status"],
        })

        # Step 13: Rehearsal Security Invariant — Unapproved Change Set Rehearsal Rejected
        reh_unauth_payload = {"target_workspace": str(synthetic_staging)}
        st_reh_rej, _ = http_request("POST", f"/v1/agent/changesets/{cs2_id}/rehearse", reh_unauth_payload, headers=headers)
        assert st_reh_rej in (403, 409), f"Expected 403 or 409 on unapproved rehearsal, got {st_reh_rej}"
        log(13, "Enforced security gate: unapproved rehearsal strictly rejected", {"status_code": st_reh_rej})

        # Step 14: Submit Authoritative Human Review Decision 2 (approved)
        rev2_payload = {
            "verdict": "approved",
            "snapshot_digest": cs2_digest,
            "feedback": "Approved for synthetic delivery rehearsal",
        }
        st_rev2, res_rev2 = http_request("POST", f"/v1/agent/changesets/{cs2_id}/review", rev2_payload, headers=headers)
        assert st_rev2 == 200
        assert res_rev2["status"] == "approved"
        log(14, "Submitted human review decision: approved", {
            "verdict": res_rev2["verdict"],
            "change_set_id": cs2_id,
        })

        # Step 15: Execute Synthetic Delivery Rehearsal on Approved Revision 2
        reh_payload = {"target_workspace": str(synthetic_staging)}
        st_reh, res_reh = http_request("POST", f"/v1/agent/changesets/{cs2_id}/rehearse", reh_payload, headers=headers)
        assert st_reh == 200, f"Expected 200 on approved rehearsal, got {st_reh}: {res_reh}"
        assert res_reh.get("state") in ("delivered", "passed", "success", "prepared", "verified")
        log(15, "Executed synthetic delivery rehearsal on disposable staging workspace", {
            "rehearsal_state": res_reh.get("state"),
            "files_staged": len(res_reh.get("files", [])),
        })

        # Step 16: Inspect Non-Destructive Rehearsal Recovery State
        st_rec, res_rec = http_request(
            "GET",
            f"/v1/agent/changesets/{cs2_id}/rehearsal-recovery?target_workspace={urllib.request.quote(str(synthetic_staging))}",
            headers=headers,
        )
        assert st_rec == 200
        log(16, "Inspected rehearsal recovery status non-destructively", {"recovery_status": st_rec})

        # Step 17: Cold Process Restart Persistence under Schema v11
        proc.terminate()
        proc.wait(timeout=5)
        log(17, "Terminated initial backend process for cold restart test")

        proc = subprocess.Popen(
            [
                python_exe,
                str(launch_script),
                "--backend-only",
                "--host", HOST,
                "--port", str(PORT),
                "--db-path", str(db_path),
                "--synthetic-root", str(temp_dir),
            ],
            cwd=str(APPS_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        wait_for_ready(timeout=12.0)
        log(17, f"Restarted backend process on same SQLite database (PID={proc.pid})")

        # Re-authenticate fresh principal session
        st_auth2, res_auth2 = http_request("POST", "/v1/auth/dev-session", {"actor": "smoke_controller", "role": "controller"})
        assert st_auth2 == 200
        reloaded_headers = {"Authorization": f"Bearer {res_auth2['token']}"}

        # Verify project persists
        st_get_proj, res_get_proj = http_request("GET", f"/v1/projects/{res_proj['id']}", headers=reloaded_headers)
        assert st_get_proj == 200 and res_get_proj["id"] == res_proj["id"]

        # Verify all proposals persist across restart (all 4 proposals)
        st_re_props, res_re_props = http_request("GET", f"/v1/conversations/{conv_id}/proposals", headers=reloaded_headers)
        assert st_re_props == 200 and len(res_re_props) == 4

        # Verify complete review history persists across restart (both decisions: revision_requested & approved)
        st_re_hist, res_re_hist = http_request("GET", f"/v1/conversations/{conv_id}/review-history", headers=reloaded_headers)
        assert st_re_hist == 200 and len(res_re_hist) == 2
        assert res_re_hist[0]["verdict"] == "revision_requested"
        assert res_re_hist[1]["verdict"] == "approved"

        # Verify change set lineage reconstructed from SQLite
        st_re_cs2, res_re_cs2 = http_request("GET", f"/v1/agent/changesets/{cs2_id}", headers=reloaded_headers)
        assert st_re_cs2 == 200
        assert res_re_cs2["revision_index"] == 2
        assert res_re_cs2["status"] == "approved"
        assert res_re_cs2["supersedes_change_set_id"] == cs1_id
        log(17, "Verified durable projects, proposals (4), reviews (2), and change sets survive cold reboot in Schema v11")

        # Immutability verification: Original workspace files remain 100% untouched
        f1_final_sha = hashlib.sha256(f1_file.read_bytes()).hexdigest()
        f2_final_sha = hashlib.sha256(f2_file.read_bytes()).hexdigest()
        assert f1_initial_sha == f1_final_sha, "Original services/payment_gateway.py modified!"
        assert f2_initial_sha == f2_final_sha, "Original tests/test_payment_gateway.py modified!"
        log(17, "Verified real workspace source files are 100% byte-for-byte untouched (0 bytes modified)")

        # Step 18: Clean Process Shutdown
        proc.terminate()
        proc.wait(timeout=5)
        proc = None
        log(17, "Cleanly shut down all owned Uvicorn backend processes")

    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)
        shutil.rmtree(temp_dir, ignore_errors=True)

    print("\n" + "=" * 70)
    print("ALL POSITIVE CODING WORKFLOW STEPS COMPLETED WITH 100% SUCCESS!")
    print("=" * 70)
    return log_trace


if __name__ == "__main__":
    run_positive_smoke_test()
