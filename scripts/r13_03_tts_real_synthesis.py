"""R13-03 长文本分段 TTS 真实合成验证（本地，独立于云端）。

仅加载 tts-test（Qwen3-TTS-12Hz-1.7B-VoiceDesign），用 web_models.segment_speech_text
对一段 >100 字文本分段，逐段调用 VoiceDesignProvider.infer 真实合成，校验每段 WAV
（采样率/帧数/时长/字节数），最后释放模型。不触碰云端、不训练、不写任何音频到日志目录。

运行：.venv-win/Scripts/python.exe scripts/r13_03_tts_real_synthesis.py
"""

import io
import json
import wave
from pathlib import Path

from apps.control_api.web_models import segment_speech_text
from apps.local_model_worker.gpu_local_providers import private_directory
from apps.local_model_worker.gpu_pool import ModelSpec
from apps.local_model_worker.gpu_tts_provider import VoiceDesignProvider
from scripts.gpu_pool import catalog

LONG_TEXT = (
    "未梦今天要告诉你，本地推理和云端推理已经真正连接起来了。"
    "在本地模式，回复完全由这台电脑上的 Qwen 模型生成，绝不悄悄回退到云端。"
    "在外部模式，未梦会借用云端模型，但仍然保留未梦的人格、记忆和知识库约束。"
    "在混合模式，最终要说的话永远由本地的人格模型来决定，外部只做一次不带历史、"
    "不带记忆、不带人格的参考分析。现在我们来验证长文本分段语音合成，"
    "这段超过一百个字的话会被切成若干小段，逐段合成，再按顺序播放。"
)


def main() -> None:
    spec = next(s for s in catalog() if s.model_instance_id == "tts-test")
    log_dir = private_directory(Path(__import__("os").environ["LOCALAPPDATA"]) / "WMTEWI-R13-GPU" / "tts-log")

    segments = segment_speech_text(LONG_TEXT)
    print(json.dumps({"input_chars": len(LONG_TEXT), "segment_count": len(segments),
                      "segment_lengths": [len(s) for s in segments]}, ensure_ascii=False), flush=True)

    provider = VoiceDesignProvider(spec, log_dir)
    results = []
    try:
        provider.start()
        print(json.dumps({"event": "tts_model_ready"}), flush=True)
        for index, text in enumerate(segments):
            audio = provider.infer(text)
            if not isinstance(audio, bytes) or not audio:
                raise RuntimeError("TTS_EMPTY_AUDIO")
            with wave.open(io.BytesIO(audio)) as wav:
                duration = wav.getnframes() / wav.getframerate() if wav.getframerate() else 0.0
                results.append({
                    "segment": index,
                    "chars": len(text),
                    "bytes": len(audio),
                    "sample_rate": wav.getframerate(),
                    "channels": wav.getnchannels(),
                    "frames": wav.getnframes(),
                    "duration_s": round(duration, 3),
                })
        print(json.dumps({"result": results}, ensure_ascii=False), flush=True)
    finally:
        provider.release()
        print(json.dumps({"event": "tts_model_released"}), flush=True)


if __name__ == "__main__":
    main()
