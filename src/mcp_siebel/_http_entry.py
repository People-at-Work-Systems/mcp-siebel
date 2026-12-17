"""Console-script entry point for the HTTP/SSE server (``mcp-siebel-http``).

This module deliberately imports FastAPI/uvicorn **inside** ``main()``, not at
module level, so that ``import mcp_siebel._http_entry`` (and therefore
``import mcp_siebel``) never pulls in the HTTP dependencies. A base-only
install (``pip install mcp-siebel``) can run ``mcp-siebel`` (stdio) without
``fastapi``; running ``mcp-siebel-http`` without the ``[http]`` extra prints a
clear message instead of a raw traceback.
"""

from __future__ import annotations

import os


def main() -> None:
    # ``--auth-config <path>`` is an alternative to SIEBEL_AUTH_CONFIG (same
    # file, same rules); parsed before the settings load. Unknown args are left
    # alone so the flag can be combined with others later.
    import argparse

    parser = argparse.ArgumentParser(prog="mcp-siebel-http")
    parser.add_argument("--auth-config", dest="auth_config", default=None, help="Path to the auth config JSON")
    # --config names the JSON server config file (same as SIEBEL_CONFIG); env
    # vars and the flags below still override values in it.
    parser.add_argument("--config", dest="config", default=None, help="Path to the server config JSON")
    # --host/--port override SIEBEL_HTTP_HOST/SIEBEL_HTTP_PORT (same precedence
    # as --auth-config over SIEBEL_AUTH_CONFIG).
    parser.add_argument("--host", dest="host", default=None, help="Bind address (default 0.0.0.0)")
    parser.add_argument("--port", dest="port", default=None, help="Bind port (default 8201)")
    args, _unknown = parser.parse_known_args()
    if args.config:
        os.environ["SIEBEL_CONFIG"] = args.config
    if args.auth_config:
        os.environ["SIEBEL_AUTH_CONFIG"] = args.auth_config
    if args.host:
        os.environ["SIEBEL_HTTP_HOST"] = args.host
    if args.port:
        os.environ["SIEBEL_HTTP_PORT"] = args.port
    try:
        import uvicorn

        # Fail fast on an unusable auth config (with a clean message) before
        # importing the app — http_server re-loads it for wiring, but the
        # import itself would surface the error as a traceback.
        from mcp_siebel import auth_config
        from mcp_siebel.config import ConfigFileError, load_settings

        try:
            settings = load_settings()
        except ConfigFileError as e:
            raise SystemExit(f"config error: {e}") from e
        auth_config.load_auth_config(settings, transport="http")

        from mcp_siebel.http_server import app  # noqa: F401  (imports fastapi)
    except ImportError as e:
        raise SystemExit(
            "mcp-siebel-http requires the [http] extra. "
            "Install it with: pip install mcp-siebel[http]"
        ) from e
    except auth_config.AuthConfigError as e:
        raise SystemExit(f"auth config error: {e}") from e
    # uvicorn.run(app, host="0.0.0.0", port=8201)
    uvicorn.run(app, host=settings.http_host, port=settings.http_port)


if __name__ == "__main__":
    main()
