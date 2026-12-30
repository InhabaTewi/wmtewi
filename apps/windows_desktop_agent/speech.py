import asyncio
import io
import os
from pathlib import Path
import wave


MAX_AUDIO_BYTES = 2_000_000


class SpeechError(Exception):
    pass


class LocalSpeech:
    def __init__(self, python: str, model: str) -> None:
        self.python = python
        self.model = model
        self.lock = asyncio.Lock()

    @classmethod
    def from_environment(cls) -> "LocalSpeech | None":
        python = os.environ.get("WMTEWI_DESKTOP_TTS_PYTHON")
        model = os.environ.get("WMTEWI_DESKTOP_TTS_MODEL")
        if not python and not model:
            return None
        if not python or not model:
            raise SpeechError("speech_configuration_incomplete")
        return cls(python, model)

    async def generate(self, text: str) -> bytes:
        if not text or len(text) > 100:
            raise SpeechError("speech_text_invalid")
        if self.lock.locked():
            raise SpeechError("speech_busy")
        async with self.lock:
            env = os.environ.copy()
            env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
                        "HF_HUB_DISABLE_TELEMETRY": "1", "WMTEWI_TTS_MODEL": self.model})
            try:
                process = await asyncio.create_subprocess_exec(
                    self.python, str(Path(__file__).with_name("speech_worker.py")),
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL, env=env,
                )
            except OSError as exc:
                raise SpeechError("speech_start_failed") from exc
            try:
                async def exchange() -> bytes:
                    assert process.stdin is not None and process.stdout is not None
                    process.stdin.write(text.encode("utf-8"))
                    await process.stdin.drain()
                    process.stdin.close()
                    chunks: list[bytes] = []
                    size = 0
                    while chunk := await process.stdout.read(65536):
                        size += len(chunk)
                        if size > MAX_AUDIO_BYTES:
                            raise SpeechError("speech_audio_invalid")
                        chunks.append(chunk)
                    if await process.wait() != 0:
                        raise SpeechError("speech_generation_failed")
                    return b"".join(chunks)

                try:
                    data = await asyncio.wait_for(exchange(), timeout=240)
                except TimeoutError as exc:
                    raise SpeechError("speech_generation_timeout") from exc
                except OSError as exc:
                    raise SpeechError("speech_generation_failed") from exc
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
            validate_audio(data)
            return data


def validate_audio(data: bytes) -> None:
    try:
        with wave.open(io.BytesIO(data), "rb") as audio:
            channels = audio.getnchannels()
            rate = audio.getframerate()
            width = audio.getsampwidth()
            frames = audio.getnframes()
            if channels != 1 or width != 2 or rate != 24000 or not 0 < frames <= 30 * rate:
                raise SpeechError("speech_audio_invalid")
            if len(audio.readframes(frames)) != frames * channels * width:
                raise SpeechError("speech_audio_invalid")
    except (wave.Error, EOFError) as exc:
        raise SpeechError("speech_audio_invalid") from exc
