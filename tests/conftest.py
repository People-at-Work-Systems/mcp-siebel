"""Suite-wide test environment: a dev user for the sso_header default, and no
leftover operator configuration leaking in from the shell.

``mcp-siebel-http`` (``tests`` import it at module level) refuses to start in
the default ``sso_header`` mode without ``SIEBEL_SSO_DEV_USER`` — the same
fail-closed rule as production. Tests that need another state (oauth2 mode
forbids the dev user) change it with ``monkeypatch``.
"""

from __future__ import annotations

import os

# A dev user so importing http_server (default sso_header mode) passes the
# startup rules. setdefault: an explicitly exported value is respected.
os.environ.setdefault("SIEBEL_SSO_DEV_USER", "DEVTEST")
# Hermetic suite: never inherit an operator's real configuration.
os.environ.pop("SIEBEL_CONFIG", None)
os.environ.pop("SIEBEL_AUTH_CONFIG", None)
