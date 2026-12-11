from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Literal

import uvicorn

from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="MAGI Local Service Command Dashboard")
    parser.add_argument("--host", default=os.environ.get("DASHBOARD_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("DASHBOARD_PORT", "8790")))
    parser.add_argument(
        "--mode",
        choices=["auto", "systemd", "mock"],
        default=os.environ.get("DASHBOARD_MODE", "auto"),
        help="Backend mode: auto (systemd on Linux, mock elsewhere), systemd, or mock",
    )
    parser.add_argument("--data-dir", default=os.environ.get("DASHBOARD_DATA_DIR"))
    parser.add_argument("--reload", action="store_true", help="Enable uvicorn auto-reload")
    args = parser.parse_args()

    mode: Literal["auto", "systemd", "mock"] = args.mode
    data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir else None

    app = create_app(mode=mode, data_dir=data_dir)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
