"""A tiny Siebel REST mock for the local edge sandbox — dev/test only.

Never imported by src/mcp_siebel (pinned by tests/test_oauth2_registry_and_client.py).
Serves a minimal /siebel/v1.0 surface with two hard-coded users so the whole
edge path (login → verify → exchange → protected read) can be exercised
without a real Siebel:

- Employee ERM / Employee by exact login, plus its Responsibility children
- Account/Account records visible only to user A (visibility check)
- /data/describe catalogue for the schema cache
- echo of the presented bearer token's subject (inspect the introspection path)

Run:  python siebel_mock.py  (listens on :8490, http — sandbox only)
"""

from __future__ import annotations

from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, HTTPException, Request

app = FastAPI()

# One RSA keypair for minting "Siebel-issued" tokens (the mock does not do
# real introspection; it just echoes who came in).
_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)

USERS = {
    # login -> responsibilities (what each user SEES of themselves)
    "EMP_A": ["Sales Rep", "Order Taker"],
    "EMP_B": ["Service Rep"],
}

_RECORDS = {
    "user-a-sub": [{"Id": "X1", "Name": "Record-X (visible to A only)"}],
    "user-b-sub": [{"Id": "Y1", "Name": "Record-Y (visible to B only)"}],
}


def _subject_of(request: Request) -> str | None:
    """Read the presented bearer's subject.

    SECURITY NOTE: this mock does NOT verify the token signature — a real
    Siebel Application Interface introspects every token at the IdP, which is
    precisely the behaviour under test that the sandbox cannot reproduce
    locally. To stay honest, the mock refuses unsigned/symmetric tokens and
    the sandbox is dev-only; it must never be reachable outside the compose
    network. The server-side verification (EdgeTokenVerifier) is real and
    covered by the test suite.
    """
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer "):
        return None
    token = auth[7:]
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") not in {"RS256", "RS384", "RS512", "ES256", "ES384", "ES512", "PS256", "PS384", "PS512"}:
            return None
        claims: dict[str, Any] = jwt.decode(token, options={"verify_signature": False})
        return str(claims.get("sub") or "")
    except Exception:  # noqa: BLE001 — any bad token is just "no subject"
        return None


@app.get("/siebel/v1.0/data/describe")
async def describe() -> dict[str, Any]:
    return {
        "paths": {
            "/data/Account/describe": {},
            "/data/Employee ERM/describe": {},
            "/data/Employee ERM/Employee/describe": {},
        }
    }


@app.get("/siebel/v1.0/data/{bo}/{bc}")
async def query(bo: str, bc: str, request: Request, searchspec: str = "", fields: str = ""):
    subject = _subject_of(request)
    if subject is None:
        raise HTTPException(status_code=401, detail="no bearer token")
    if (bo, bc) == ("Account", "Account"):
        return {"items": _RECORDS.get(subject, [])}
    if (bo, bc) == ("Employee ERM", "Employee"):
        if "Login Name" in searchspec:
            for login in USERS:
                if f"'{login}'" in searchspec:
                    return {"items": [{"Id": f"EMP-{login}", "Login Name": login}]}
            return {"items": []}
        return {"items": [{"Id": f"EMP-{login}", "Login Name": login} for login in USERS]}
    raise HTTPException(status_code=404, detail=f"unknown {bo}/{bc}")


@app.get("/siebel/v1.0/data/{bo}/{bc}/{row_id}/{child}")
async def children(bo: str, bc: str, row_id: str, child: str, request: Request):
    subject = _subject_of(request)
    if subject is None:
        raise HTTPException(status_code=401, detail="no bearer token")
    if child == "Responsibility":
        for login, responsibilities in USERS.items():
            if row_id == f"EMP-{login}":
                return {"items": [{"Name": name} for name in responsibilities]}
        return {"items": []}
    raise HTTPException(status_code=404, detail=f"unknown child {child}")


@app.get("/siebel/v1.0/.who")
async def who(request: Request) -> dict[str, Any]:
    """Debug endpoint: which subject arrived at Siebel (for the M1 check)."""
    subject = _subject_of(request)
    if subject is None:
        raise HTTPException(status_code=401, detail="no bearer token")
    return {"subject": subject}


if __name__ == "__main__":
    import uvicorn

    print("public key (PEM):")
    pem = _KEY.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    print(pem.decode())
    uvicorn.run(app, host="0.0.0.0", port=8490)
