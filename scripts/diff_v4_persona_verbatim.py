"""Extract verbatim V4 persona texts from the session transcript and diff against YAML."""
import json
import sys
import yaml
from pathlib import Path

TRANSCRIPT = Path(
    "/root/.vscode-server/data/User/workspaceStorage/1b525fe0da7b19aeacec7b8dad3adac4/"
    "GitHub.copilot-chat/transcripts/56d33025-a343-4110-b84e-4f6d57be2c38.jsonl"
)

MARKERS = {
    "inaba-core-4.yaml": ("BEGIN_INABA_CORE_4", "END_INABA_CORE_4"),
    "inaba-web-4.yaml": ("BEGIN_INABA_WEB_4", "END_INABA_WEB_4"),
    "inaba-qq-private-4.yaml": ("BEGIN_INABA_QQ_PRIVATE_4", "END_INABA_QQ_PRIVATE_4"),
    "inaba-qq-group-4.yaml": ("BEGIN_INABA_QQ_GROUP_4", "END_INABA_QQ_GROUP_4"),
    "inaba-voice-4.yaml": ("BEGIN_INABA_VOICE_4", "END_INABA_VOICE_4"),
}


def main() -> int:
    yaml_dir = Path(__file__).resolve().parents[1] / "configs" / "persona" / "v4"
    # Collect all transcript text (concatenate content fields across lines).
    blob = ""
    for line in TRANSCRIPT.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        content = (obj.get("data") or {}).get("content")
        if isinstance(content, str):
            blob += content + "\n"

    ok = True
    for filename, (start, end) in MARKERS.items():
        si = blob.find(start)
        ei = blob.find(end)
        if si == -1 or ei == -1 or ei <= si:
            print(f"{filename}: MARKER NOT FOUND (start={si}, end={ei})")
            ok = False
            continue
        verbatim = blob[si + len(start): ei]
        # The transcript may use literal \n\n within the task text; normalize CRLF only.
        verbatim = verbatim.replace("\r\n", "\n").strip("\n")

        data = yaml.safe_load((yaml_dir / filename).read_text(encoding="utf-8"))
        mine = data["system_prompt"]

        if verbatim == mine:
            print(f"{filename}: MATCH ({len(mine)} chars)")
        else:
            ok = False
            print(f"{filename}: MISMATCH verbatim={len(verbatim)} mine={len(mine)}")
            # Show first divergence.
            for i, (a, b) in enumerate(zip(verbatim, mine)):
                if a != b:
                    print(f"  first diff at char {i}: verbatim={a!r} mine={b!r}")
                    print(f"  verbatim ctx: {verbatim[max(0,i-20):i+20]!r}")
                    print(f"  mine ctx:     {mine[max(0,i-20):i+20]!r}")
                    break
            else:
                print(f"  (length differs only; common prefix identical)")

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
