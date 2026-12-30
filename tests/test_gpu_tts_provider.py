"""No GPU, files, subprocesses or sockets: python -B -m unittest discover -s tests -p test_gpu_tts_provider.py"""

import hashlib
import io
import json
import subprocess
import sys
import threading
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from apps.local_model_worker import gpu_tts_provider as tts


def _wav():
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", ""))
        wav.writeframes(b"\x01\x00" * 24)
    return output.getvalue()


def _record(value):
    return {
        "id": value, "name": "因幡未梦v1", "model_kind": "voice_design", "instruction_text": value,
        "source_payload": {"instruction_text": value, "language": "auto", "speed": 1.0},
    }


class VoiceDesignTests(unittest.TestCase):
    def setUp(self):
        root = Path.cwd()
        self.launch = {
            "python": sys.executable, "site_packages": str(root), "voice_index": str(root / "index.json"),
            "voice_history_id": "fixture-b", "voice_sha256": hashlib.sha256(b"fixture-b").hexdigest(),
        }
        self.spec = SimpleNamespace(weights=root, port=None, launch=self.launch)
        self.index = [_record("fixture-a"), _record("fixture-b")]
        self.model_config = dict(tts._MODEL)

        def read(path, **kwargs):
            return json.dumps(self.index if path.name == "index.json" else self.model_config)

        self.enterContext(patch.object(Path, "read_text", autospec=True, side_effect=read))
        self.enterContext(patch.object(Path, "is_file", return_value=True))
        self.enterContext(patch.object(Path, "exists", return_value=False))
        self.spawn = self.enterContext(patch.object(subprocess, "Popen"))
        self.child = self.spawn.return_value
        self.child.pid = 401
        self.child.wait.return_value = 0
        self.child.poll.return_value = None
        self.child.stdin = io.BytesIO()
        self.child.stdout = io.BytesIO(b"READY\n")

    def provider(self):
        provider = tts.VoiceDesignProvider(self.spec, Path.cwd())
        self.addCleanup(provider.release)
        return provider

    def test_unconfirmed_or_modified_voice_never_spawns(self):
        self.index[1] = _record("changed")
        with self.assertRaisesRegex(RuntimeError, "VOICE_MISSING_OR_CHANGED"):
            self.provider().start()
        self.launch.pop("voice_sha256")
        with self.assertRaisesRegex(RuntimeError, "VOICE_NOT_CONFIRMED"):
            self.provider().start()
        self.spawn.assert_not_called()

    def test_wrong_model_and_missing_environment_never_spawn(self):
        self.model_config["tts_model_type"] = "base"
        with self.assertRaisesRegex(RuntimeError, "WRONG_MODEL"):
            self.provider().start()
        self.launch.pop("python")
        with self.assertRaisesRegex(RuntimeError, "PYTHON_AND_SITE_PACKAGES_REQUIRED"):
            self.provider().start()
        self.spawn.assert_not_called()

    def test_worker_roundtrip_reuses_model_and_releases_by_eof(self):
        wav = _wav()
        model = Mock()
        model.model = SimpleNamespace(**self.model_config)
        model.generate_voice_design.return_value = ([object()], 24000)
        modules = {name: Mock() for name in ("torch", "numpy", "soundfile", "qwen_tts")}
        load = modules["qwen_tts"].Qwen3TTSModel.from_pretrained
        load.return_value = model
        modules["soundfile"].write.side_effect = lambda stream, *a, **kw: stream.write(wav)
        values = ["fixture-b", "第一句\n第二句", "尾句"]
        request = b"".join(json.dumps(s, ensure_ascii=False).encode() + b"\n" for s in values)
        response = io.BytesIO()
        with patch.dict(sys.modules, modules), patch.object(tts.site, "addsitedir"):
            tts._serve("packages", "weights", io.BytesIO(request), response)
        load.assert_called_once()
        self.assertTrue(load.call_args.kwargs["local_files_only"])
        self.assertEqual(model.generate_voice_design.call_count, 2)
        self.assertEqual(model.generate_voice_design.call_args.kwargs["instruct"], values[0])
        response.seek(0)
        self.child.stdout = response
        provider = self.provider()
        provider.start()
        self.assertEqual(provider.pid, self.child.pid)
        for text in values[1:]:
            self.assertEqual(provider.infer(text), wav)
        self.assertEqual(self.child.stdin.getvalue(), request)
        self.assertNotIn(values[0], str(self.spawn.call_args))
        provider.drain()
        with self.assertRaisesRegex(RuntimeError, "NOT_READY"):
            provider.infer("拒绝")
        provider.release()
        provider.release()
        self.assertIsNone(provider.pid)
        self.assertTrue(self.child.stdin.closed and self.child.stdout.closed)
        self.child.wait.assert_called_once()
        self.child.kill.assert_not_called()

    def test_startup_failure_and_bad_audio_reap_owned_process(self):
        for response, expected in (
            (b"TTS_ENVIRONMENT_UNAVAILABLE\n", "ENVIRONMENT_UNAVAILABLE"),
            (b"READY\nWAV 32\nshort", "TRUNCATED_RESPONSE"),
            (b"READY\nWAV 4\nxxxx", "INVALID_WAV"),
        ):
            with self.subTest(expected=expected):
                self.child.reset_mock()
                self.child.stdin = io.BytesIO()
                self.child.stdout = io.BytesIO(response)
                provider = self.provider()
                with self.assertRaisesRegex(RuntimeError, expected):
                    provider.start()
                    provider.infer("测试")
                self.child.kill.assert_called_once_with()
                self.child.wait.assert_called_once()
                self.assertIsNone(provider.pid)

    def test_start_timeout_unblocks_pipe_and_reaps_child(self):
        stopped = threading.Event()
        self.child.stdout = Mock()
        self.child.stdout.readline.side_effect = lambda size: stopped.wait(2) and b""
        self.child.kill.side_effect = stopped.set
        provider = self.provider()
        with patch.object(tts, "_TIMEOUT", 0.05), self.assertRaisesRegex(RuntimeError, "START_TIMEOUT"):
            provider.start()
        self.assertTrue(stopped.is_set())
        self.child.wait.assert_called_once()
        self.assertIsNone(provider.pid)

    def test_release_preserves_ownership_if_exit_cannot_be_confirmed(self):
        provider = self.provider()
        provider.start()
        self.child.wait.side_effect = [subprocess.TimeoutExpired("owned", 30), 0]
        with self.assertRaises(subprocess.TimeoutExpired):
            provider.release()
        self.assertEqual(provider.pid, 401)
        self.child.kill.assert_not_called()
        provider.release()
        self.assertIsNone(provider.pid)
