"""Launch an owned Embedding process without inheriting the controller's output pipes."""

import argparse
import subprocess
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stdout", type=Path)
    parser.add_argument("stderr", type=Path)
    parser.add_argument("module", choices=(
        "apps.local_model_worker.r12c_embedding_service",
        "scripts.windows_r12c14_embedding_tunnel",
    ))
    parser.add_argument("args", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    with options.stdout.open("wb") as out, options.stderr.open("wb") as err:
        process = subprocess.Popen(
            [sys.executable, "-u", "-m", options.module, *options.args],
            cwd=Path(__file__).resolve().parents[1], stdin=subprocess.DEVNULL,
            stdout=out, stderr=err, close_fds=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    print(process.pid)


if __name__ == "__main__":
    main()
