import contextlib
import io
import os
import sys
import time


def main() -> None:
    text = sys.stdin.buffer.read(401).decode("utf-8")
    if not text or len(text) > 100:
        raise ValueError("speech_text_invalid")
    with contextlib.redirect_stdout(sys.stderr):
        import numpy as np
        import soundfile as sf
        import torch
        from qwen_tts import Qwen3TTSModel

        deadline = time.monotonic() + 120
        while torch.cuda.mem_get_info(0)[0] < 6 * 1024**3:
            if time.monotonic() >= deadline:
                raise RuntimeError("speech_gpu_memory_unavailable")
            time.sleep(2)
        torch.cuda.set_per_process_memory_fraction(0.30, 0)
        model = Qwen3TTSModel.from_pretrained(
            os.environ["WMTEWI_TTS_MODEL"], device_map="cuda:0", dtype=torch.bfloat16,
            attn_implementation=None,
        )
        if model.model.tts_model_type != "voice_design":
            raise ValueError("speech_model_invalid")
        wavs, rate = model.generate_voice_design(
            text=text, language="Chinese", instruct="清晰自然的中文测试声音。", max_new_tokens=512,
        )
        audio = np.asarray(wavs[0])
        if not audio.size or not np.isfinite(audio).all():
            raise ValueError("speech_audio_invalid")
        output = io.BytesIO()
        sf.write(output, audio, rate, format="WAV", subtype="PCM_16")
    sys.stdout.buffer.write(output.getvalue())
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
