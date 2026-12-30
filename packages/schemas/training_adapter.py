"""C09 output manifest; distinct from model and dataset input digest domains."""

import hashlib
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.schemas.training_dataset import TrainingDatasetMetadata
from packages.schemas.training_model import Digest, ModelFile, TrainingModelMetadata

RESULT_FILES = frozenset({
    "training_config.json", "training_metrics.json", "model_and_dataset_manifest.json", "canary_report.json",
})
RESULT_FILES_V2 = frozenset({
    "training_config.json", "training_metrics.json", "model_and_dataset_manifest.json", "report.json",
})


def claim_attempt_ref(claim_token: str | None) -> str:
    if not isinstance(claim_token, str) or not claim_token:
        raise ValueError("ADAPTER_ATTEMPT_REQUIRED: a bound claim token is required")
    return hashlib.sha256(b"wmtewi-training-claim-v1\0" + claim_token.encode("utf-8")).hexdigest()


class AdapterManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["qlora-adapter-directory-v1", "qlora-adapter-directory-v2"]
    checksum_algorithm: Literal["sha256-path-manifest-v1"]
    job_id: UUID
    attempt_ref: Digest
    model_metadata: TrainingModelMetadata
    dataset_metadata: TrainingDatasetMetadata
    dataset_snapshot_id: UUID
    files: list[ModelFile] = Field(min_length=8, max_length=100000)
    directory_sha256: Digest
    size_bytes: int = Field(strict=True, ge=1)

    @model_validator(mode="after")
    def complete_manifest(self) -> "AdapterManifest":
        from packages.local_model.dataset_contract import path_manifest_sha256

        names = [entry.path for entry in self.files]
        if names != sorted(set(names)) or len({name.casefold() for name in names}) != len(names):
            raise ValueError("ADAPTER_FILE_SET_INVALID: unique sorted portable names required")
        result_files = RESULT_FILES if self.format == "qlora-adapter-directory-v1" else RESULT_FILES_V2
        required = result_files | {"adapter_config.json", "adapter_model.safetensors", "tokenizer_config.json"}
        if not required <= set(names):
            raise ValueError("ADAPTER_FILES_MISSING: weights, PEFT/tokenizer config and result files required")
        if not (
            "tokenizer.json" in names or "tokenizer.model" in names
            or {"vocab.json", "merges.txt"} <= set(names)
        ):
            raise ValueError("ADAPTER_TOKENIZER_MISSING: saved vocabulary required")
        if any(name.lower().endswith((".part", ".tmp", ".lock", ".log")) for name in names):
            raise ValueError("ADAPTER_UNFINISHED_OUTPUT: temporary files and raw logs are not deliverables")
        if self.size_bytes != sum(entry.size_bytes for entry in self.files):
            raise ValueError("ADAPTER_SIZE_MISMATCH: manifest total differs from files")
        if self.directory_sha256 != path_manifest_sha256({entry.path: entry.sha256 for entry in self.files}):
            raise ValueError("ADAPTER_DIGEST_MISMATCH: directory digest differs from file manifest")
        return self
