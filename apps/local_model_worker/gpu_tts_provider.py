"""Offline Qwen3-TTS VoiceDesign, owned by one manager through private pipes.

launch: python (base executable), site_packages (the CUDA venv), voice_index
(VoiceDesign index.json), voice_history_id and voice_sha256 (pinned UTF-8
instruction_text). Never choose a voice by display name, recency or favorite.
"""

import hashlib
import io
import json
import os
import re
import site
import subprocess
import sys
import threading
from concurrent.futures import Future
from pathlib import Path
from typing import BinaryIO

_MODEL = {
    "model_type": "qwen3_tts",
    "tts_model_type": "voice_design",
    "tts_model_size": "1b7",
    "tokenizer_type": "qwen3_tts_tokenizer_12hz",
}
_TIMEOUT = 240


def _pinned_instruction(launch: dict[str, str | int]) -> str:
    digest = launch.get("voice_sha256")
    if (not launch.get("voice_history_id") or not isinstance(digest, str)
            or not re.fullmatch("[0-9a-f]{64}", digest)):
        raise RuntimeError("TTS_VOICE_NOT_CONFIRMED")
    index = launch.get("voice_index")
    if not isinstance(index, str) or not Path(index).is_absolute():
        raise RuntimeError("TTS_VOICE_INDEX_REQUIRED")
    try:
        records = json.loads(Path(index).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise RuntimeError("TTS_VOICE_INDEX_UNAVAILABLE") from None
    if not isinstance(records, list) or not records:
        raise RuntimeError("TTS_VOICE_INDEX_INVALID")
    for row in records:
        if (not isinstance(row, dict) or row.get("id") != launch["voice_history_id"]
                or row.get("name") != "因幡未梦v1"):
            continue
        prompt = row.get("instruction_text")
        params = row.get("source_payload")
        if (row.get("model_kind") == "voice_design" and isinstance(prompt, str)
                and prompt.strip() and isinstance(params, dict)
                and params.get("instruction_text") == prompt
                and params.get("language") == "auto" and params.get("speed") == 1.0
                and hashlib.sha256(prompt.encode("utf-8")).hexdigest() == digest):
            return prompt
    raise RuntimeError("TTS_VOICE_MISSING_OR_CHANGED")


def _command(launch: dict[str, str | int], weights: Path) -> list[str]:
    python = launch.get("python")
    packages = launch.get("site_packages")
    if not isinstance(python, str) or not isinstance(packages, str) or not python or not packages:
        raise RuntimeError("TTS_PYTHON_AND_SITE_PACKAGES_REQUIRED")
    exe = Path(python)
    if not exe.is_absolute() or not exe.is_file():
        raise RuntimeError("TTS_PYTHON_MISSING")
    # A Windows venv redirector would give us the wrong PID and leave a grandchild.
    if os.name == "nt" and any((p / "pyvenv.cfg").exists() for p in (exe.parent, exe.parent.parent)):
        raise RuntimeError("TTS_BASE_PYTHON_REQUIRED")
    if not Path(packages).is_absolute() or not Path(packages).is_dir():
        raise RuntimeError("TTS_SITE_PACKAGES_MISSING")
    tokenizer = weights / "speech_tokenizer"
    if not weights.is_absolute() or not all(path.is_file() for path in (
        weights / "model.safetensors", tokenizer / "model.safetensors", tokenizer / "config.json",
    )):
        raise RuntimeError("TTS_WEIGHTS_MISSING")
    try:
        config = json.loads((weights / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise RuntimeError("TTS_MODEL_CONFIG_UNAVAILABLE") from None
    if not isinstance(config, dict) or not _MODEL.items() <= config.items():
        raise RuntimeError("TTS_WRONG_MODEL")
    return [python, "-I", "-S", "-B", "-X", "utf8", str(Path(__file__).resolve()),
            packages, str(weights)]


def _exchange(process: subprocess.Popen[bytes], value: str, starting: bool) -> bytes:
    from apps.windows_desktop_agent.speech import MAX_AUDIO_BYTES, SpeechError, validate_audio

    assert process.stdin is not None and process.stdout is not None
    process.stdin.write(json.dumps(value, ensure_ascii=False).encode("utf-8") + b"\n")
    process.stdin.flush()
    header = process.stdout.readline(64)
    if header in (b"TTS_ENVIRONMENT_UNAVAILABLE\n", b"TTS_MODEL_LOAD_FAILED\n",
                  b"TTS_WRONG_MODEL\n", b"TTS_INFERENCE_FAILED\n"):
        raise RuntimeError(header.decode("ascii").strip())
    if starting and header == b"READY\n" and process.poll() is None:
        return b""
    if not starting and re.fullmatch(rb"WAV [1-9][0-9]{0,6}\n", header):
        size = int(header[4:])
        if size <= MAX_AUDIO_BYTES:
            data = process.stdout.read(size)
            if len(data) == size:
                try:
                    validate_audio(data)
                except SpeechError:
                    raise RuntimeError("TTS_INVALID_WAV") from None
                return data
    raise RuntimeError("TTS_INVALID_OR_TRUNCATED_RESPONSE")


class VoiceDesignProvider:
    def __init__(self, spec, log_dir: Path) -> None:
        self._weights = spec.weights
        self._launch = dict(spec.launch)
        self._process: subprocess.Popen[bytes] | None = None
        self._lock = threading.Lock()
        self._draining = threading.Event()
        # No text, audio, model stderr or voice history is written to log_dir.

    @property
    def pid(self) -> int | None:
        process = self._process
        return process.pid if process is not None and process.poll() is None else None

    def start(self) -> None:
        with self._lock:
            if self._process is not None:
                raise RuntimeError("TTS_ALREADY_STARTED")
            instruction = _pinned_instruction(self._launch)
            command = _command(self._launch, self._weights)
            env = {key: os.environ[key] for key in (
                "SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA",
                "CUDA_VISIBLE_DEVICES", "USERNAME",
            ) if key in os.environ}
            env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
            self._draining.clear()
            try:
                self._process = subprocess.Popen(
                    command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError:
                raise RuntimeError("TTS_PYTHON_START_FAILED") from None
            self._request(instruction, starting=True)

    def _request(self, value: str, *, starting: bool) -> bytes:
        process = self._process
        assert process is not None
        result: Future[bytes] = Future()

        def exchange() -> None:
            try:
                result.set_result(_exchange(process, value, starting))
            except Exception as exc:  # noqa: BLE001 - propagate the pipe thread failure to its owner
                result.set_exception(exc)

        try:
            # Windows anonymous pipes have no select timeout. Bound writes as well as reads.
            threading.Thread(target=exchange, daemon=True).start()
            return result.result(timeout=_TIMEOUT)
        except TimeoutError:
            self._stop(abort=True)
            raise RuntimeError("TTS_START_TIMEOUT" if starting else "TTS_INFER_TIMEOUT") from None
        except OSError:
            self._stop(abort=True)
            raise RuntimeError("TTS_PIPE_FAILED") from None
        except BaseException:
            self._stop(abort=True)
            raise

    def infer(self, text: str) -> bytes:
        if not isinstance(text, str) or not text.strip() or len(text) > 100:
            raise ValueError("TTS_TEXT_INVALID")
        with self._lock:
            if self._draining.is_set() or self.pid is None:
                raise RuntimeError("TTS_NOT_READY")
            return self._request(text, starting=False)

    def drain(self) -> None:
        self._draining.set()
        with self._lock:
            pass  # The sole in-flight inference has completed.

    def release(self) -> None:
        self._draining.set()
        with self._lock:
            self._stop(abort=False)

    def _stop(self, *, abort: bool) -> None:
        process = self._process
        if process is None:
            return
        assert process.stdin is not None and process.stdout is not None
        if abort:
            if process.poll() is None:
                process.kill()  # Only the retained Popen handle, never a supplied PID.
            code = process.wait(timeout=10)
        else:
            process.stdin.close()  # EOF requests normal shutdown, including on parent exit.
            code = process.wait(timeout=30)
        self._process = None
        process.stdin.close()
        process.stdout.close()
        if not abort and code != 0:
            raise RuntimeError("TTS_CHILD_EXIT_FAILED")


def _serve(packages: str, weights: str, source: BinaryIO, output: BinaryIO) -> None:
    instruction = json.loads(source.readline())
    error = b"TTS_ENVIRONMENT_UNAVAILABLE\n"
    try:
        site.addsitedir(packages)
        import numpy as np
        import soundfile as sf
        import torch
        from qwen_tts import Qwen3TTSModel

        if not torch.version.cuda or not torch.cuda.is_available():
            raise RuntimeError
        torch.cuda.set_per_process_memory_fraction(0.30, 0)
        error = b"TTS_MODEL_LOAD_FAILED\n"
        model = Qwen3TTSModel.from_pretrained(
            weights, device_map="cuda:0", dtype=torch.bfloat16, attn_implementation=None,
            local_files_only=True,
        )
        error = b"TTS_WRONG_MODEL\n"
        if any(getattr(model.model, key, None) != _MODEL[key]
               for key in ("tts_model_type", "tts_model_size", "tokenizer_type")):
            raise RuntimeError
        output.write(b"READY\n")
        output.flush()
        error = b"TTS_INFERENCE_FAILED\n"
        for line in source:
            wavs, rate = model.generate_voice_design(
                text=json.loads(line), language="auto", instruct=instruction, max_new_tokens=512,
            )
            audio = np.asarray(wavs[0])
            if not audio.size or not np.isfinite(audio).all():
                raise ValueError
            wav = io.BytesIO()
            sf.write(wav, audio, rate, format="WAV", subtype="PCM_16")
            data = wav.getvalue()
            output.write(f"WAV {len(data)}\n".encode("ascii"))
            output.write(data)
            output.flush()
    except Exception:
        output.write(error)
        output.flush()
        raise


if __name__ == "__main__":
    # Keep native and Python dependency chatter off the binary protocol.
    with os.fdopen(os.dup(sys.stdout.fileno()), "wb") as pipe:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        _serve(sys.argv[1], sys.argv[2], sys.stdin.buffer, pipe)
