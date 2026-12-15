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

## Case matrix (live acceptance, P1–P8, N1–N5)

| ID | Soll | Ist | Evidenz (bereinigt) | Status (bestanden / fehlgeschlagen / nicht ausführbar) | Kennzeichnung |
|---|---|---|---|---|---|
| P1 | Two eligible users reach Siebel over edge + client without per-user server config; no password/token in the chat | | | | |
| P2 | Same read as A and B matches each person's Siebel reference; Siebel-side proof of logins A and B | | | | |
| P3 | Concurrent interleaved sessions: no cross-access, a session id alone grants nothing | | | | |
| P4 | Onboarding of a further eligible user without code change / client registration / user list | | | | |
| P5 | Token renewal keeps the person; ended Keycloak session / disabled user is refused by Siebel while B works on | | | | |
| P6 | Responsibilities of A and B without arguments match the Siebel reference | | | | |
| P7 | `sso_header` dev regression like 0.2.2; prod start refused | | | | |
| P8 | (If the host application is used) P2/P3 over its REST calls | | | | |
| N1 | Direct `SBL_USER` request to the OAuth-configured Application Interface refused | | | | |
| N2 | Input/ID token sent directly to Siebel refused (else: risk + countermeasure documented) | | | | |
| N3 | Unmapped/locked/double-mapped account gets no data, no substitute user | | | | |
| N4 | Server's own client-credentials token opens no human session | | | | |
| N5 | Bypass attempts (no token, forged identity header, wrong audience) → 401/403, no Siebel call | | | | |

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
