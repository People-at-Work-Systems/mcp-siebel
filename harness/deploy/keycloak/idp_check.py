"""Check that the configured IdP answers as an OIDC provider (profile customer-idp).

Fetches ``<IDP_ISSUER>/.well-known/openid-configuration`` with the trust store
the stack's services use (``SSL_CERT_FILE``) and verifies that the document's
``issuer`` equals ``IDP_ISSUER`` and that the endpoints the stack needs are
present. Exits non-zero with a plain message otherwise — compose then does not
start the services that depend on it.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

_NEEDED = ("authorization_endpoint", "token_endpoint", "jwks_uri", "introspection_endpoint")


def main() -> int:
    issuer = os.environ.get("IDP_ISSUER", "").rstrip("/")
    if not issuer:
        print("idp-check FAILED: IDP_ISSUER is not set. The customer-idp profile needs the IdP's issuer URL")
        print("  (https://<host>/realms/<realm>) in harness/deploy/.env — see docs/harness/deploy-poc.md.")
        return 1
    url = issuer + "/.well-known/openid-configuration"
    try:
        with urllib.request.urlopen(url, timeout=10) as response:  # noqa: S310 - https URL from .env
            document = json.load(response)
    except urllib.error.URLError as exc:
        print(f"idp-check FAILED: cannot fetch {url}: {exc.reason}")
        print("  - wrong IDP_ISSUER, or the name does not resolve from inside the stack;")
        print("  - or the IdP's certificate is not trusted: append its CA chain to the file named by CA_BUNDLE_FILE.")
        return 1
    except ValueError:
        print(f"idp-check FAILED: {url} did not return JSON")
        return 1
    if document.get("issuer", "").rstrip("/") != issuer:
        print(f"idp-check FAILED: the IdP says its issuer is {document.get('issuer')!r}, but IDP_ISSUER is {issuer!r}.")
        print("  Tokens carry the IdP's own value in `iss` — IDP_ISSUER must match it exactly.")
        return 1
    missing = [key for key in _NEEDED if key not in document]
    if missing:
        print(f"idp-check FAILED: the discovery document lacks {', '.join(missing)}")
        return 1
    print(f"idp-check ok: {issuer} (token endpoint {document['token_endpoint']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
