"""Validate task pins and measure the exact local HF directory without defaults."""

import hashlib
import json
from pathlib import Path

from pydantic import ValidationError

from packages.schemas.training_model import TrainingModelMetadata


class ModelContractError(ValueError):
    pass


def claim_model_metadata(model_id: object, revision: object, values: object) -> TrainingModelMetadata:
    if values is None:
        raise ModelContractError("MODEL_METADATA_REQUIRED: explicit version and content manifest required")
    try:
        raw = values.model_dump() if isinstance(values, TrainingModelMetadata) else values
        metadata = TrainingModelMetadata.model_validate(raw)
    except ValidationError as error:
        fields = ", ".join(".".join(map(str, item["loc"])) for item in error.errors())
        raise ModelContractError(f"MODEL_METADATA_INVALID: {fields}") from error
    if model_id != metadata.model_id or revision != metadata.revision:
        raise ModelContractError("MODEL_IDENTITY_MISMATCH: task ID/revision must match the pinned manifest")
    return metadata


def verify_model(root: Path, metadata: TrainingModelMetadata) -> TrainingModelMetadata:
    metadata = claim_model_metadata(metadata.model_id, metadata.revision, metadata)
    try:
        if root.is_symlink() or not root.is_dir():
            raise ModelContractError("MODEL_NOT_FOUND: non-symlink HF directory required")
        if any(parent.is_symlink() for parent in root.absolute().parents):
            raise ModelContractError("MODEL_PATH_INVALID: symlink ancestor is not permitted")
        entries = list(root.rglob("*"))
        if any(path.is_symlink() or not (path.is_dir() or path.is_file()) for path in entries):
            raise ModelContractError("MODEL_PATH_INVALID: links and special files are not permitted")
        files = {path.relative_to(root).as_posix(): path for path in entries if path.is_file()}
        if set(files) != {item.path for item in metadata.files}:
            raise ModelContractError("MODEL_FILE_SET_MISMATCH: missing or unexpected model file")
        for item in metadata.files:
            path = files[item.path]
            before = path.stat()
            if before.st_size != item.size_bytes:
                raise ModelContractError(f"MODEL_SIZE_MISMATCH: {item.path}")
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                for data in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(data)
            if digest.hexdigest() != item.sha256:
                raise ModelContractError(f"MODEL_CHECKSUM_MISMATCH: {item.path}")
            after = path.stat()
            if path.is_symlink() or (
                before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns
            ) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
                raise ModelContractError(f"MODEL_CHANGED_DURING_VERIFY: {item.path}")
        config = json.loads(files["config.json"].read_text(encoding="utf-8"))
        tokenizer = json.loads(files["tokenizer_config.json"].read_text(encoding="utf-8"))
        if (
            not isinstance(config, dict) or not isinstance(config.get("model_type"), str)
            or not config["model_type"] or not isinstance(tokenizer, dict)
        ):
            raise ModelContractError("MODEL_CONFIG_INVALID: HF model/tokenizer configuration required")
        for name, path in files.items():
            if name.endswith((".safetensors.index.json", ".bin.index.json")):
                index = json.loads(path.read_text(encoding="utf-8"))
                mapping = index.get("weight_map") if isinstance(index, dict) else None
                if not isinstance(mapping, dict) or not mapping or any(
                    not isinstance(shard, str) or shard not in files for shard in mapping.values()
                ):
                    raise ModelContractError("MODEL_WEIGHT_INDEX_INVALID: missing or invalid shard")
        if {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()} != set(files):
            raise ModelContractError("MODEL_CHANGED_DURING_VERIFY: directory file set changed")
    except (OSError, UnicodeError, ValueError) as error:
        if isinstance(error, ModelContractError):
            raise
        raise ModelContractError(f"MODEL_READ_FAILED: {type(error).__name__}: {error}") from error
    return metadata
