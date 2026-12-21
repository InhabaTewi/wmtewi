"""Read-only validation for a coordinated final-sync handoff bundle."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any


MANIFEST_NAME = "final-sync-manifest.json"
MANIFEST_FORMAT = "wmtewi-final-sync/v1"
REQUIRED_DOMAINS = frozenset(
    {
        "postgresql",
        "sqlite",
        "neo4j",
        "knowledge_sources",
        "persona_approval",
        "memory_graph",
        "qq_business_data",
        "worker_registry",
        "training_assets",
        "runtime_config",
    }
)
_SNAPSHOT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_TOP_LEVEL_KEYS = {
    "format",
    "snapshot_id",
    "secrets_included",
    "consistency",
    "domains",
}
_CONSISTENCY_KEYS = {
    "status",
    "writes_frozen",
    "fencing_epoch",
    "freeze_started_at",
    "freeze_ended_at",
}
_DOMAIN_KEYS = {
    "writer",
    "snapshot_id",
    "captured_at",
    "version",
    "sensitive_data",
    "secrets_included",
    "artifacts",
}
_ARTIFACT_KEYS = {"path", "size_bytes", "sha256"}


class BundleValidationError(ValueError):
    """Raised when a bundle cannot be proven complete and safe to stage."""


@dataclass(frozen=True)
class ValidationReport:
    snapshot_id: str
    domains_checked: int
    artifacts_checked: int


def _require_object(value: Any, description: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise BundleValidationError(f"{description} must be a JSON object")
    return value


def _require_keys(
    value: dict[str, Any], required: set[str], allowed: set[str], description: str
) -> None:
    missing = required - value.keys()
    extra = value.keys() - allowed
    if missing:
        raise BundleValidationError(f"{description} is missing required fields")
    if extra:
        raise BundleValidationError(f"{description} contains unsupported fields")


def _parse_timestamp(value: Any, description: str) -> datetime:
    if not isinstance(value, str):
        raise BundleValidationError(f"{description} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise BundleValidationError(f"{description} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise BundleValidationError(f"{description} must include a UTC offset")
    return parsed.astimezone(UTC)


def _check_private_file(path: Path, description: str) -> os.stat_result:
    try:
        info = path.lstat()
    except OSError as exc:
        raise BundleValidationError(f"{description} is unavailable") from exc
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise BundleValidationError(f"{description} must be a regular, non-symlink file")
    if info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise BundleValidationError(f"{description} must be owner-only and owned by the validator user")
    if info.st_nlink != 1:
        raise BundleValidationError(f"{description} must not have hard links")
    return info


def _load_manifest(manifest_path: Path) -> dict[str, Any]:
    _check_private_file(manifest_path, "manifest")

    def reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise BundleValidationError("manifest contains duplicate JSON keys")
            result[key] = value
        return result

    try:
        value = json.loads(
            manifest_path.read_text(encoding="utf-8"),
            object_pairs_hook=reject_duplicate_keys,
        )
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BundleValidationError("manifest is not readable UTF-8 JSON") from exc
    return _require_object(value, "manifest")


def _artifact_path(root: Path, relative: Any) -> Path:
    if not isinstance(relative, str) or not relative or "\\" in relative or "\x00" in relative:
        raise BundleValidationError("artifact path must be a non-empty POSIX relative path")
    posix_path = PurePosixPath(relative)
    parts = posix_path.parts
    if (
        posix_path.is_absolute()
        or posix_path.as_posix() != relative
        or any(part in {"", ".", ".."} for part in parts)
    ):
        raise BundleValidationError("artifact path must remain beneath the bundle root")

    current = root
    for index, part in enumerate(parts):
        current = current / part
        try:
            info = current.lstat()
        except OSError as exc:
            raise BundleValidationError("listed artifact or parent directory is missing") from exc
        if stat.S_ISLNK(info.st_mode):
            raise BundleValidationError("artifact paths must not traverse symlinks")
        if index < len(parts) - 1:
            if not stat.S_ISDIR(info.st_mode):
                raise BundleValidationError("artifact parent must be a directory")
            if info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise BundleValidationError("artifact parent directories must be owner-only")

    try:
        current.resolve(strict=True).relative_to(root.resolve(strict=True))
    except (OSError, ValueError) as exc:
        raise BundleValidationError("artifact path escapes the bundle root") from exc
    return current


def _validate_bundle_inventory(root: Path, listed_paths: set[str]) -> None:
    found_paths: set[str] = set()
    pending = [root]
    while pending:
        directory = pending.pop()
        try:
            entries = list(os.scandir(directory))
        except OSError as exc:
            raise BundleValidationError("bundle directory could not be inspected") from exc
        for entry in entries:
            path = Path(entry.path)
            relative = path.relative_to(root).as_posix()
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError as exc:
                raise BundleValidationError("bundle entry could not be inspected") from exc
            if stat.S_ISLNK(info.st_mode):
                raise BundleValidationError("bundle must not contain symlinks")
            if stat.S_ISDIR(info.st_mode):
                if info.st_uid != os.geteuid() or info.st_mode & 0o077:
                    raise BundleValidationError("bundle directories must be owner-only")
                pending.append(path)
                continue
            if not stat.S_ISREG(info.st_mode):
                raise BundleValidationError("bundle entries must be regular files or directories")
            if relative == MANIFEST_NAME:
                continue
            if relative not in listed_paths:
                raise BundleValidationError("bundle contains an unlisted file")
            _check_private_file(path, "bundle artifact")
            found_paths.add(relative)
    if found_paths != listed_paths:
        raise BundleValidationError("bundle artifact inventory does not match the manifest")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
    except OSError as exc:
        raise BundleValidationError("artifact could not be read for hashing") from exc
    return digest.hexdigest()


def validate_bundle(bundle_root: Path) -> ValidationReport:
    """Validate metadata, consistency assertions, permissions, sizes, and hashes.

    This function is deliberately read-only. It does not import, restore, or
    overwrite a database, and it never prints artifact contents.
    """
    root = bundle_root.absolute()
    try:
        root_info = root.lstat()
    except OSError as exc:
        raise BundleValidationError("bundle root is unavailable") from exc
    if stat.S_ISLNK(root_info.st_mode) or not stat.S_ISDIR(root_info.st_mode):
        raise BundleValidationError("bundle root must be a real directory")
    if root_info.st_uid != os.geteuid() or root_info.st_mode & 0o077:
        raise BundleValidationError("bundle root must be owner-only and owned by the validator user")

    manifest = _load_manifest(root / MANIFEST_NAME)
    _require_keys(manifest, _TOP_LEVEL_KEYS, _TOP_LEVEL_KEYS, "manifest")
    if manifest["format"] != MANIFEST_FORMAT:
        raise BundleValidationError("manifest format is unsupported")
    snapshot_id = manifest["snapshot_id"]
    if not isinstance(snapshot_id, str) or not _SNAPSHOT_ID.fullmatch(snapshot_id):
        raise BundleValidationError("snapshot_id has an invalid format")
    if manifest["secrets_included"] is not False:
        raise BundleValidationError("secret values must be delivered separately, never in the sync bundle")

    consistency = _require_object(manifest["consistency"], "consistency")
    _require_keys(consistency, _CONSISTENCY_KEYS, _CONSISTENCY_KEYS, "consistency")
    if consistency["status"] != "coordinated" or consistency["writes_frozen"] is not True:
        raise BundleValidationError("final sync requires a coordinated snapshot with writers frozen")
    fencing_epoch = consistency["fencing_epoch"]
    if not isinstance(fencing_epoch, str) or not _SNAPSHOT_ID.fullmatch(fencing_epoch):
        raise BundleValidationError("fencing_epoch is missing or invalid")
    freeze_start = _parse_timestamp(consistency["freeze_started_at"], "freeze_started_at")
    freeze_end = _parse_timestamp(consistency["freeze_ended_at"], "freeze_ended_at")
    if freeze_end < freeze_start:
        raise BundleValidationError("freeze window is reversed")

    domains = _require_object(manifest["domains"], "domains")
    if domains.keys() != REQUIRED_DOMAINS:
        raise BundleValidationError("manifest must describe every required data domain exactly once")

    seen_paths: set[str] = set()
    artifacts_checked = 0
    for domain_name in sorted(REQUIRED_DOMAINS):
        domain = _require_object(domains[domain_name], f"domain {domain_name}")
        _require_keys(domain, _DOMAIN_KEYS, _DOMAIN_KEYS, f"domain {domain_name}")
        for field in ("writer", "version"):
            if not isinstance(domain[field], str) or not domain[field].strip():
                raise BundleValidationError(f"domain {domain_name} requires a {field}")
        if domain["snapshot_id"] != snapshot_id:
            raise BundleValidationError(f"domain {domain_name} belongs to a different snapshot")
        if not isinstance(domain["sensitive_data"], bool):
            raise BundleValidationError(f"domain {domain_name} must classify sensitive_data")
        if domain["secrets_included"] is not False:
            raise BundleValidationError(f"domain {domain_name} includes forbidden secret values")

        captured_at = _parse_timestamp(domain["captured_at"], f"{domain_name}.captured_at")
        if not freeze_start <= captured_at <= freeze_end:
            raise BundleValidationError(f"domain {domain_name} was captured outside the frozen window")
        artifacts = domain["artifacts"]
        if not isinstance(artifacts, list) or not artifacts:
            raise BundleValidationError(f"domain {domain_name} must list at least one artifact")

        for artifact_value in artifacts:
            artifact = _require_object(artifact_value, f"artifact in {domain_name}")
            _require_keys(artifact, _ARTIFACT_KEYS, _ARTIFACT_KEYS, f"artifact in {domain_name}")
            relative_path = artifact["path"]
            if not isinstance(relative_path, str):
                raise BundleValidationError("artifact path must be a string")
            if relative_path in seen_paths:
                raise BundleValidationError("an artifact may belong to only one data domain")
            seen_paths.add(relative_path)
            path = _artifact_path(root, relative_path)
            info = _check_private_file(path, f"artifact in {domain_name}")

            expected_size = artifact["size_bytes"]
            if isinstance(expected_size, bool) or not isinstance(expected_size, int) or expected_size < 0:
                raise BundleValidationError("artifact size_bytes must be a non-negative integer")
            if info.st_size != expected_size:
                raise BundleValidationError(f"artifact size does not match for domain {domain_name}")
            expected_hash = artifact["sha256"]
            if not isinstance(expected_hash, str) or not _SHA256.fullmatch(expected_hash):
                raise BundleValidationError("artifact sha256 must be lowercase hexadecimal")
            if _sha256_file(path) != expected_hash:
                raise BundleValidationError(f"artifact SHA-256 does not match for domain {domain_name}")
            artifacts_checked += 1

    _validate_bundle_inventory(root, seen_paths)

    return ValidationReport(
        snapshot_id=snapshot_id,
        domains_checked=len(REQUIRED_DOMAINS),
        artifacts_checked=artifacts_checked,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle_root", type=Path, help="owner-only directory containing the final sync bundle")
    arguments = parser.parse_args(argv)
    try:
        report = validate_bundle(arguments.bundle_root)
    except BundleValidationError as exc:
        print(f"FINAL_SYNC_PREFLIGHT=BLOCKED reason={exc}", file=sys.stderr)
        return 1
    print(
        "FINAL_SYNC_PREFLIGHT=PASS "
        f"snapshot_id={report.snapshot_id} "
        f"domains={report.domains_checked} "
        f"artifacts={report.artifacts_checked}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
