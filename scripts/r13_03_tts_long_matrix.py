"""R13-03 TTS long-text supplement: true ~500 and ~1000 char texts (5+ / 10+ segments)."""
import io
import json
import os
import time
import wave
from pathlib import Path

from apps.control_api.web_models import segment_speech_text
from apps.local_model_worker.gpu_tts_provider import VoiceDesignProvider
from scripts.gpu_pool import catalog

SAMPLES = Path(r"D:\AIGC\_r13_03_artifacts\tts_samples")
SAMPLES.mkdir(parents=True, exist_ok=True)

SENTENCES = [
    "未梦今天要和你分享一段比较长的内容，用来验证长文本语音合成的稳定性。",
    "本地推理已经真正跑起来了，回复完全由这台电脑上的模型生成，绝不悄悄回退到云端。",
    "这意味着你的对话内容始终留在本地，不会上传到任何外部服务。",
    "在外部模式，未梦会借用云端模型，但仍然保留自己的人格、记忆和知识库约束。",
    "只有在确实需要的时候才会调用外部能力，而且调用时不会携带你的历史消息。",
    "在混合模式，最终要说的话永远由本地的人格模型来决定，外部只做一次不带历史的参考分析。",
]


def make_text(n: int) -> str:
    out = ""
    i = 0
    while len(out) < n:
        out += SENTENCES[i % len(SENTENCES)]
        i += 1
        if i % 3 == 0:
            out += "\n\n"
    return out[:n]


def wav_info(audio: bytes) -> dict:
    with wave.open(io.BytesIO(audio)) as wav:
        return {
            "bytes": len(audio), "sample_rate": wav.getframerate(),
            "channels": wav.getnchannels(), "frames": wav.getnframes(),
            "duration_s": round(wav.getnframes() / wav.getframerate(), 3)
            if wav.getframerate() else 0.0,
        }


def main() -> None:
    spec = next(s for s in catalog() if s.model_instance_id == "tts-test")
    log_dir = Path(os.environ["LOCALAPPDATA"]) / "WMTEWI-R13-GPU" / "tts-log"
    provider = VoiceDesignProvider(spec, log_dir)
    report = {}
    try:
        t0 = time.time()
        provider.start()
        report["model_load_s"] = round(time.time() - t0, 3)
        for target in (500, 1000):
            text = make_text(target)
            segments = segment_speech_text(text)
            segs = []
            for i, seg in enumerate(segments):
                ts = time.time()
                audio = provider.infer(seg)
                info = wav_info(audio)
                info["synth_s"] = round(time.time() - ts, 3)
                info["index"] = i
                info["chars"] = len(seg)
                info["sample"] = str(SAMPLES / f"len{target}_seg{i:02d}.wav")
                (SAMPLES / f"len{target}_seg{i:02d}.wav").write_bytes(audio)
                segs.append(info)
            report[str(target)] = {
                "input_chars": len(text), "segment_count": len(segments),
                "segment_lengths": [len(s) for s in segments],
                "order_preserved": "".join(segments) == text,
                "has_paragraph": "\n" in text,
                "total_audio_s": round(sum(s["duration_s"] for s in segs), 3),
                "total_synth_s": round(sum(s["synth_s"] for s in segs), 3),
                "segments": segs,
            }
            print(json.dumps({str(target): report[str(target)]["segment_lengths"],
                              "order_ok": report[str(target)]["order_preserved"],
                              "audio_s": report[str(target)]["total_audio_s"],
                              "synth_s": report[str(target)]["total_synth_s"]},
                             ensure_ascii=False), flush=True)
    finally:
        provider.release()
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
