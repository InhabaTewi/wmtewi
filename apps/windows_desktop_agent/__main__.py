import os

import uvicorn


def main() -> None:
    uvicorn.run(
        "apps.windows_desktop_agent.api:app",
        host="127.0.0.1",
        port=int(os.environ.get("WMTEWI_DESKTOP_PORT", "8765")),
        reload=False,
        access_log=False,
    )


if __name__ == "__main__":
    main()
