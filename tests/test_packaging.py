"""The stdio path must not pull in the [http]-gated dependencies.

Guards the ``[http]``-extra split: ``import mcp_siebel.stdio`` (and therefore
``import mcp_siebel``) must not drag ``fastapi`` or
``prometheus_fastapi_instrumentator`` into ``sys.modules`` — those are imported
only by ``http_server.py``, which the stdio path never touches.

Note: ``uvicorn`` and ``starlette`` are NOT asserted here, even though they are
web-server deps, because the ``mcp`` SDK itself imports them at module load
(they are core deps of ``mcp``, not extras). So ``import mcp_siebel.stdio``
transitively pulls ``uvicorn``/``starlette`` via ``mcp`` regardless of the
``[http]`` extra, and that is unavoidable while ``mcp>=2.0,<3`` is a dependency.
The property this test enforces is the one that genuinely holds and that the
``[http]`` extra gates: ``fastapi`` and ``prometheus-fastapi-instrumentator``
are absent on a stdio-only import.
"""

from __future__ import annotations

import sys

# Deps that are genuinely [http]-gated (imported only by http_server.py).
# uvicorn/starlette are excluded — mcp itself imports them transitively.
_HTTP_DEPS = ("fastapi", "prometheus_fastapi_instrumentator")


def test_stdio_import_does_not_pull_http_deps() -> None:
    for mod in _HTTP_DEPS:
        sys.modules.pop(mod, None)
    import mcp_siebel.stdio  # noqa: F401

    pulled = [mod for mod in _HTTP_DEPS if mod in sys.modules]
    assert not pulled, f"stdio import pulled in [http]-gated deps: {pulled}"


def _fresh_process_modules(code: str) -> list[str]:
    """Run ``code`` in a fresh interpreter and return its ``sys.modules`` keys
    (a subprocess is the honest base-install simulation — popping modules in
    this process would corrupt the shared test session)."""
    import subprocess
    import sys

    probe = f"import sys; exec({code!r}); print(chr(10).join(sorted(sys.modules)))"
    result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)
    return result.stdout.splitlines()


def test_stdio_import_does_not_pull_oauth_modules() -> None:
    """The oauth2 modules (verification, identity, per-user token) are [http]-only
    surface: a fresh interpreter importing the stdio entry must never load
    them — stdio refuses an oauth2 auth config at startup."""
    modules = _fresh_process_modules("import mcp_siebel.stdio")
    pulled = [
        mod
        for mod in ("mcp_siebel.oauth", "mcp_siebel.identity", "mcp_siebel.http_server", "fastapi")
        if mod in modules
    ]
    assert not pulled, f"stdio import pulled in [http]-only modules: {pulled}"


def test_auth_config_is_dependency_light() -> None:
    """auth_config.py is imported by the stdio entry (to refuse oauth2 there),
    so a fresh interpreter importing it must stay free of the [http]-gated
    heavy deps (and of jwt — the verification lives in oauth.py, [http] only)."""
    modules = _fresh_process_modules("import mcp_siebel.auth_config")
    pulled = [mod for mod in ("fastapi", "prometheus_fastapi_instrumentator", "jwt") if mod in modules]
    assert not pulled, f"auth_config import pulled in heavy deps: {pulled}"


def test_prompt_files_ship_with_the_package() -> None:
    """The guardrail sections live as bundled prompt files and must be part of
    the package data (the wheel): the system prompt, the scope guardrail and
    the read-only notice."""
    from importlib.resources import files

    prompts = files("mcp_siebel") / "prompts"
    for name in ("siebel-system.md", "scope.md", "read-only.md"):
        assert prompts.joinpath(name).is_file(), f"prompts/{name} must ship with the package"
