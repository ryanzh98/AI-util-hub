"""Persistent Qwen runtime. Only the installer's --download mode uses the network."""
import json
import os
import subprocess
import sys

MODEL = "Qwen/Qwen3-ASR-1.7B"
LANGUAGES: dict[str, str] = dict(zip(
    'zh en yue ar de fr es pt id it ko ru th vi ja tr hi ms nl sv da fi pl cs fil fa el hu mk ro'.split(),
    'Chinese English Cantonese Arabic German French Spanish Portuguese Indonesian Italian Korean Russian Thai Vietnamese Japanese Turkish Hindi Malay Dutch Swedish Danish Finnish Polish Czech Filipino Persian Greek Hungarian Macedonian Romanian'.split(),
    strict=True,
))


def _load(device):
    import torch
    from qwen_asr import Qwen3ASRModel

    return Qwen3ASRModel.from_pretrained(
        MODEL, device_map=device, dtype=(torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16)
        if device == 'cuda' else torch.float32,
        local_files_only=True, max_inference_batch_size=1, max_new_tokens=8192,
    )


def _transcribe(model, vad, source, ffmpeg):
    import numpy as np
    import torch
    from silero_vad import get_speech_timestamps, collect_chunks

    pcm = subprocess.check_output([
        ffmpeg, '-nostdin', '-v', 'error', '-protocol_whitelist', 'file,pipe',
        '-i', source, '-vn', '-ac', '1', '-ar', '16000', '-f', 's16le', '-',
    ])
    samples = torch.from_numpy(np.frombuffer(pcm, dtype='<i2').astype(np.float32)).div_(32768)
    if not samples.numel():
        return ''
    speech = get_speech_timestamps(samples, vad, sampling_rate=16000, speech_pad_ms=250)
    if not speech:
        return ''
    audio = collect_chunks(speech, samples).numpy()
    allowed = [LANGUAGES[code.strip().lower()] for code in os.getenv('WHISPER_LANGUAGES', 'en,zh').split(',') if code.strip()]
    context = os.getenv('WHISPER_INITIAL_PROMPT', '').strip()

    def recognize(language):
        return model.transcribe(audio=(audio, 16000), context=context, language=language)[0]

    result = recognize(allowed[0] if len(allowed) == 1 else None)
    if len(allowed) > 1 and result.language and not any(lang in allowed for lang in result.language.split(',')):
        result = recognize(allowed[0])
    return result.text.strip()


def main():
    if sys.argv[1:] == ['--download']:
        from huggingface_hub import snapshot_download
        snapshot_download(MODEL, allow_patterns=['*.json', '*.txt', '*.safetensors'])
        return

    os.environ['HF_HUB_OFFLINE'] = '1'
    output = sys.stdout
    sys.stdout = sys.stderr  # Keep dependency diagnostics out of the JSON protocol.

    def send(**message):
        print(json.dumps(message), file=output, flush=True)

    try:
        import torch
        from silero_vad import load_silero_vad
        vad = load_silero_vad()
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
        try:
            model = _load(device)
        except (RuntimeError, MemoryError) as exc:
            if device == 'cpu':
                raise
            send(status=f'GPU load failed ({exc}); using CPU.')
            device = 'cpu'
            model = _load(device)
        send(status=f'Qwen3-ASR-1.7B ready ({device})')
    except Exception as exc:
        send(error=f'Qwen load failed: {exc}. Run install_and_run.ps1.')
        return
    for line in sys.stdin:
        try:
            request = json.loads(line)
            send(text=_transcribe(model, vad, **request))
        except Exception as exc:
            send(error=f'Local transcription failed: {exc}')


if __name__ == '__main__':
    main()
