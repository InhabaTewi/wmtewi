import subprocess
from pathlib import Path

import pytest
import yaml


PROJECT_ROOT = Path(__file__).resolve().parents[1]
GIT_BASH = Path(r"C:\Program Files\Git\bin\bash.exe")


def test_production_compose_keeps_postgres_internal_and_core_localhost_only() -> None:
    compose = yaml.safe_load((PROJECT_ROOT / "deploy/docker-compose.prod.yml").read_text())
    postgres = compose["services"]["postgres"]
    core = compose["services"]["core"]

    assert "ports" not in postgres
    assert postgres["expose"] == ["5432"]
    assert core["ports"] == ["127.0.0.1:${INABA_CORE_PORT:-8000}:8000"]
    assert postgres["restart"] == core["restart"] == "unless-stopped"
    assert postgres["networks"] == core["networks"] == ["inaba_internal"]
    assert "healthcheck" in postgres and "healthcheck" in core
    assert postgres["logging"]["options"] == {"max-size": "10m", "max-file": "3"}
    assert core["logging"]["options"] == {"max-size": "10m", "max-file": "3"}


def test_core_dockerfile_is_nonroot_and_excludes_development_assets() -> None:
    dockerfile = (PROJECT_ROOT / "deploy/Dockerfile.core").read_text()
    ignored = (PROJECT_ROOT / ".dockerignore").read_text()

    assert "ARG PYTHON_BASE_IMAGE=python:3.12-slim" in dockerfile
    assert "FROM ${PYTHON_BASE_IMAGE}" in dockerfile
    assert "pip install --no-cache-dir ." in dockerfile
    assert "USER inaba" in dockerfile
    assert "--reload" not in dockerfile
    for entry in (".git", ".venv", ".env", "*.tar", "tmp", "tests"):
        assert entry in ignored


def test_production_scripts_are_shell_valid_and_never_prune_or_remove_volumes() -> None:
    if not GIT_BASH.exists():
        pytest.skip("Git Bash is required for shell syntax validation on Windows")
    scripts = [
        PROJECT_ROOT / "scripts/deploy_prod.sh",
        PROJECT_ROOT / "scripts/stop_prod.sh",
        PROJECT_ROOT / "scripts/status_prod.sh",
        PROJECT_ROOT / "scripts/upgrade_prod.sh",
        PROJECT_ROOT / "scripts/update_core_only.sh",
    ]
    for script in scripts:
        subprocess.run([GIT_BASH, "-n", script], check=True, timeout=30)
        content = script.read_text()
        assert "prune" not in content
        assert "down -v" not in content


def test_deploy_script_runs_migration_before_core_start() -> None:
    script = (PROJECT_ROOT / "scripts/deploy_prod.sh").read_text()

    assert "python -m alembic upgrade head" in script
    assert script.index("python -m alembic upgrade head") < script.index("up -d core")
    assert "/health/live" in script
    assert "/health/ready" in script
    assert "PYTHON_BASE_IMAGE" in script
    assert 'if [[ -z "${INABA_CORE_IMAGE:-}" ]]; then' in script
    assert 'echo "Using prebuilt Core image: $INABA_CORE_IMAGE"' in script
    assert 'PORT="${INABA_CORE_PORT:-$PORT}"' in script


def test_t09_22d_preflight_only_checks_staged_metadata_and_runtime_revision() -> None:
    script = (PROJECT_ROOT / "scripts" / "t09_22d_preflight.sh").read_text()

    for argument in ("--current-web-root", "--staged-web-root", "--target-commit", "--core-container"):
        assert argument in script
    assert "TARGET_BUILD_INFO=PASS" in script
    assert 'info.get("app_base") != "/tewi/"' in script
    assert 'info.get("api_base") != "/tewi"' in script
    assert "alembic current" in script
    for forbidden in ("alembic upgrade", "ln -s", "nginx", "podman run"):
        assert forbidden not in script


