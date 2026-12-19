"""mcp_siebel_harness — the reference host application for mcp-siebel.

The harness is a PoC-grade backend-for-frontend (FastAPI) plus a static chat
UI: it signs people in through an OIDC provider (Keycloak by default), calls
mcp-siebel over Streamable HTTP with the signed-in person's token, and adds
guardrails on top of the server's own. It never imports ``mcp_siebel`` — the
separation is enforced by tests on both sides (see CLAUDE.md).
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("mcp-siebel-harness")
except PackageNotFoundError:  # pragma: no cover
    __version__ = "0.0.0+local"
