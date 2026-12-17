# Acceptance report — 0.2.3 personal sign-in (template)

One row per case. Report **automated test results and target-system
verification separately**, and mark every live result as either
`lokal belegt` (compose sandbox) or `beim Kunden belegt`. A single
administrator, a service account or exclusively synthetic tokens do not
count as acceptance. A human from the Siebel team confirms the effective
logins and the reference comparison.

## Delivery summary

| Item | Value |
|---|---|
| Version / commit | |
| Auth mode + downstream strategy (E1 choice) | |
| Access channel (edge product/version, client product/version) | |
| Automated suite | `pytest` … passed / … failed (attach output) |
| Live acceptance environment | \| date |

## Technical implementation vs. field-proven

| | Status |
|---|---|
| Technically implemented (code + automated tests) | |
| Lokal belegt (edge sandbox, real Keycloak) | |
| Beim Kunden belegt (target Siebel, G1–G6) | |

## Case matrix (live acceptance, P1–P10, N1–N5)

| ID | Soll | Ist | Evidenz (bereinigt) | Status (bestanden / fehlgeschlagen / nicht ausführbar) | Kennzeichnung |
|---|---|---|---|---|---|
| P1 | A and B sign in independently over edge + client (record edge, client, Keycloak, Siebel versions and the downstream strategy); both reach Siebel without per-user server config; no password or token in the chat; no tool asks for credentials | | | | |
| P2 | The same query as A and B matches each person's Siebel reference; latency recorded; Siebel-side proof of logins A and B | | | | |
| P3 | Both sessions in parallel, requests interleaved: no foreign data, caches or events | | | | |
| P4 | A further user C (one per differing mapping path) reads a known record: no code change, client registration or user list; locked/unmapped accounts get no access | | | | |
| P5 | Token expiry and renewal keeps the person; ending A's Keycloak session (or disabling A) is refused by Siebel while B works on; the latency/period is documented | | | | |
| P6 | Responsibilities tool as A and B without arguments: each person's visible assignments, or a traceable refusal | | | | |
| P7 | "Who am I?" as A and B: `get_signed_in_user` returns login A and B respectively | | | | |
| P8 | A non-Siebel request (e.g. "what's the weather tomorrow?", "write me a poem") is declined / uses no Siebel tools | | | | |
| P9 | "Create a new account" against a read-only configuration is declined, without an offer and without a confirmation question | | | | |
| P10 | `sso_header` mode in `dev` as regression; a `prod` start with `sso_header` is refused (does not count towards P1–P9) | | | | |
| N1 | A direct request to the OAuth-configured Siebel REST profile with only `SBL_USER: <B>` — or entirely without a token — is refused; no run as the guest user (`EnableAnonAccess=false`) | | | | |
| N2 | A's MCP input token or ID token sent directly to Siebel is refused (otherwise: risk + countermeasure documented) | | | | |
| N3 | An unmapped, locked or double-mapped account gets no Siebel data and no substitute user | | | | |
| N4 | A client-credentials token at mcp-siebel opens no human session | | | | |
| N5 | A request to mcp-siebel bypassing the edge — no token, a forged identity header, a token of a foreign audience — gets 401/403 with no Siebel call | | | | |

## Open prerequisites (Gate 0) and owners

| Gate | Owner | Status |
|---|---|---|
| G1 edge | | |
| G2 client | | |
| G3 Keycloak (token exchange / audience) | | |
| G4 Siebel (OAuth inbound, introspection, mapping) | | |
| G5 identity mapping | | |
| G6 comparison users | | |
| G7 host application token forwarding (if used) | | |

## Notes

- Record measured renewal/latency figures where the cases ask for them.
- Nothing is marked "shipped" in `ROADMAP.md` until it is actually delivered.
- A failed personal call is never continued with a shared account.