def test_core_only_update_never_targets_postgres_lifecycle_and_guards_its_identity() -> None:
    script = (PROJECT_ROOT / "scripts/update_core_only.sh").read_text()

    for argument in (
        "--target-container",
        "--protected-container",
        "--host-port",
        "--image",
        "--provider-mode",
        "--postgres-container",
        "--env-file",
        "--network",
        "--dry-run",
        "--apply",
    ):
        assert argument in script
    assert 'runtime="podman"' in script
    assert '"$runtime" stop "$target_container"' in script
    assert '"$runtime" rm "$target_container"' in script
    assert '"$runtime" run --detach --name "$target_container"' in script
    assert '"$runtime" port "$target_container" 8000/tcp' in script
    assert '--env "LLM_PROVIDER_MODE=$provider_mode"' in script
    assert '"127.0.0.1:${host_port}:8000"' in script
    for identity_field in ("{{.Id}}", "{{.State.Pid}}", "{{.State.StartedAt}}", "{{.Image}}", "{{range .Mounts}}"):
        assert identity_field in script
    assert "PostgreSQL container identity changed" in script
    assert ".HostIp" not in script
    assert ".HostIP" not in script
    assert ".NetworkSettings.Ports" not in script
    for forbidden in ("podman-compose", "docker compose", "alembic", "down -v", "volume rm"):
        assert forbidden not in script


def test_lifecycle_scripts_load_deployment_overrides_from_env_file() -> None:
    for filename in ("deploy_prod.sh", "status_prod.sh", "stop_prod.sh"):
        script = (PROJECT_ROOT / "scripts" / filename).read_text()
        assert "INABA_POSTGRES_DATA_DIR" in script
        assert "INABA_CORE_PORT" in script


def test_http_ingress_template_is_loopback_only_and_strips_tewi_prefix() -> None:
    template = (PROJECT_ROOT / "deploy/nginx/tewi-location.conf.template").read_text()

    assert "location = /tewi" in template
    assert "location ^~ /tewi/" in template
    assert "proxy_pass http://127.0.0.1:1515/;" in template
    assert "proxy_set_header Authorization $http_authorization;" in template
    assert "proxy_set_header Authorization \"\";" not in template
    assert "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;" in template
    assert "client_max_body_size 20m;" in template
    for directive in ("proxy_connect_timeout 10s;", "proxy_send_timeout 120s;", "proxy_read_timeout 120s;"):
        assert directive in template
    for header in ("X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy"):
        assert header in template
    assert "5432" not in template
    assert "listen 443" not in template
    assert "ssl_" not in template


def test_backup_scripts_use_logical_dump_and_isolated_restore() -> None:
    backup = (PROJECT_ROOT / "scripts/backup.sh").read_text()
    restore = (PROJECT_ROOT / "scripts/restore.sh").read_text()
    verify = (PROJECT_ROOT / "scripts/verify_backup.sh").read_text()

    assert "set -euo pipefail" in backup
    assert "pg_dump" in backup
    assert "-Fc" in backup
    assert "pg_restore" not in backup
    assert "database.dump" in backup
    assert "sources.tar.gz" in backup
    assert "checksums.sha256" in backup
    assert "POSTGRES_PASSWORD" not in backup
    assert "SERVICE_TOKEN" not in backup
    assert "rm -rf \"$BACKUP_ROOT\"/*" not in backup
    assert "--target test" in restore
    assert "pg_restore" in restore
    assert "inaba_restore_test" in restore
    assert '"$target_db" == "inaba"' in restore
    assert "vector_cosine_ops" in restore
    assert "sha256sum --check checksums.sha256" in verify
    assert 'PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"' in (
        PROJECT_ROOT / "scripts/list_backups.sh"
    ).read_text()


def test_backup_timer_template_uses_protected_environment_file() -> None:
    service = (PROJECT_ROOT / "deploy/systemd/inaba-backup.service").read_text()
    timer = (PROJECT_ROOT / "deploy/systemd/inaba-backup.timer").read_text()

    assert "EnvironmentFile=/etc/inaba/inaba.env" in service
    assert "backup.sh" in service
    assert "OnCalendar=" in timer
    assert "POSTGRES_PASSWORD" not in service