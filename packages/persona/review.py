import json
from hashlib import sha256

from packages.persistence.models import PersonaVersion


def persona_content_sha256(version: PersonaVersion) -> str:
    content = {
        "persona_id": version.persona_id,
        "version": version.version,
        "display_name": version.display_name,
        "system_prompt": version.system_prompt,
        "metadata": version.metadata_,
    }
    encoded = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(encoded.encode("utf-8")).hexdigest()
