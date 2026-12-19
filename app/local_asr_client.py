import json
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Callable, Optional

from imageio_ffmpeg import get_ffmpeg_exe
from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

# RVC pins older Torch and Transformers. Share one isolated model process
# between the recorder, YouTube and HTTP workers; EOF shuts it down on exit.
_RUNTIME = Path(sys.prefix) / "qwen-runtime" / "Scripts" / "python.exe"
_WORKER = Path(__file__).with_name("qwen_worker.py")
_LOCK = threading.Lock()
_process = None


def _transcribe(source: str, status_cb: Optional[Callable[[str], None]]) -> str:
    global _process
    with _LOCK:
        try:
            if _process is None or _process.poll() is not None:
                if status_cb:
                    status_cb("Loading Qwen3-ASR-1.7B…")
                _process = subprocess.Popen(
                    [str(_RUNTIME), "-s", str(_WORKER)],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=sys.stderr or subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                    text=True, encoding="utf-8",
                )
            request = {"source": str(Path(source).resolve()), "ffmpeg": get_ffmpeg_exe()}
            _process.stdin.write(json.dumps(request) + "\n")
            _process.stdin.flush()
            for line in _process.stdout:
                response = json.loads(line)
                if "status" in response:
                    if status_cb:
                        status_cb(response["status"])
                    continue
                if "error" in response:
                    raise RuntimeError(response["error"])
                if not response["text"]:
                    raise RuntimeError("Qwen3-ASR returned empty transcript")
                return response["text"]
            raise RuntimeError("Qwen3-ASR worker exited. Check crash.log.")
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Qwen3-ASR runtime failed: {exc}. Run install_and_run.ps1.") from exc


def transcribe_offline(
    audio: bytes,
    status_cb: Optional[Callable[[str], None]] = None,
) -> str:
    if not audio:
        raise RuntimeError("Recording too short")
    with tempfile.NamedTemporaryFile(suffix=".wav", delete_on_close=False) as source:
        source.write(audio)
        source.close()
        return _transcribe(source.name, status_cb)


def transcribe_offline_path(
    audio_path: str,
    status_cb: Optional[Callable[[str], None]] = None,
) -> str:
    """Consume a downloaded YouTube audio file, including on inference failure."""
    path = Path(audio_path)
    try:
        return _transcribe(audio_path, status_cb)
    finally:
        if path.parent.name.startswith("vd_yt_"):
            shutil.rmtree(path.parent, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)


class LocalTranscriptionWorker(QObject):
    done = pyqtSignal(str)
    doneWithTitle = pyqtSignal(str, str)
    failed = pyqtSignal(str)
    statusChanged = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)

    @pyqtSlot(bytes)
    def transcribe(self, audio_bytes: bytes) -> None:
        try:
            text = transcribe_offline(audio_bytes, status_cb=self.statusChanged.emit)
        except RuntimeError as e:
            self.failed.emit(str(e))
            return
        self.done.emit(text)

    @pyqtSlot(str, str)
    def transcribe_path(self, audio_path: str, title: str = "") -> None:
        try:
            text = transcribe_offline_path(audio_path, status_cb=self.statusChanged.emit)
        except RuntimeError as e:
            self.failed.emit(str(e))
            return
        self.doneWithTitle.emit(text, title)
