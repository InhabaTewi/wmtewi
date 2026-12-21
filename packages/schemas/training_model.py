"""Explicit HF training input identity, not GGUF inference or Adapter identity."""

from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Digest = Annotated[str, Field(strict=True, pattern=r"^[0-9a-f]{64}$")]


class ModelFile(BaseModel):
    path: str = Field(strict=True, min_length=1, max_length=1024)
    sha256: Digest
    size_bytes: int = Field(strict=True, ge=1)

    @field_validator("path")
    @classmethod
    def relative_file(cls, value: str) -> str:
        path = PurePosixPath(value)
        if (
            path.is_absolute() or path.as_posix() != value or "\\" in value or ":" in value
            or any(part in {"", ".", ".."} for part in value.split("/"))
            or any(ord(char) < 32 for char in value)
        ):
            raise ValueError("model manifest requires canonical relative POSIX file paths")
        return value


class TrainingModelMetadata(BaseModel):
    model_id: str = Field(strict=True, min_length=1, max_length=512)
    revision: str = Field(strict=True, min_length=1, max_length=256)
    format: Literal["hf-training-directory-v1"]
    checksum_algorithm: Literal["sha256-path-manifest-v1"]
    model_sha256: Digest
    files: list[ModelFile] = Field(min_length=4, max_length=100000)

    @field_validator("model_id", "revision")
    @classmethod
    def explicit_identity(cls, value: str) -> str:
        if value.strip() != value or not value.strip():
            raise ValueError("model identity must be explicit without surrounding whitespace")
        return value

    @field_validator("revision")
    @classmethod
    def version_pin(cls, value: str) -> str:
        if value.lower() in {"main", "master", "latest", "head", "pending", "unknown"}:
            raise ValueError("mutable/unresolved model revision is not an execution pin")
        return value

    @model_validator(mode="after")
    def manifest_shape(self) -> "TrainingModelMetadata":
        # Imported at validation time to reuse the C04 algorithm without an import cycle.
        from packages.local_model.dataset_contract import path_manifest_sha256

        names = [item.path for item in self.files]
        if names != sorted(set(names)):
            raise ValueError("model files must be unique and sorted by relative path")
        if not {"config.json", "tokenizer_config.json"} <= set(names):
            raise ValueError("model config and tokenizer config are required")
        if not (
            "tokenizer.json" in names or "tokenizer.model" in names
            or {"vocab.json", "merges.txt"} <= set(names)
        ):
            raise ValueError("tokenizer vocabulary files are required")
        if not any(name in names for name in (
            "model.safetensors", "pytorch_model.bin",
            "model.safetensors.index.json", "pytorch_model.bin.index.json",
        )):
            raise ValueError("HF training weights are required; GGUF is not a training base")
        if self.model_sha256 != path_manifest_sha256({item.path: item.sha256 for item in self.files}):
            raise ValueError("model digest disagrees with the declared file manifest")
        return self
