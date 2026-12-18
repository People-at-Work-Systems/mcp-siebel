"""The Siebel REST mock of the harness stack — test/dev only, never shipped.

Replaces ``dev/edge-sandbox/siebel_mock.py`` (removed with release 0.3.0).
Like a real Siebel 26.x Application Interface it **introspects every bearer
token** at the Keycloak example realm with the ``siebel-introspect`` client
(K4) and refuses token-less requests — ``SBL_USER`` alone grants nothing
(the behaviour of ``EnableAnonAccess=false``). Which user acts comes from
the introspected token, never from a header.

Serves per-user sample data so CABLE, CCHENG and MNASH see different
accounts, with the response shapes recorded in ``tests/fixtures/siebel_26x/``:
data query with ``searchspec``/``sortspec``/paging and the
``total-record-count`` header, describe (catalogue, component, field schema),
record read, child records, the 26.x repository field API and the LOV
business service.

Run inside the stack (``harness/deploy/compose.yaml``, service ``siebel-mock``);
never reachable from outside the compose network.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
from typing import Any

import httpx
import jwt
from fastapi import FastAPI, HTTPException, Request, Response

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("siebel-mock")

app = FastAPI()

INTROSPECTION_URL = os.environ.get(
    "INTROSPECTION_URL", "https://auth.localhost/realms/siebel-example/protocol/openid-connect/token/introspect"
)
INTROSPECT_CLIENT_ID = os.environ.get("INTROSPECT_CLIENT_ID", "siebel-introspect")
INTROSPECT_CLIENT_SECRET = os.environ.get("INTROSPECT_CLIENT_SECRET", "")
CA_BUNDLE = os.environ.get("SSL_CERT_FILE", "/certs/rootCA.pem")

# -- sample data (per-user: CABLE, CCHENG, MNASH see different accounts) -------

USERS = {
    "CABLE": {"responsibilities": ["Sales Rep", "Order Taker"], "accounts": 12, "employee_id": "1-CABLE"},
    "CCHENG": {"responsibilities": ["Service Rep"], "accounts": 3, "employee_id": "1-CCHENG"},
    "MNASH": {"responsibilities": ["Sales Rep", "Service Rep", "Manager"], "accounts": 7, "employee_id": "1-MNASH"},
}

_ACCOUNT_NAMES = {
    "CABLE": "Cable Communications",
    "CCHENG": "Cheng Industrial",
    "MNASH": "Nash Logistics",
}


def _accounts_of(login: str) -> list[dict[str, str]]:
    owner = _ACCOUNT_NAMES[login]
    return [
        {
            "Id": f"1-{login}-{i:02d}",
            "Name": f"{owner} GmbH {i:02d}",
            "Location": f"City {i:02d}",
            "Country": "USA" if i % 2 else "Germany",
            "Primary Bill To Country": "USA" if i % 2 else "Germany",
            "Revenue": str(1000 * (i + 1)),
        }
        for i in range(1, USERS[login]["accounts"] + 1)
    ]


def _contacts_of(account: dict[str, str]) -> list[dict[str, str]]:
    """Two contacts per account (child component ``Contact``)."""
    owner = account["Id"].split("-")[1].title()
    return [
        {"Id": f"{account['Id']}-C{j}", "First Name": f"Alex{j}", "Last Name": f"{owner}{j}"} for j in (1, 2)
    ]


_LOVS: dict[str, list[str]] = {
    "ACCOUNT_TYPE": ["Customer", "Prospect", "Partner"],
    "ACCOUNT_STATUS": ["Active", "Inactive"],
    "SERVICE_TYPE": ["Repair", "Installation"],
}


def _self_url(request: Request, path: str) -> str:
    base = request.url.replace(path=request.url.path, query=None)
    return f"{base}{path}"


def _decode_unverified(token: str) -> dict[str, Any]:
    """Claims of an already-introspected token (read-only convenience: the
    security decision is Keycloak's; this just exposes aud/login for the
    logs and per-user data selection)."""
    try:
        return jwt.decode(token, options={"verify_signature": False})  # noqa: S106
    except Exception:  # noqa: BLE001
        return {}


async def _acting_user(request: Request) -> str:
    """Introspect the bearer at Keycloak (K4) and return the Siebel login.

    Rejects: no bearer at all (401 — a lone SBL_USER header grants nothing,
    like EnableAnonAccess=false), and inactive/unknown tokens (401)."""
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer ") or not auth[7:].strip():
        if request.headers.get("sbl-user") or request.headers.get("x-forwarded-user"):
            log.info("reject: identity header without a bearer token")
            raise HTTPException(status_code=401, detail="anonymous access disabled: a bearer token is required")
        log.info("reject: no bearer token")
        raise HTTPException(status_code=401, detail="no bearer token")
    token = auth[7:]
    if not INTROSPECT_CLIENT_SECRET:
        log.info("reject: introspection client not configured")
        raise HTTPException(status_code=503, detail="introspection client not configured")
    async with httpx.AsyncClient(verify=CA_BUNDLE if os.path.exists(CA_BUNDLE) else True) as client:
        response = await client.post(
            INTROSPECTION_URL,
            data={"token": token},
            auth=(INTROSPECT_CLIENT_ID, INTROSPECT_CLIENT_SECRET),
        )
    if response.status_code != 200 or not response.json().get("active"):
        log.info("reject: token inactive (introspection said so)")
        raise HTTPException(status_code=401, detail="token not active")
    claims = response.json()
    decoded = _decode_unverified(token)
    login = str(claims.get("siebel_user") or decoded.get("siebel_user") or "")
    audience = decoded.get("aud") or claims.get("aud") or ""
    log.info("introspection ok: login=%s aud=%s", login, audience)
    if login not in USERS:
        log.info("reject: unknown siebel_user %r", login)
        raise HTTPException(status_code=403, detail=f"unknown Siebel login {login!r}")
    return login


# -- catalogue / describe -----------------------------------------------------


@app.get("/siebel/v1.0/data/describe")
async def describe_catalogue(request: Request, response: Response) -> dict[str, Any]:
    await _acting_user(request)
    response.headers["total-record-count"] = "2"
    return {
        "paths": {
            "/data/Account/describe": {},
            "/data/Employee ERM/describe": {},
            "/data/Account/Account/describe": {},
            "/data/Employee ERM/Employee/describe": {},
        }
    }


def _field_schema(name: str, datatype: str, readonly: bool = False) -> dict[str, str]:
    return {
        "type": "string" if datatype in ("Text", "DTYPE_TEXT") else "string",
        "x-siebel-datatype": f"DTYPE_{datatype}",
        "x-siebel-readOnly": "true" if readonly else "false",
    }


@app.get("/siebel/v1.0/data/{bo}/{bc}/describe")
async def describe_component(bo: str, bc: str, request: Request) -> dict[str, Any]:
    await _acting_user(request)
    if (bo, bc) == ("Account", "Account"):
        properties = {k: _field_schema(k, "TEXT") for k in ("Id", "Name", "Location", "Country", "Revenue")}
    elif (bo, bc) == ("Employee ERM", "Employee"):
        properties = {k: _field_schema(k, "TEXT") for k in ("Id", "Login Name", "First Name", "Last Name")}
    else:
        raise HTTPException(status_code=404, detail=f"unknown {bo}/{bc}")
    return {
        "components": {
            "schemas": {
                bc: {
                    "type": "object",
                    "required": ["Name"] if bc == "Account" else [],
                    "properties": properties,
                }
            }
        }
    }


@app.get("/siebel/v1.0/data/{bo}/describe")
async def describe_bo(bo: str, request: Request, response: Response) -> dict[str, Any]:
    """The component-listing describe (one level up from the BC describe)."""
    await _acting_user(request)
    paths = {
        "Account": {"/data/Account/Account/describe": {}},
        "Employee ERM": {"/data/Employee ERM/Employee/describe": {}},
    }
    if bo not in paths:
        raise HTTPException(status_code=404, detail=f"unknown {bo}")
    return {"paths": paths[bo]}


# -- data query ----------------------------------------------------------------


def _searchspec_matches(record: dict[str, str], searchspec: str) -> bool:
    """A naive searchspec evaluator for the shapes the tools send:
    ``[Field] = 'value'`` / ``[Field]='value'`` and AND/OR combinations."""
    if not searchspec:
        return True
    for field, value in re.findall(r"\[([^\]]+)\]\s*=\s*'([^']*)'", searchspec):
        if str(record.get(field, "")) != value:
            return False
    return True


def _sort_records(records: list[dict[str, str]], sortspec: str) -> list[dict[str, str]]:
    for field, direction in re.findall(r"\[([^\]]+)\]\s*(ASC|DESC)", sortspec or "", re.IGNORECASE):
        reverse = direction.upper() == "DESC"
        records = sorted(records, key=lambda r: str(r.get(field, "")), reverse=reverse)
    return records


@app.get("/siebel/v1.0/data/{bo}/{bc}")
async def query(bo: str, bc: str, request: Request, response: Response) -> Any:
    login = await _acting_user(request)
    if (bo, bc) == ("Account", "Account"):
        records = [dict(r) for r in _accounts_of(login)]
    elif (bo, bc) == ("Employee ERM", "Employee"):
        records = [
            {"Id": USERS[u]["employee_id"], "Login Name": u, "First Name": u.title(), "Last Name": "Sample"}
            for u in USERS
        ]
    else:
        raise HTTPException(status_code=404, detail=f"unknown {bo}/{bc}")
    params = request.query_params
    records = [r for r in records if _searchspec_matches(r, params.get("searchspec", ""))]
    records = _sort_records(records, params.get("sortspec", ""))
    total = len(records)
    page_size = int(params.get("PageSize", 20) or 20)
    start = int(params.get("StartRowNum", 0) or 0)
    page = records[start : start + page_size]
    fields = [f.strip() for f in params.get("fields", "").split(",") if f.strip()]
    if fields:
        page = [{k: v for k, v in r.items() if k in fields} for r in page]
    for r in page:
        r.setdefault("Id", "")
        r["Link"] = [{"rel": "self", "href": _self_url(request, f"/data/{bo}/{bc}/{r['Id']}"), "name": bc}]
    body: dict[str, Any] = {"items": page}
    if start + page_size < total:
        body["Link"] = [
            {
                "rel": "nextSet",
                "href": _self_url(request, f"/data/{bo}/{bc}?pagination=y&PageSize={page_size}"
                                             f"&StartRowNum={start + page_size}&uniformresponse=y"),
            }
        ]
    response.headers["total-record-count"] = str(total)
    return body


@app.put("/siebel/v1.0/data/{bo}/{bc}/{row_id}")
async def upsert_record(bo: str, bc: str, row_id: str, request: Request) -> Any:
    """Create (mcp-siebel PUTs a new record to a dummy id) for Account only.

    The write is acknowledged and logged, not stored: the per-user data other
    checks count (CABLE 12, CCHENG 3, MNASH 7) must stay deterministic across
    runs."""
    login = await _acting_user(request)
    if (bo, bc) != ("Account", "Account"):
        raise HTTPException(status_code=404, detail=f"unknown {bo}/{bc}")
    body = await request.json()
    if not isinstance(body, dict) or not body.get("Name"):
        raise HTTPException(status_code=400, detail="Name is required")
    new_id = f"1-{login}-NEW"
    log.info("write: login=%s created %s/%s Id=%s fields=%s", login, bo, bc, new_id, sorted(body))
    return {"Id": new_id, **body}


@app.get("/siebel/v1.0/data/{bo}/{bc}/{row_id}")
async def read_record(bo: str, bc: str, row_id: str, request: Request) -> Any:
    login = await _acting_user(request)
    if (bo, bc) == ("Account", "Account"):
        for record in _accounts_of(login):
            if record["Id"] == row_id:
                # Shapes as recorded from Siebel 26.x (tests/fixtures/siebel_26x): a plain
                # record read is the flat record; getChildren=ALL wraps it in "items" as
                # an *object* that also carries the child lists.
                if request.query_params.get("getChildren"):
                    return {"items": {**record, "Contact": _contacts_of(record)}}
                fields = [f.strip() for f in request.query_params.get("fields", "").split(",") if f.strip()]
                flat = {k: v for k, v in record.items() if not fields or k in fields or k == "Id"}
                return {**flat, "Link": [{"rel": "self", "href": _self_url(request, ""), "name": bc}]}
    if (bo, bc) == ("Employee ERM", "Employee"):
        for user, spec in USERS.items():
            if spec["employee_id"] == row_id:
                return {"items": [{"Id": spec["employee_id"], "Login Name": user}]}
    raise HTTPException(status_code=404, detail=f"record {row_id} not found for {bo}/{bc}")


@app.get("/siebel/v1.0/data/{bo}/{bc}/{row_id}/{child}")
async def query_children(bo: str, bc: str, row_id: str, child: str, request: Request, response: Response) -> Any:
    login = await _acting_user(request)
    if (bo, bc, child) == ("Account", "Account", "Contact"):
        for record in _accounts_of(login):
            if record["Id"] == row_id:
                contacts = _contacts_of(record)
                response.headers["total-record-count"] = str(len(contacts))
                fields = [f.strip() for f in request.query_params.get("fields", "").split(",") if f.strip()]
                items = [{k: v for k, v in c.items() if not fields or k in fields or k == "Id"} for c in contacts]
                return {"lastpage": "true", "items": items}
        raise HTTPException(status_code=404, detail=f"record {row_id} not found for {bo}/{bc}")
    if child == "Responsibility":
        for user, spec in USERS.items():
            if spec["employee_id"] == row_id:
                items = [{"Name": name} for name in spec["responsibilities"]]
                response.headers["total-record-count"] = str(len(items))
                return {"items": items}
        response.headers["total-record-count"] = "0"
        return {"items": []}
    raise HTTPException(status_code=404, detail=f"unknown child {child}")


# -- repository fields (26.x resource API, used by describe_repository) -------


@app.get("/siebel/v1.0/workspace/{ws}/Business Component/{bc}/Field")
async def repository_fields(ws: str, bc: str, request: Request) -> dict[str, Any]:
    await _acting_user(request)
    fields = {
        "Account": [
            {"Name": "Name", "Type": "DTYPE_TEXT", "Text Length": "255", "Required": "Y", "Read Only": "N",
             "Calculated": "N", "Pre Default Value": "", "Post Default Value": "", "PickList Type Value": "",
             "PickList": "", "Join": ""},
            {"Name": "Country", "Type": "DTYPE_TEXT", "Text Length": "30", "Required": "N", "Read Only": "N",
             "Calculated": "N", "Pre Default Value": "", "Post Default Value": "", "PickList Type Value": "",
             "PickList": "", "Join": ""},
        ],
        "Employee": [
            {"Name": "Login Name", "Type": "DTYPE_TEXT", "Text Length": "64", "Required": "Y", "Read Only": "N",
             "Calculated": "N", "Pre Default Value": "", "Post Default Value": "", "PickList Type Value": "",
             "PickList": "", "Join": ""},
        ],
    }
    items = fields.get(bc, [])
    return {"items": items[: int(request.query_params.get("PageSize", 100) or 100)]}


# -- LOV business service -------------------------------------------------------


@app.post("/siebel/v1.0/service/{service}/{method}")
async def call_service(service: str, method: str, request: Request) -> Any:
    await _acting_user(request)
    if (service, method) != ("EAILOVService", "GetListOfValues"):
        raise HTTPException(status_code=404, detail=f"unknown service {service}/{method}")
    body = (await request.json()) if request.headers.get("content-length", "0") not in ("", "0") else {}
    requested = [
        str(entry.get("Type", ""))
        for entry in ((body.get("body") or {}).get("ListsTopElementQuery") or {})
        .get("ListOfList Query", {})
        .get("List", [])
        or []
    ]
    lists = []
    for lov_type in requested:
        values = _LOVS.get(lov_type, [])
        lists.append(
            {
                "Type": lov_type,
                "Active": "Y",
                "Language Code": "ENU",
                "List Value": [{"Display Value": value, "Value": value} for value in values],
            }
        )
    # Shape as recorded from Siebel 26.x: the lists sit directly under the result.
    return {"ListsTopElementResult": {"IntObjectName": "List Result", "List": lists}}


# -- introspection echo (debugging; requires a valid token) -------------------


@app.get("/siebel/v1.0/.who")
async def who(request: Request) -> dict[str, Any]:
    login = await _acting_user(request)
    claims = _decode_unverified(request.headers.get("authorization", "")[7:])
    return {"login": login, "aud": claims.get("aud"), "accounts": USERS[login]["accounts"]}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8490)
