"""Entry point: ``mcp-siebel-harness [--config FILE] [--host H] [--port P]``."""

from __future__ import annotations

import argparse
import logging
import os

import uvicorn

from .app import create_app
from .config import HarnessConfigError, load_settings, validate_for_serving
from .crypto import TokenCipherError


def main() -> None:
    parser = argparse.ArgumentParser(prog="mcp-siebel-harness", description="The mcp-siebel harness (BFF + chat UI).")
    parser.add_argument("--config", help="JSON configuration file (same as HARNESS_CONFIG)")
    parser.add_argument("--host", default="0.0.0.0")  # noqa: S104 — the container's network is the boundary
    parser.add_argument("--port", type=int, default=8300)
    args = parser.parse_args()
    if args.config:
        os.environ["HARNESS_CONFIG"] = args.config

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        settings = load_settings()
        validate_for_serving(settings)
        app = create_app(settings)
    except (HarnessConfigError, TokenCipherError, RuntimeError) as exc:
        # Fail closed at startup with the reason, not a traceback.
        raise SystemExit(f"mcp-siebel-harness: {exc}") from exc
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
