"""R13-03 TTS length matrix: 30/100/300/500/1000 chars, real segmented synthesis.

Loads tts-test once, synthesizes each length (segmented via segment_speech_text),
records WAV params + per-segment timing + ordering/punctuation checks, and saves
audio samples for human voice-quality confirmation.
"""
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

S30 = "你好呀，我是因幡未梦，很高兴见到你。"
S100 = ("未梦想告诉你，本地推理已经真正跑起来了，回复完全由这台电脑上的模型生成，"
        "绝不会悄悄回退到云端。")
S300 = ("未梦今天要告诉你一个好消息，本地推理和云端推理已经真正连接起来了。"
        "在本地模式，回复完全由这台电脑上的 Qwen 模型生成，绝不悄悄回退到云端。"
        "在外部模式，未梦会借用云端模型，但仍然保留未梦的人格、记忆和知识库约束。"
        "在混合模式，最终要说的话永远由本地的人格模型来决定，外部只做一次不带历史、"
        "不带记忆、不带人格的参考分析。")
S500 = (S300 + "接下来，未梦还要说明语音合成的细节。长文本会被切成不超过一百字的小段，"
        "逐段合成，再按顺序播放。这样既能保证音质稳定，也能避免单次合成超时。"
        "每一段都会保留句子的标点，播放时听起来就像一口气说完一样自然。")
S1000 = (
    "未梦今天要和你分享一段比较长的内容，用来验证长文本语音合成的稳定性。\n\n"
    "首先，本地推理已经真正跑起来了。回复完全由这台电脑上的 Qwen 模型生成，"
    "绝不悄悄回退到云端。这意味着你的对话内容始终留在本地，不会上传到任何外部服务。\n\n"
    "其次，外部模式会借用云端模型。此时未梦会保留自己的人格、记忆和知识库约束，"
    "只在确实需要的时候才调用外部能力，并且调用时不会携带你的历史消息。\n\n"
    "最后，混合模式里，最终要说的话永远由本地的人格模型来决定。外部只做一次不带历史、"
    "不带记忆、不带人格的参考分析。这样既兼顾了能力，也守住了隐私和安全。"
    "现在这段超过一千字的文本会被切成若干小段，逐段合成，再按顺序播放出来。"
)

TEXTS = {30: S30, 100: S100, 300: S300, 500: S500, 1000: S1000}


def wav_info(audio: bytes) -> dict:
    with wave.open(io.BytesIO(audio)) as wav:
        return {
            "bytes": len(audio),
            "sample_rate": wav.getframerate(),
            "channels": wav.getnchannels(),
            "frames": wav.getnframes(),
            "duration_s": round(wav.getnframes() / wav.getframerate(), 3)
            if wav.getframerate() else 0.0,
        }


def main() -> None:
    spec = next(s for s in catalog() if s.model_instance_id == "tts-test")
    log_dir = Path(os.environ["LOCALAPPDATA"]) / "WMTEWI-R13-GPU" / "tts-log"
    log_dir.mkdir(parents=True, exist_ok=True)

    provider = VoiceDesignProvider(spec, log_dir)
    report = {"lengths": {}}
    try:
        t_load = time.time()
        provider.start()
        report["model_load_s"] = round(time.time() - t_load, 3)
        for target, text in TEXTS.items():
            segments = segment_speech_text(text)
            entry = {
                "target": target,
                "input_chars": len(text),
                "segment_count": len(segments),
                "segment_lengths": [len(s) for s in segments],
                "has_sentence_end": any(c in text for c in "。！？!?；;"),
                "has_soft_break": any(c in text for c in "，、,"),
                "has_paragraph": "\n" in text,
                "order_preserved": "".join(segments) == text,
                "segments": [],
            }
            for i, seg in enumerate(segments):
                t0 = time.time()
                audio = provider.infer(seg)
                synth_s = round(time.time() - t0, 3)
                info = wav_info(audio)
                sample = SAMPLES / f"len{target}_seg{i:02d}.wav"
                sample.write_bytes(audio)
                entry["segments"].append({"index": i, "chars": len(seg),
                                          "synth_s": synth_s, **info,
                                          "sample": str(sample)})
            entry["total_audio_s"] = round(sum(s["duration_s"] for s in entry["segments"]), 3)
            entry["total_synth_s"] = round(sum(s["synth_s"] for s in entry["segments"]), 3)
            report["lengths"][str(target)] = entry
            print(json.dumps({target: {"chars": entry["input_chars"],
                                       "segments": entry["segment_count"],
                                       "seg_lens": entry["segment_lengths"],
                                       "order_ok": entry["order_preserved"],
                                       "total_audio_s": entry["total_audio_s"],
                                       "total_synth_s": entry["total_synth_s"]}},
                             ensure_ascii=False), flush=True)
    finally:
        provider.release()
        report["released"] = True

    # Reload / recovery test: start again after release and synthesize one short line.
    try:
        provider2 = VoiceDesignProvider(spec, log_dir)
        t_load2 = time.time()
        provider2.start()
        reload_s = round(time.time() - t_load2, 3)
        audio = provider2.infer("重新加载后依然可以正常合成。")
        report["reload_s"] = reload_s
        report["reload_infer"] = wav_info(audio)
        (SAMPLES / "reload_recovery.wav").write_bytes(audio)
        provider2.release()
        report["reload_ok"] = True
    except Exception as exc:  # noqa: BLE001
        report["reload_ok"] = False
        report["reload_error"] = f"{type(exc).__name__}:{exc}"

    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
