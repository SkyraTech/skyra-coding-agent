"""SKYRA-C-40: Baseline Screenshot Capture Script.

Captures initial state of the application before C-40 layout repairs across:
- 1280x800
- 1440x900
- 1920x1080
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

BACKEND_PORT = 8041
PREVIEW_PORT = 1431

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
    with urllib.request.urlopen(req) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def main():
    print(f"Starting baseline capture on ports {BACKEND_PORT} / {PREVIEW_PORT}...")
    tmp_root = Path(tempfile.mkdtemp(prefix="skyra_c40_baseline_"))
    db_file = tmp_root / "baseline_c40.sqlite3"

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
                        print("Backend is ready.", flush=True)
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
                        print("Vite preview is ready.", flush=True)
                        break
            except Exception:
                pass
        else:
            raise RuntimeError("Vite preview failed to start in time.")

        # 3. Create Project & Conversation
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

        http_post(
            f"http://127.0.0.1:{BACKEND_PORT}/v1/projects/proj_visual_01/conversations",
            {"id": "conv_baseline_c40_01"},
            headers,
        )

        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless=True)

            # Viewports to capture
            viewports = [
                (1280, 800, "c40_baseline_1280x800.png"),
                (1440, 900, "c40_baseline_1440x900.png"),
                (1920, 1080, "c40_baseline_1920x1080.png"),
            ]

            for width, height, fname in viewports:
                page = browser.new_page(viewport={"width": width, "height": height})
                page.goto(f"http://127.0.0.1:{PREVIEW_PORT}")
                page.wait_for_selector(".app-header-container", timeout=10000)
                time.sleep(1)
                page.screenshot(path=str(_ARTIFACTS / fname), full_page=False)
                print(f"Captured baseline {fname} at {width}x{height}", flush=True)
                page.close()

            # Capture baseline split view at 1280x800
            page_split = browser.new_page(viewport={"width": 1280, "height": 800})
            page_split.goto(f"http://127.0.0.1:{PREVIEW_PORT}")
            page_split.wait_for_selector(".app-header-container", timeout=10000)
            split_btn = page_split.locator('button:has-text("Split View (IDE)")')
            if split_btn.count() > 0:
                split_btn.first.click()
                time.sleep(1)
            page_split.screenshot(path=str(_ARTIFACTS / "c40_baseline_split_1280x800.png"), full_page=False)
            print("Captured baseline c40_baseline_split_1280x800.png", flush=True)
            page_split.close()

            browser.close()

    finally:
        if backend_proc:
            backend_proc.terminate()
            try:
                backend_proc.wait(timeout=3)
            except Exception:
                backend_proc.kill()
        if preview_proc:
            preview_proc.terminate()
            try:
                preview_proc.wait(timeout=3)
            except Exception:
                preview_proc.kill()


if __name__ == "__main__":
    main()
