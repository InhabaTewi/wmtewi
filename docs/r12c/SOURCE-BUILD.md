# R12-C source build

This branch keeps the `main` history and adds the verified R12-C Core source,
the `20261221_0036` migration, and the Windows Worker/GTE runtime source. It
does not contain server images, database backups, model weights, identity
files, API keys, or live environment configuration.

## Core development environment

- Python 3.12 or newer
- PostgreSQL with the `vector` extension for database-backed integration runs
- A private `DATABASE_URL` supplied by the operator at runtime

Install the project and development dependencies, then run the focused suite:

```powershell
python -m pip install -e ".[dev]"
python -m pytest tests/test_r12c16_knowledge.py tests/test_r12c_embedding_service.py tests/test_r12c_embedding_supervisor.py tests/test_r12c_job_journal.py tests/test_r12c_model_service.py tests/test_r12c_supervisor.py tests/test_r12c_tunnel.py tests/test_r12c_worker_compatibility.py tests/test_embedding_provider.py tests/test_worker_capability_sync.py
```

Apply migrations only to an explicitly selected development database:

```powershell
$env:DATABASE_URL = "<private development PostgreSQL URL>"
python -m alembic upgrade head
```

## Core container

Build from the repository root with a container engine and network access for
the Python package install:

```powershell
docker build -f Containerfile -t wmtewi-r12c-dev .
```

The `.dockerignore` excludes local environments, credentials, backups, logs,
model weights, and evidence. The image does not include any database or
provider credentials; supply those through the deployment's protected runtime
configuration. `podman build` can be used in place of `docker build`.

## Windows Worker and GTE

The Worker and GTE supervisor sources are included, but their Python
environments, model files, identity tokens, and API-key files are not. Use a
separately provisioned Windows environment and a protected, locally populated
configuration based on
[`configs/r12c21-embedding-supervisor.example.json`](../../configs/r12c21-embedding-supervisor.example.json).
Never commit the populated configuration or its credential files.

The repository also retains the pre-existing opt-in training client and
supervisor code for source compatibility. Training is disabled by default;
this build and its tests do not start training or access model/dataset assets.

The GTE runtime was verified in its configured environment with Torch
`2.10.0+cu128` and Transformers `4.50.3`; these runtime packages and model
artifacts are not bundled in the Core container.
