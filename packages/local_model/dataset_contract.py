"""Shared admission checks; Core never resolves or opens a Worker-local path."""

import hashlib
import json
from collections.abc import Iterable, Mapping
from pathlib import Path
import stat

from pydantic import TypeAdapter, ValidationError

from packages.schemas.training_dataset import DatasetFilePaths, DatasetIdentifier, TrainingDatasetMetadata

CHECKSUM_ALGORITHM = "sha256-path-manifest-v1"
FIXED_IDENTITY_HASHES = {
    "train.jsonl": "290da80510a925cd89fcfbc16b56c1faeee31a76c589ef4c15149f6756ea9368",
    "validation.jsonl": "d9a4d092689d232dee1b53873c68a2320d810174f05930ca2f650a149afc8028",
}


class DatasetContractError(ValueError):
    pass


def require_dataset_id(value: object) -> str:
    try:
        return TypeAdapter(DatasetIdentifier).validate_python(value)
    except ValidationError as error:
        raise DatasetContractError("DATASET_METADATA_INVALID: dataset_id") from error


def validate_training_record(value: object) -> None:
    if not isinstance(value, dict):
        raise DatasetContractError("DATASET_FORMAT_UNSUPPORTED: record must be a JSON object")
    messages = value.get("messages")
    if not isinstance(messages, list) or len(messages) < 2 or len(messages) % 2 != 0:
        raise DatasetContractError(
            "DATASET_FORMAT_UNSUPPORTED: expected an even count (>=2) of strictly alternating user/assistant messages",
        )
    expected_roles = ("user", "assistant") * (len(messages) // 2)
    for message, role in zip(messages, expected_roles, strict=True):
        if not isinstance(message, dict) or message.get("role") != role or not isinstance(message.get("content"), str):
            raise DatasetContractError(
                "DATASET_FORMAT_UNSUPPORTED: messages require ordered roles and string content",
            )
    for assistant in messages[1::2]:
        if not assistant["content"].strip():
            raise DatasetContractError("DATASET_EMPTY_ASSISTANT: no trainable assistant content")
    source = value.get("source")
    if not isinstance(source, dict) or not isinstance(source.get("system_prompt"), str):
        raise DatasetContractError("DATASET_FORMAT_UNSUPPORTED: source.system_prompt must be a string")


def _scan_training_lines(lines: Iterable[str], *, split: str) -> tuple[int, bool]:
    count = 0
    has_multiturn = False
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as error:
            raise DatasetContractError(f"DATASET_JSON_INVALID: {split} line {number}: {error.msg}") from error
        try:
            validate_training_record(value)
        except DatasetContractError as error:
            raise DatasetContractError(f"{error}; {split} line {number}") from error
        count += 1
        messages = value.get("messages")
        if isinstance(messages, list) and len(messages) > 2:
            has_multiturn = True
    if split == "train.jsonl" and count == 0:
        raise DatasetContractError("DATASET_EMPTY: train.jsonl has no valid training records")
    return count, has_multiturn


def count_training_records(lines: Iterable[str], *, split: str) -> int:
    return _scan_training_lines(lines, split=split)[0]


def path_manifest_sha256(hashes: Mapping[str, str]) -> str:
    digest = hashlib.sha256()
    for name, file_hash in sorted(hashes.items()):
        digest.update(name.encode("utf-8") + b"\x00" + file_hash.encode("ascii") + b"\n")
    return digest.hexdigest()


def parse_dataset_metadata(values: object) -> TrainingDatasetMetadata:
    try:
        metadata = TrainingDatasetMetadata.model_validate(values)
    except ValidationError as error:
        fields = ", ".join(".".join(str(part) for part in item["loc"]) for item in error.errors())
        raise DatasetContractError(f"DATASET_METADATA_INVALID: {fields}") from error
    if metadata.file_paths is None:
        raise DatasetContractError("DATASET_FILE_SET_REQUIRED: explicit frozen file_paths required")
    return metadata


def metadata_from_contents(
    dataset_id: str, version: str, train: str, validation: str, *,
    snapshot_files: Mapping[str, str] | None = None,
) -> TrainingDatasetMetadata:
    if snapshot_files is None:
        snapshot_files = {}
    if not isinstance(snapshot_files, Mapping) or any(
        not isinstance(name, str) or not isinstance(content, str) for name, content in snapshot_files.items()
    ):
        raise DatasetContractError("DATASET_METADATA_INVALID: snapshot_files must contain UTF-8 text files")
    if {"train.jsonl", "validation.jsonl"} & snapshot_files.keys():
        raise DatasetContractError("DATASET_FILE_SET_INVALID: snapshot_files cannot replace required splits")
    contents = {"train.jsonl": train, "validation.jsonl": validation, **snapshot_files}
    try:
        names = TypeAdapter(DatasetFilePaths).validate_python(list(contents))
    except ValidationError as error:
        raise DatasetContractError("DATASET_FILE_SET_INVALID: invalid relative file paths") from error
    hashes = {name: hashlib.sha256(contents[name].encode("utf-8")).hexdigest() for name in names}
    if version == "t09-25b-0001" and any(hashes[name] != digest for name, digest in FIXED_IDENTITY_HASHES.items()):
        raise DatasetContractError("DATASET_VERSION_MISMATCH: known t09-25b file identities differ")
    train_count, train_multiturn = _scan_training_lines(train.splitlines(), split="train.jsonl")
    validation_count, validation_multiturn = _scan_training_lines(validation.splitlines(), split="validation.jsonl")
    return parse_dataset_metadata({
        "dataset_id": dataset_id, "dataset_version": version,
        "dataset_sha256": path_manifest_sha256(hashes), "checksum_algorithm": CHECKSUM_ALGORITHM,
        "format": "chat_messages",
        "sample_count": train_count,
        "validation_sample_count": validation_count,
        "multi_turn": train_multiturn or validation_multiturn,
        "file_paths": names,
    })


def metadata_from_manifest(dataset_id: str, dvc_rev: str, manifest: object) -> TrainingDatasetMetadata:
    if not isinstance(manifest, dict):
        raise DatasetContractError("DATASET_METADATA_INVALID: manifest must be an object")
    if not isinstance(manifest.get("status"), str) or manifest["status"] not in {"validated", "frozen"}:
        raise DatasetContractError("DATASET_NOT_READY: status must be validated or frozen")
    if not isinstance(manifest.get("dataset_type"), str) or manifest["dataset_type"] not in {"chat_sft", "style_chat"}:
        raise DatasetContractError("DATASET_FORMAT_UNSUPPORTED: FIXED trainer needs chat samples")
    validation = manifest.get("validation")
    if not isinstance(validation, dict) or validation.get("valid") is not True:
        raise DatasetContractError("DATASET_NOT_READY: registration validation is missing or invalid")
    if validation.get("errors") != [] or type(validation.get("skipped_count")) is not int or validation["skipped_count"] != 0:
        raise DatasetContractError("DATASET_NOT_READY: registration has errors or skipped records")
    raw = manifest.get("training_metadata")
    declared_version = manifest.get("dataset_version")
    version = declared_version if declared_version is not None else dvc_rev
    train = manifest.get("jsonl_content")
    val = manifest.get("validation_jsonl_content")
    snapshot_files = manifest.get("snapshot_files", {})
    if raw is not None:
        metadata = parse_dataset_metadata(raw)
        if declared_version is not None and declared_version != metadata.dataset_version:
            raise DatasetContractError("DATASET_IDENTITY_MISMATCH: registered version declarations differ")
        version = metadata.dataset_version
    elif isinstance(train, str) and isinstance(val, str):
        metadata = metadata_from_contents(dataset_id, version, train, val, snapshot_files=snapshot_files)
    elif manifest.get("checksum_algorithm") == CHECKSUM_ALGORITHM:
        metadata = parse_dataset_metadata({
            "dataset_id": dataset_id, "dataset_version": version,
            "dataset_sha256": manifest.get("checksum"), "checksum_algorithm": CHECKSUM_ALGORITHM,
            "format": "chat_messages", "sample_count": validation.get("sample_count"),
            "validation_sample_count": manifest.get("validation_sample_count"),
            "file_paths": manifest.get("file_paths"),
        })
    else:
        raise DatasetContractError("DATASET_METADATA_MISSING: exported split metadata and directory digest required")
    if metadata.dataset_id != dataset_id or metadata.dataset_version != version:
        raise DatasetContractError("DATASET_IDENTITY_MISMATCH: registered identity/version differ")
    if manifest.get("checksum_algorithm") == CHECKSUM_ALGORITHM and manifest.get("checksum") != metadata.dataset_sha256:
        raise DatasetContractError("DATASET_CHECKSUM_MISMATCH: registered directory digest differs")
    if type(validation.get("sample_count")) is not int or validation["sample_count"] != metadata.sample_count:
        raise DatasetContractError("DATASET_COUNT_MISMATCH: registered train count differs")
    if train is not None:
        if not isinstance(train, str):
            raise DatasetContractError("DATASET_METADATA_INVALID: jsonl_content must be a string")
        if count_training_records(train.splitlines(), split="train.jsonl") != metadata.sample_count:
            raise DatasetContractError("DATASET_COUNT_MISMATCH: inline train count differs")
        if manifest.get("checksum_algorithm") != CHECKSUM_ALGORITHM:
            if manifest.get("checksum") != hashlib.sha256(train.encode("utf-8")).hexdigest():
                raise DatasetContractError("DATASET_CHECKSUM_MISMATCH: inline JSONL digest differs")
    if val is not None:
        if not isinstance(val, str) or not isinstance(train, str):
            raise DatasetContractError("DATASET_METADATA_INVALID: both inline splits must be strings")
        measured = metadata_from_contents(dataset_id, version, train, val, snapshot_files=snapshot_files)
        match_metadata(metadata, measured)
    elif snapshot_files:
        raise DatasetContractError("DATASET_METADATA_INVALID: snapshot_files require both inline splits")
    return metadata


def match_metadata(expected: TrainingDatasetMetadata, actual: TrainingDatasetMetadata) -> None:
    for field in ("dataset_id", "dataset_version", "dataset_sha256", "checksum_algorithm", "format", "sample_count", "multi_turn", "file_paths"):
        if getattr(expected, field) != getattr(actual, field):
            raise DatasetContractError(f"DATASET_METADATA_MISMATCH: {field}")
    if expected.validation_sample_count is not None and expected.validation_sample_count != actual.validation_sample_count:
        raise DatasetContractError("DATASET_COUNT_MISMATCH: validation_sample_count")


def claim_dataset_metadata(
    dataset_id: str, version: str | None, sha256: str | None, metadata: TrainingDatasetMetadata | None,
) -> TrainingDatasetMetadata:
    if metadata is None:
        raise DatasetContractError("DATASET_METADATA_MISSING: claim requires registered training_metadata")
    metadata = parse_dataset_metadata(metadata)
    if metadata.dataset_id != dataset_id or metadata.dataset_version != version or metadata.dataset_sha256 != sha256:
        raise DatasetContractError("DATASET_IDENTITY_MISMATCH: claim differs from registered metadata")
    return metadata


def local_dataset_measurements(
    root: Path, *, file_paths: list[str] | None = None,
) -> tuple[str, int, int, dict[str, str], bool]:
    if not root.is_dir():
        raise DatasetContractError("DATASET_NOT_FOUND")
    if root.is_symlink() or root.is_junction():
        raise DatasetContractError("DATASET_PATH_INVALID: dataset root must not be a link")
    entries = sorted(root.rglob("*"))
    if any(path.is_symlink() or path.is_junction() or not (
        stat.S_ISREG(path.stat().st_mode) or stat.S_ISDIR(path.stat().st_mode)
    ) for path in entries):
        raise DatasetContractError("DATASET_PATH_INVALID: links and non-regular files are forbidden")
    files = {path.relative_to(root).as_posix(): path for path in entries if path.is_file()}
    for name in ("train.jsonl", "validation.jsonl"):
        if name not in files:
            raise DatasetContractError(f"DATASET_SPLIT_MISSING: {name}")
    splits = {"train.jsonl", "validation.jsonl"}
    if file_paths is None:
        file_paths = sorted(splits) if set(files) == splits | FORMAL_PACKAGE_SIDECARS else list(files)
    try:
        names = TypeAdapter(DatasetFilePaths).validate_python(file_paths)
    except ValidationError as error:
        raise DatasetContractError("DATASET_FILE_SET_INVALID: invalid relative file paths") from error
    missing = set(names) - set(files)
    if missing:
        raise DatasetContractError("DATASET_FILE_SET_MISMATCH: missing snapshot file: " + ", ".join(sorted(missing)))
    extra = set(files) - set(names)
    if extra and (set(names) != splits or extra != FORMAL_PACKAGE_SIDECARS):
        raise DatasetContractError("DATASET_FILE_SET_MISMATCH: unexpected snapshot file")
    parents = {parent for name in names for parent in (root / name).parents if parent.is_relative_to(root)}
    if any(path.is_dir() and path not in parents for path in entries):
        raise DatasetContractError("DATASET_FILE_SET_MISMATCH: unexpected directory")
    counts = {}
    hashes = {}
    has_multiturn = False
    for name in names:
        path = files[name]
        before = path.stat()
        if name in {"train.jsonl", "validation.jsonl"}:
            with path.open(encoding="utf-8") as handle:
                counts[name], multiturn = _scan_training_lines(handle, split=name)
                has_multiturn = has_multiturn or multiturn
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        hashes[name] = digest.hexdigest()
        after = path.stat()
        if path.is_symlink() or (
            before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns
        ) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
            raise DatasetContractError(f"DATASET_CHANGED_DURING_VERIFY: {name}")
    if sorted(root.rglob("*")) != entries:
        raise DatasetContractError("DATASET_CHANGED_DURING_VERIFY: directory entries changed")
    return path_manifest_sha256(hashes), counts["train.jsonl"], counts["validation.jsonl"], hashes, has_multiturn


FORMAL_PACKAGE_SIDECARS = frozenset({
    "applied_decisions.json", "dataset_manifest.json", "quality_report.json",
    "sha256_manifest.json", "training_config_v1.2.1_draft.json",
})


def local_dataset_package_sha256(root: Path) -> str:
    """Deterministic digest over EVERY regular file under ``root``.

    This is the full frozen package digest (all identity files + sidecars such
    as manifests and quality reports). It is intentionally distinct from the
    formal claim digest returned by :func:`local_dataset_measurements`, which
    covers only ``file_paths``. Same algorithm/convention as
    :func:`path_manifest_sha256`: sort names, ``name UTF-8 + NUL + hex ASCII + LF``.
    """
    if not root.is_dir():
        raise DatasetContractError("DATASET_NOT_FOUND")
    entries = sorted(root.rglob("*"))
    hashes = {}
    for path in entries:
        if path.is_symlink() or path.is_junction():
            raise DatasetContractError("DATASET_PATH_INVALID: links are forbidden")
        if not path.is_file():
            continue
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        hashes[path.relative_to(root).as_posix()] = digest.hexdigest()
    return path_manifest_sha256(hashes)
