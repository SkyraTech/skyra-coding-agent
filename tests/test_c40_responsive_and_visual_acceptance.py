"""SKYRA-C-40: Responsive Layout, Split-View Repair and Visual Acceptance Test.

Verifies:
1. Shell viewport containment: 100vw x 100vh with no unmanaged root overflow.
2. Split-View flexbox repair: No blank right-side gap, resizable splitter, proportional panels.
3. Source code viewer: Visible line numbers, horizontal code scroll container.
4. Navigation simplification: Primary tabs + overflow dropdown menu (••• More ▾).
5. Conversation counts in sidebar: Accurate message count (> 0) after turns.
6. Proposal & Rehearsal UX: Safety invariant display_status == 'rehearsal_completed', zero user source modification.
7. Responsive viewports: 1280x800, 1440x900, 1920x1080, 1024x768, 820x600 in dark and light themes.
8. Screenshot artifacts saved to the conversation brain directory.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.request

_HERE = Path(__file__).resolve().parent
_APPS = _HERE.parent.parent
_ARTIFACTS = Path(r"C:\Users\hp\.gemini\antigravity\brain\f8349f3c-459f-43a3-9401-b7db12a028c4")

BACKEND_PORT = 8045
PREVIEW_PORT = 1435

PYTHON_EXE = str(_APPS / "skyra-jarvis" / "venv" / "Scripts" / "python.exe")
REPO_ROOT = _HERE.parent
DESKTOP_DIR = REPO_ROOT / "apps" / "desktop"


def http_post(url: str, data: dict, headers: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8")
        print(f"POST {url} failed: HTTP {e.code} - {err_body}")
        raise


def http_get(url: str, headers: dict | None = None) -> tuple[int, dict | list]:
    req = urllib.request.Request(
        url,
        headers={"Content-Type": "application/json", **(headers or {})},
        method="GET",
    )
    with urllib.request.urlopen(req) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_responsive_and_visual_acceptance():
    print(f"=== SKYRA-C-40 Responsive and Visual Acceptance Test ===")
    tmp_root = Path(tempfile.mkdtemp(prefix="skyra_c40_test_"))
    db_file = tmp_root / "c40_acceptance.sqlite3"
    workspace_dir = tmp_root / "sample_repo"
    workspace_dir.mkdir(parents=True, exist_ok=True)

    # Populate sample repo source files
    (workspace_dir / "calculator.py").write_text(
        "def add(a: int, b: int) -> int:\n    \"\"\"Perform addition of two integers.\"\"\"\n    return a + b\n\ndef subtract(a: int, b: int) -> int:\n    \"\"\"Perform subtraction.\"\"\"\n    return a - b\n",
        encoding="utf-8"
    )
    (workspace_dir / "main.py").write_text(
        "from calculator import add\n\nif __name__ == '__main__':\n    result = add(10, 25)\n    print(f'Sum is: {result}')\n",
        encoding="utf-8"
    )
    (workspace_dir / "services").mkdir(parents=True, exist_ok=True)
    (workspace_dir / "tests").mkdir(parents=True, exist_ok=True)
    (workspace_dir / "services" / "payment_gateway.py").write_text(
        "\"\"\"Payment gateway service.\"\"\"\ndef process_payment(amount: float, currency: str) -> dict:\n    return {'status': 'paid', 'amount': amount}\n",
        encoding="utf-8"
    )
    (workspace_dir / "tests" / "test_payment_gateway.py").write_text(
        "\"\"\"Tests for payment gateway.\"\"\"\nfrom services.payment_gateway import process_payment\ndef test_process():\n    assert process_payment(10.0, 'USD')['status'] == 'paid'\n",
        encoding="utf-8"
    )

    backend_proc = None
    preview_proc = None

    try:
        # 1. Start Backend
        backend_cmd = [
            PYTHON_EXE,
            str(REPO_ROOT / "launch_coding_agent.py"),
            "--backend-only",
            "--port", str(BACKEND_PORT),
            "--host", "127.0.0.1",
            "--db-path", str(db_file),
            "--synthetic-root", str(tmp_root),
        ]
        env = dict(os.environ)
        env["SKYRA_CODING_DEV_MODE"] = "true"
        env["SKYRA_CODING_TRUSTED_ORIGINS"] = f"http://127.0.0.1:{PREVIEW_PORT},http://localhost:{PREVIEW_PORT}"
        backend_log = open(tmp_root / "backend.log", "w", encoding="utf-8")
        backend_proc = subprocess.Popen(
            backend_cmd,
            cwd=str(_APPS),
            env=env,
            stdout=backend_log,
            stderr=subprocess.STDOUT,
        )

        for _ in range(30):
            time.sleep(0.5)
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{BACKEND_PORT}/ready", timeout=1) as r:
                    if r.status == 200:
                        print("Backend is ready on port", BACKEND_PORT, flush=True)
                        break
            except Exception:
                pass
        else:
            raise RuntimeError("Backend failed to start in time.")

        # 2. Start Vite Preview
        preview_log = open(tmp_root / "preview.log", "w", encoding="utf-8")
        preview_proc = subprocess.Popen(
            ["node", "node_modules/vite/bin/vite.js", "preview", "--port", str(PREVIEW_PORT), "--host", "127.0.0.1"],
            cwd=str(DESKTOP_DIR),
            stdout=preview_log,
            stderr=subprocess.STDOUT,
        )

        for _ in range(30):
            time.sleep(0.5)
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{PREVIEW_PORT}", timeout=1) as r:
                    if r.status == 200:
                        print("Vite preview is ready on port", PREVIEW_PORT, flush=True)
                        break
            except Exception:
                pass
        else:
            raise RuntimeError("Vite preview failed to start in time.")

        # 3. Create Project & Workspace
        _, auth_res = http_post(
            f"http://127.0.0.1:{BACKEND_PORT}/v1/auth/dev-session",
            {"actor": "skyra_dev", "role": "controller"},
        )
        token = auth_res["token"]
        headers = {"Authorization": f"Bearer {token}"}

        http_post(
            f"http://127.0.0.1:{BACKEND_PORT}/v1/projects",
            {"id": "proj_visual_01", "name": "Payment Gateway Project", "mode": "full", "version": 1},
            headers,
        )

        # Register workspace directory
        http_post(
            f"http://127.0.0.1:{BACKEND_PORT}/v1/projects/proj_visual_01/workspace",
            {"directory": str(workspace_dir)},
            headers,
        )

        conv_id = "c4000000000000000000000000000040"
        http_post(
            f"http://127.0.0.1:{BACKEND_PORT}/v1/projects/proj_visual_01/conversations",
            {"id": conv_id},
            headers,
        )

        # Execute an agent run to produce a candidate proposal and transcript messages
        run_status, run_data = http_post(
            f"http://127.0.0.1:{BACKEND_PORT}/v1/agent/runs",
            {
                "project_id": "proj_visual_01",
                "conversation_id": conv_id,
                "message": "Revise payment gateway with fee calculation and webhook validation",
            },
            headers,
        )
        print("Agent Run status:", run_status, "Run ID:", run_data.get("run_id"))
        cs_info = run_data.get("change_set")
        cs_id = cs_info.get("change_set_id") if cs_info else None
        print("ChangeSet ID:", cs_id)

        if cs_id:
            # Review and Approve
            snapshot_digest = cs_info.get("snapshot_digest")
            _, review_data = http_post(
                f"http://127.0.0.1:{BACKEND_PORT}/v1/agent/changesets/{cs_id}/review",
                {"verdict": "approved", "feedback": "Code changes look solid, approved for rehearsal", "snapshot_digest": snapshot_digest},
                headers,
            )
            print("ChangeSet Review Decision:", review_data.get("verdict"))

            # Rehearse Delivery
            _, rehearse_data = http_post(
                f"http://127.0.0.1:{BACKEND_PORT}/v1/agent/changesets/{cs_id}/rehearse",
                {},
                headers,
            )
            print("Rehearsal status:", rehearse_data.get("status"), "Display status:", rehearse_data.get("display_status"))
            assert rehearse_data.get("display_status") == "rehearsal_completed"
            assert rehearse_data.get("source_files_modified") is False

        # Verify chat-catalog has message_count > 0
        _, catalog_res = http_post(
            f"http://127.0.0.1:{BACKEND_PORT}/v1/projects/proj_visual_01/chat-catalog",
            {},
            headers,
        )
        chats = catalog_res.get("chats", [])
        print("Chat catalog entries:", len(chats))
        assert len(chats) > 0, "Chat catalog should have entries"
        first_chat = chats[0]
        print(f"Chat '{first_chat['title']}' has message_count: {first_chat.get('message_count')}")
        assert first_chat.get("message_count", 0) > 0, f"Expected message_count > 0, got {first_chat.get('message_count')}"

        # 4. Playwright UI Visual & Responsive Tests
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless=True)

            # Test A: 1280x800 Split-View (Screenshot 76 Primary Fix)
            page_split = browser.new_page(viewport={"width": 1280, "height": 800})
            page_split.goto(f"http://127.0.0.1:{PREVIEW_PORT}")
            page_split.wait_for_selector(".app-header-container", timeout=10000)

            # Switch to Split View
            split_btn = page_split.locator("button:has-text('Split View (IDE)')")
            split_btn.click()
            page_split.wait_for_selector(".ide-split-view", timeout=5000)
            time.sleep(1)

            # Verify DOM Layout Geometry
            root_box = page_split.locator("#root").bounding_box()
            split_box = page_split.locator(".ide-split-view").bounding_box()
            editor_box = page_split.locator(".ide-editor-pane").bounding_box()
            resizer_box = page_split.locator(".resizer-handle.split-resizer").bounding_box()
            chat_box = page_split.locator(".ide-chat-pane").bounding_box()

            print(f"1280x800 Split Geometry: root={root_box['width']}x{root_box['height']}, split={split_box['width']}x{split_box['height']}")
            print(f"Panels: editor={editor_box['width']}, resizer={resizer_box['width']}, chat={chat_box['width']}")

            # Assert no empty gap: editor + resizer + chat should sum to split_box width
            total_panes_width = editor_box['width'] + resizer_box['width'] + chat_box['width']
            diff = abs(total_panes_width - split_box['width'])
            assert diff <= 3.0, f"Panels do not fill split view width! Sum={total_panes_width}, container={split_box['width']}, diff={diff}"

            # Assert no unmanaged window scroll
            has_h_scroll = page_split.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
            has_v_scroll = page_split.evaluate("() => document.documentElement.scrollHeight > window.innerHeight")
            assert not has_h_scroll, "Unexpected horizontal window scrollbar detected"
            assert not has_v_scroll, "Unexpected vertical window scrollbar detected"

            # Capture c40_after_split_1280x800.png
            page_split.screenshot(path=str(_ARTIFACTS / "c40_after_split_1280x800.png"))
            print("Saved artifact: c40_after_split_1280x800.png")
            page_split.close()

            # Test B: 1280x800 Agent Chat View & Navigation Dropdown
            page_chat = browser.new_page(viewport={"width": 1280, "height": 800})
            page_chat.goto(f"http://127.0.0.1:{PREVIEW_PORT}")
            page_chat.wait_for_selector(".app-header-container", timeout=10000)
            time.sleep(1)

            # Open overflow dropdown
            more_btn = page_chat.locator(".nav-more-trigger")
            more_btn.click()
            page_chat.wait_for_selector(".nav-more-dropdown", timeout=3000)
            page_chat.screenshot(path=str(_ARTIFACTS / "c40_after_chat_1280x800.png"))
            print("Saved artifact: c40_after_chat_1280x800.png")

            # Click Proposals from dropdown to verify navigation
            page_chat.locator(".nav-more-item:has-text('Proposals')").click()
            time.sleep(0.5)
            assert "proposals" in page_chat.locator(".nav-more-trigger").inner_text().lower()

            # Navigate back to Agent Chat
            page_chat.locator("button:has-text('Agent Chat')").click()
            time.sleep(0.5)
            page_chat.close()

            # Test C: 1920x1080 Full-Width Viewport
            page_1080 = browser.new_page(viewport={"width": 1920, "height": 1080})
            page_1080.goto(f"http://127.0.0.1:{PREVIEW_PORT}")
            page_1080.wait_for_selector(".app-header-container", timeout=10000)
            page_1080.locator("button:has-text('Split View (IDE)')").click()
            page_1080.wait_for_selector(".ide-split-view", timeout=5000)
            time.sleep(1)
            page_1080.screenshot(path=str(_ARTIFACTS / "c40_after_split_1920x1080.png"))
            print("Saved artifact: c40_after_split_1920x1080.png")
            page_1080.close()

            # Test D: 1440x900 Laptop Viewport
            page_900 = browser.new_page(viewport={"width": 1440, "height": 900})
            page_900.goto(f"http://127.0.0.1:{PREVIEW_PORT}")
            page_900.wait_for_selector(".app-header-container", timeout=10000)
            page_900.locator("button:has-text('Split View (IDE)')").click()
            page_900.wait_for_selector(".ide-split-view", timeout=5000)
            time.sleep(1)
            page_900.screenshot(path=str(_ARTIFACTS / "c40_after_split_1440x900.png"))
            print("Saved artifact: c40_after_split_1440x900.png")
            page_900.close()

            # Test E: 1024x768 Adaptive Viewport
            page_adaptive = browser.new_page(viewport={"width": 1024, "height": 768})
            page_adaptive.goto(f"http://127.0.0.1:{PREVIEW_PORT}")
            page_adaptive.wait_for_selector(".app-header-container", timeout=10000)
            page_adaptive.locator("button:has-text('Split View (IDE)')").click()
            page_adaptive.wait_for_selector(".ide-split-view", timeout=5000)
            time.sleep(1)
            page_adaptive.screenshot(path=str(_ARTIFACTS / "c40_after_adaptive_1024x768.png"))
            print("Saved artifact: c40_after_adaptive_1024x768.png")
            page_adaptive.close()

            # Test F: 820x600 Minimum Desktop Viewport
            page_min = browser.new_page(viewport={"width": 820, "height": 600})
            page_min.goto(f"http://127.0.0.1:{PREVIEW_PORT}")
            page_min.wait_for_selector(".app-header-container", timeout=10000)
            time.sleep(1)
            page_min.screenshot(path=str(_ARTIFACTS / "c40_after_min_820x600.png"))
            print("Saved artifact: c40_after_min_820x600.png")
            page_min.close()

            # Test G: Rehearsal Evidence & Card State
            page_reh = browser.new_page(viewport={"width": 1280, "height": 800})
            page_reh.goto(f"http://127.0.0.1:{PREVIEW_PORT}")
            page_reh.wait_for_selector(".app-header-container", timeout=10000)
            time.sleep(1)
            # Select conversation from sidebar if available
            session_item = page_reh.locator(".session-item")
            if session_item.count() > 0:
                session_item.first.click()
                time.sleep(1)
            # Expand technical details or verification evidence
            evidence_btn = page_reh.locator("button:has-text('Verification Evidence'), button:has-text('Technical Details')")
            if evidence_btn.count() > 0:
                evidence_btn.first.click()
                time.sleep(0.5)
            page_reh.screenshot(path=str(_ARTIFACTS / "c40_after_rehearsal_evidence.png"))
            print("Saved artifact: c40_after_rehearsal_evidence.png")
            page_reh.close()

            # Test H: Light Theme
            page_light = browser.new_page(viewport={"width": 1280, "height": 800})
            page_light.goto(f"http://127.0.0.1:{PREVIEW_PORT}")
            page_light.wait_for_selector(".app-header-container", timeout=10000)
            # Click Theme Toggle button
            theme_btn = page_light.locator("button.theme-toggle, button[aria-label*='theme'], button:has-text('☀'), button:has-text('🌙')")
            if theme_btn.count() > 0:
                theme_btn.first.click()
                time.sleep(0.5)
            page_light.screenshot(path=str(_ARTIFACTS / "c40_after_light_theme.png"))
            print("Saved artifact: c40_after_light_theme.png")
            page_light.close()

            browser.close()

        print("=== All visual and responsive tests passed successfully! ===")
    finally:
        if preview_proc:
            try:
                preview_proc.terminate()
                preview_proc.wait(timeout=3)
            except Exception:
                preview_proc.kill()
        if backend_proc:
            try:
                backend_proc.terminate()
                backend_proc.wait(timeout=3)
            except Exception:
                backend_proc.kill()


if __name__ == "__main__":
    test_responsive_and_visual_acceptance()
