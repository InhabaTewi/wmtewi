import json
import os
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(os.name != "nt", reason="The telemetry collector is Windows PowerShell-specific")
def test_gpu_telemetry_serialization_and_incremental_journal():
    script = Path(__file__).parents[1] / "scripts" / "wmtewi_r12c22_gpu_soak.ps1"
    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            "-SelfTest",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["status"] == "PASS"
    assert report["source_samples"] == report["serialized_samples"] == 61
    assert report["safe_conversion"] == "List.ToArray()"
    assert report["journal_rows_read_before_finalization"] == 1
    assert report["nvidia_smi_was_not_called"] is True
