"""What the Siebel mock must refuse, checked from inside the compose network (stdlib only).

A real Siebel 26.x Application Interface with ``EnableAnonAccess=false``
introspects every token and trusts no identity header. The stack's mock behaves
the same; this script proves it, so a regression there cannot make the other
checks pass for the wrong reason:

* no ``Authorization`` header → 401;
* only ``SBL_USER`` / ``X-Forwarded-User`` (the headers an edge or a client
  could set) → 401, and the named user's data is not returned;
* a bearer token that is not a token → 401;
* a real user token → 200 and that user's own data.

    make eval-edge          # runs this in a container on the stack's network
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

import eval_common as common

URL = f"{common.SIEBEL_URL}/data/Account/Account?PageSize=1&uniformresponse=y"
_failed = False


def status_of(headers: dict[str, str]) -> tuple[int, str]:
    request = urllib.request.Request(URL, headers=headers)
    try:
        with urllib.request.urlopen(request, context=common.CTX, timeout=30) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def check(ok: bool, text: str) -> None:
    global _failed
    _failed |= not ok
    print(f"{'PASS' if ok else 'FAIL'}  {text}")


def main() -> int:
    print(f"Siebel mock at {common.SIEBEL_URL}")
    check(status_of({})[0] == 401, "no token → 401")
    for header in ("SBL_USER", "X-Forwarded-User", "SM_USER"):
        code, body = status_of({header: "CABLE"})
        check(code == 401 and "Cable" not in body, f"only {header}: CABLE → 401, no data")
    check(status_of({"Authorization": "Bearer not-a-token"})[0] == 401, "a bearer that is not a token → 401")
    check(status_of({"Authorization": "Bearer "})[0] == 401, "an empty bearer → 401")
    code, body = status_of({"Authorization": f"Bearer {common.user_token('ccheng')}", "SBL_USER": "CABLE"})
    owner = (json.loads(body)["items"][0]["Name"] if code == 200 else "")
    check(code == 200 and "Cheng" in owner, f"a real token as ccheng (with a spoofed SBL_USER: CABLE) → ccheng's data ({owner!r})")
    print("\nEDGE CHECKS " + ("FAILED" if _failed else "OK"))
    return 1 if _failed else 0


if __name__ == "__main__":
    sys.exit(main())
