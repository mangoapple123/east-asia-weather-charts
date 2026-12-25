#!/usr/bin/env python3
"""
Auto-Updating East Asia Synoptic Weather Chart Server
- Serves the interactive weather chart app on port 8765 with no-store headers for live data/API.
- Polls NOAA NOMADS in the background every 10 minutes (or 5 min while a new cycle is still completing f006..f072).
- The moment a newer GFS cycle's initial analysis (f000) is published, automatically downloads it,
  rebuilds index.html / compact.html / standalone artifact, and exposes /api/status + /api/refresh
  so open browser tabs hot-reload the latest initial field seamlessly.
"""

import json
import os
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import build_viewer
import fetch_gfs

BASE_DIR = Path(__file__).resolve().parent
DATA_PATH = BASE_DIR / "data" / "gfs_east_asia.json"
ARTIFACT_PATH = Path(
    os.environ.get(
        "WEATHER_ARTIFACT_PATH",
        "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
        "a61104e0-a0e7-4d14-b99d-312d2998e709/east_asia_weather_charts.html",
    )
)

PORT = int(os.environ.get("PORT", "8765"))
POLL_COMPLETE_SEC = 600   # Check NOMADS every 10 minutes when current cycle is complete
POLL_PARTIAL_SEC = 300    # Check every 5 minutes while new cycle is still publishing f006..f072

status_lock = threading.Lock()
update_lock = threading.Lock()
server_status = {
    "run_id": "",
    "init_utc": "",
    "init_cst": "",
    "complete": False,
    "steps_count": 0,
    "updating": False,
    "last_checked_cst": "",
    "last_updated_cst": "",
    "last_error": "",
}


def now_cst_str() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M CST")


def load_local_meta():
    if not DATA_PATH.exists():
        return
    try:
        d = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        m = d.get("meta", {})
        with status_lock:
            server_status["run_id"] = m.get("run_id") or f"{m.get('run_date', '')}_{m.get('cycle', '')}"
            server_status["init_utc"] = m.get("init_utc", "")
            server_status["init_cst"] = m.get("init_cst", "")
            server_status["complete"] = bool(m.get("complete", False))
            server_status["steps_count"] = len(d.get("steps", []))
            if not server_status["last_updated_cst"]:
                server_status["last_updated_cst"] = m.get("fetched_cst", now_cst_str())
    except Exception as exc:
        print(f"[SERVER] Failed reading local meta: {exc}", flush=True)


def run_update_check(force: bool = False):
    """Check NOMADS for newer GFS initial field / steps and rebuild HTML bundles if updated."""
    if not update_lock.acquire(blocking=False):
        return False

    try:
        with status_lock:
            server_status["updating"] = True
            server_status["last_error"] = ""

        updated, meta = fetch_gfs.fetch_latest_if_needed(force=force)
        if updated:
            build_viewer.build(BASE_DIR / "index.html", compact=False)
            build_viewer.build(BASE_DIR / "compact.html", compact=True)
            if ARTIFACT_PATH.parent.exists():
                shutil.copy2(BASE_DIR / "compact.html", ARTIFACT_PATH)
                print(f"[SERVER] Synced updated artifact to {ARTIFACT_PATH}", flush=True)

        load_local_meta()
        with status_lock:
            server_status["last_checked_cst"] = now_cst_str()
            if updated:
                server_status["last_updated_cst"] = now_cst_str()
        return updated
    except Exception as exc:
        print(f"[SERVER] Update check error: {exc}", flush=True)
        with status_lock:
            server_status["last_checked_cst"] = now_cst_str()
            server_status["last_error"] = str(exc)
        return False
    finally:
        with status_lock:
            server_status["updating"] = False
        update_lock.release()


def background_poller():
    """Periodically poll NOMADS so new GFS initial fields are pulled automatically."""
    time.sleep(8)
    while True:
        run_update_check(force=False)
        with status_lock:
            interval = POLL_COMPLETE_SEC if server_status["complete"] else POLL_PARTIAL_SEC
        time.sleep(interval)


class WeatherHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BASE_DIR), **kwargs)

    def end_headers(self):
        path = urlparse(self.path).path
        if path.startswith("/api/") or path.startswith("/data/") or path in ("/", "/index.html", "/compact.html"):
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        super().end_headers()

    def _send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/status":
            with status_lock:
                snap = dict(server_status)
            self._send_json(snap)
            return
        super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/refresh":
            # Trigger check asynchronously so UI gets instant response
            threading.Thread(target=run_update_check, kwargs={"force": False}, daemon=True).start()
            with status_lock:
                snap = dict(server_status)
                snap["triggered"] = True
            self._send_json(snap, code=202)
            return
        self.send_error(404, "Not Found")

    def log_message(self, format, *args):
        # Keep stdout clean
        pass


def main():
    load_local_meta()
    poller = threading.Thread(target=background_poller, daemon=True)
    poller.start()
    ThreadingHTTPServer.allow_reuse_address = True
    httpd = ThreadingHTTPServer(("0.0.0.0", PORT), WeatherHandler)
    print(f"[SERVER] Listening on http://0.0.0.0:{PORT} (auto-checking NOMADS every {POLL_COMPLETE_SEC // 60} min)", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
