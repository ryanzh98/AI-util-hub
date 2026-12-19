"""Generic OpenAI-compatible worker that runs a user-defined prompt against clipboard text."""

import base64
import os
from typing import Optional

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "google/gemma-4-26b-a4b-it:free"


def _resolve_endpoint(base_url_override: Optional[str]) -> tuple[str, str]:
    """Return (base_url, api_key). Local endpoints bypass the OpenRouter key check."""
    override = (base_url_override or "").strip()
    if override:
        return override, "ollama"
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not api_key or api_key == "sk-or-replace-me":
        raise RuntimeError("OPENROUTER_API_KEY is not set in .env")
    base_url = os.environ.get("OPENROUTER_BASE_URL", "").strip() or DEFAULT_BASE_URL
    return base_url, api_key


def run_action(
    prompt: str,
    model: str,
    temperature: float,
    text: str,
    base_url: Optional[str] = None,
) -> str:
    """Run an OpenAI-compatible chat completion synchronously and return stripped content.

    Raises RuntimeError on any failure (empty input, missing config, API error, bad response).
    """
    if not text or not text.strip():
        raise RuntimeError("Clipboard is empty")

    if not prompt or not prompt.strip():
        raise RuntimeError("Action has no prompt configured")

    base_url, api_key = _resolve_endpoint(base_url)

    resolved_model = (model or "").strip()
    if not resolved_model:
        resolved_model = os.environ.get("OPENROUTER_ACTION_DEFAULT_MODEL", "").strip()
    if not resolved_model:
        resolved_model = DEFAULT_MODEL

    try:
        temp = float(temperature)
    except (TypeError, ValueError):
        temp = 0.2
    if temp < 0.0:
        temp = 0.0
    elif temp > 2.0:
        temp = 2.0

    try:
        from openai import OpenAI
    except ImportError as e:
        raise RuntimeError(f"openai package missing: {e}")

    try:
        client = OpenAI(api_key=api_key, base_url=base_url, timeout=30.0)
        resp = client.chat.completions.create(
            model=resolved_model,
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": text},
            ],
            temperature=temp,
        )
    except Exception as e:
        raise RuntimeError(f"AI call failed ({base_url}): {e}")

    try:
        content = resp.choices[0].message.content or ""
    except (AttributeError, IndexError, TypeError) as e:
        raise RuntimeError(f"Bad AI response: {e}")

    result = content.strip()
    if not result:
        raise RuntimeError("Model returned an empty response")
    return result


def run_action_images(
    prompt: str,
    model: str,
    temperature: float,
    images: list[tuple[str, bytes]],
    base_url: Optional[str] = None,
) -> str:
    """Run an OpenAI-compatible chat completion against one or more images.

    `images` is a list of (mime_type, raw_bytes). Returns stripped content.
    Raises RuntimeError on any failure.
    """
    if not images:
        raise RuntimeError("No images provided")

    if not prompt or not prompt.strip():
        raise RuntimeError("Action has no prompt configured")

    base_url, api_key = _resolve_endpoint(base_url)

    resolved_model = (model or "").strip()
    if not resolved_model:
        resolved_model = os.environ.get("OPENROUTER_ACTION_DEFAULT_MODEL", "").strip()
    if not resolved_model:
        resolved_model = DEFAULT_MODEL

    try:
        temp = float(temperature)
    except (TypeError, ValueError):
        temp = 0.2
    temp = max(0.0, min(2.0, temp))

    try:
        from openai import OpenAI
    except ImportError as e:
        raise RuntimeError(f"openai package missing: {e}")

    content: list[dict] = [{"type": "text", "text": "Process the attached image(s)."}]
    for mime, blob in images:
        if not blob:
            continue
        b64 = base64.b64encode(blob).decode("ascii")
        content.append({
            "type": "image_url",
            "image_url": {"url": f"data:{mime or 'image/jpeg'};base64,{b64}"},
        })

    if len(content) == 1:
        raise RuntimeError("All provided image payloads were empty")

    try:
        client = OpenAI(api_key=api_key, base_url=base_url, timeout=60.0)
        resp = client.chat.completions.create(
            model=resolved_model,
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": content},
            ],
            temperature=temp,
        )
    except Exception as e:
        raise RuntimeError(f"AI call failed ({base_url}): {e}")

    try:
        result = (resp.choices[0].message.content or "").strip()
    except (AttributeError, IndexError, TypeError) as e:
        raise RuntimeError(f"Bad AI response: {e}")
    if not result:
        raise RuntimeError("Model returned an empty response")
    return result


class ClipboardActionWorker(QObject):
    done = pyqtSignal(str)
    failed = pyqtSignal(str)

    @pyqtSlot(str, str, float, str, str)
    def run(self, prompt: str, model: str, temperature: float, text: str, base_url: str) -> None:
        try:
            result = run_action(prompt, model, temperature, text, base_url or None)
        except RuntimeError as e:
            self.failed.emit(str(e))
            return
        except Exception as e:
            self.failed.emit(f"AI call failed: {e}")
            return
        self.done.emit(result)
