"""Identity and explicit immutable file scope for the FIXED trainer."""

from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, field_validator, model_serializer


def nonblank_identifier(value: str) -> str:
    if not value.strip() or value != value.strip():
        raise ValueError("identifier must be nonblank without surrounding whitespace")
    return value


DatasetIdentifier = Annotated[str, Field(strict=True, min_length=1, max_length=256), AfterValidator(nonblank_identifier)]
DatasetVersion = Annotated[str, Field(strict=True, min_length=1, max_length=128), AfterValidator(nonblank_identifier)]
DatasetSha256 = Annotated[str, Field(strict=True, pattern=r"^[0-9a-f]{64}$")]


def canonical_file_paths(values: list[str]) -> list[str]:
    names = set(values)
    if len(names) != len(values) or not {"train.jsonl", "validation.jsonl"} <= names:
        raise ValueError("dataset files must be unique and include both root JSONL splits")
    folded = {name.casefold() for name in names}
    if len(folded) != len(names):
        raise ValueError("dataset file paths must not collide on Windows")
    for name in names:
        path = PurePosixPath(name)
        if (
            path.is_absolute() or path.as_posix() != name
            or any(char in name for char in '\\:<>|"?*')
            or any(ord(char) < 32 for char in name)
            or any(part in {"", ".", ".."} or part.endswith((" ", ".")) for part in name.split("/"))
        ):
            raise ValueError("dataset files require canonical relative POSIX paths")
        for part in path.parts:
            stem = part.split(".")[0].upper()
            if stem in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
                raise ValueError("dataset file path uses a Windows reserved name")
        if any(parent.as_posix().casefold() in folded for parent in path.parents if parent != PurePosixPath(".")):
            raise ValueError("dataset file cannot also be a directory")
    return sorted(names)


DatasetFilePaths = Annotated[
    list[Annotated[str, Field(strict=True, min_length=1, max_length=1024)]],
    Field(min_length=2, max_length=100000), AfterValidator(canonical_file_paths),
]


class TrainingDatasetMetadata(BaseModel):
    model_config = ConfigDict(revalidate_instances="always")

    dataset_id: DatasetIdentifier
    dataset_version: DatasetVersion
    dataset_sha256: DatasetSha256
    checksum_algorithm: Literal["sha256-path-manifest-v1"]
    format: Literal["chat_messages"]
    sample_count: int = Field(strict=True, ge=1)
    validation_sample_count: int | None = Field(default=None, strict=True, ge=0)
    multi_turn: bool = False
    # Missing scope stays readable for history, but is not executable.
    file_paths: DatasetFilePaths | None = None

    @model_serializer(mode="wrap")
    def preserve_legacy_metadata(self, handler: SerializerFunctionWrapHandler):
        data = handler(self)
        if not self.multi_turn:
            data.pop("multi_turn", None)
        return data

    @field_validator("dataset_version")
    @classmethod
    def require_concrete_version(cls, value: str) -> str:
        if value == "pending-worker-export":
            raise ValueError("dataset_version requires a concrete label, not the pending-export placeholder")
        return value
