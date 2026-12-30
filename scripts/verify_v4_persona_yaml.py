"""Verify V4 persona YAML files parse and report checksums without printing full text."""
import hashlib
import sys
import yaml
from pathlib import Path


def main() -> int:
    base = Path(__file__).resolve().parents[1] / "configs" / "persona" / "v4"
    for f in sorted(base.glob("*.yaml")):
        data = yaml.safe_load(f.read_text(encoding="utf-8"))
        sp = data["system_prompt"]
        digest = hashlib.sha256(sp.encode("utf-8")).hexdigest()
        paras = sp.count("\n\n") + 1
        print(
            f"{f.name}: persona_id={data['persona_id']!r} version={data['version']!r} "
            f"channel={data['metadata']['channel']!r} sha256={digest} "
            f"paragraphs={paras} chars={len(sp)}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
