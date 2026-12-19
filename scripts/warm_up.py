"""Cache Qwen for network-free transcription and pre-warm optional RVC models."""
from __future__ import annotations

import os
import subprocess
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _log(msg: str) -> None:
    print(msg, flush=True)


def _torch_cuda_ok() -> bool:
    try:
        import torch
        return bool(torch.cuda.is_available())
    except Exception:
        return False


def warm_qwen() -> bool:
    python = Path(sys.prefix) / "qwen-runtime" / "Scripts" / "python.exe"
    _log("  [Qwen3-ASR] Caching 1.7B weights...")
    return subprocess.run([str(python), "-s", str(ROOT / "app" / "qwen_worker.py"), "--download"]).returncode == 0


def warm_rvc() -> bool:
    """Load TTS_RVC + run a 1-token dummy synthesis to force HuBERT/RMVPE
    download. Skips the expensive bit if both pretrain .pt files already
    exist at project root (where tts-with-rvc puts them)."""
    voice_pth = ROOT / "models" / "respeaker" / "voice.pth"
    if not voice_pth.exists():
        _log(f"  [rvc] {voice_pth.relative_to(ROOT)} missing; skipping. "
             "Drop a .pth there to enable voice cloning.")
        return False

    hubert = ROOT / "hubert_base.pt"
    rmvpe = ROOT / "rmvpe.pt"
    if hubert.exists() and rmvpe.exists():
        _log("  [rvc] hubert_base.pt + rmvpe.pt already present; pretrain cache OK.")
        return True

    # Pull .env so RESPEAKER_DEVICE etc. match runtime behaviour.
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env", override=False)
    except Exception:
        pass

    # GPU-first per user preference; respeaker_client._load_engine has its own
    # CUDA -> CPU fallback if the GPU init explodes.
    if not _torch_cuda_ok():
        os.environ["RESPEAKER_DEVICE"] = "cpu"
        _log("  [rvc] CUDA unavailable; pre-warm will run on CPU (slower one-time cost).")

    try:
        from app.respeaker_client import _load_engine
    except ImportError as exc:
        _log(f"  [rvc] import failed: {exc}")
        return False

    _log("  [rvc] loading engine (downloads HuBERT + RMVPE, ~370 MB on first install)...")
    try:
        engine = _load_engine(status_cb=lambda m: _log(f"  [rvc] {m}"))
    except Exception as exc:
        _log(f"  [rvc] engine load failed: {exc!r}")
        traceback.print_exc()
        return False

    _log("  [rvc] running 1-token dummy synthesis to flush pretrain downloads...")
    try:
        out_wav = engine(
            text="ok",
            pitch=0,
            index_rate=0.75,
            filter_radius=3,
            protect=0.33,
            rms_mix_rate=0.5,
        )
        if out_wav and Path(out_wav).exists():
            try:
                Path(out_wav).unlink()
            except OSError:
                pass
    except Exception as exc:
        _log(f"  [rvc] dummy synthesis failed: {exc!r} (engine cached; pretrains may need first-fire download).")
        return True

    _log("  [rvc] OK (engine + pretrains cached).")
    return True


def main() -> int:
    _log("Pre-warming offline-feature caches (one-time on first install)...")
    if not warm_qwen():
        return 1
    if not warm_rvc():
        _log("Optional voice cloning cache incomplete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
