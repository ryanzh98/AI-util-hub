"""Standalone driver: spin up just the API server, log diagnostic prints to stdout.

Disposable. Delete after the multipart upload mystery is solved.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("LAUNCHER_API_ENABLED", "1")
os.environ.setdefault("LAUNCHER_API_HOST", "127.0.0.1")
os.environ.setdefault("LAUNCHER_API_PORT", "8009")
os.environ.setdefault("LAUNCHER_API_TOKEN", "")

from app.actions_config import load_config
from app.api_server import APIServer

CONFIG_PATH = ROOT / "clipboard_actions.json"


def _get_config():
    return load_config(CONFIG_PATH)


def main() -> int:
    server = APIServer(_get_config)
    server.start()
    if not server.is_running():
        print("[driver] FAILED to start API server", flush=True)
        return 1
    print(f"[driver] API server up at {server.bound_url}", flush=True)
    try:
        while server.is_running():
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
