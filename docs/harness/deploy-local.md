# Running the harness stack locally

One command brings up the whole path on a laptop: Traefik, an example Keycloak
(with Postgres), mcp-siebel in `oauth2` mode, a Siebel mock, a scripted LLM mock
and the harness at `https://chat.localhost`. For a customer's own IdP, a real
Siebel or a server with a domain see [`deploy-poc.md`](deploy-poc.md).

## Prerequisites

- Docker with the compose plugin.
- [`mkcert`](https://github.com/FiloSottile/mkcert) for local certificates.
- `uv` (Python tooling) for the check scripts; Node only if you build the UI yourself.
- Ports 80 and 443 free on the host. `*.localhost` names resolve to the host on
  macOS and most Linux setups, and in current browsers.

### mkcert

| OS | Install |
|---|---|
| macOS | `brew install mkcert` |
| Linux | your package manager (`apt install mkcert` on recent Debian/Ubuntu, or the release binary from the mkcert README); NSS tools (`libnss3-tools`) are needed for Firefox/Chromium trust |
| Windows | `choco install mkcert` or `scoop install mkcert` (run in an elevated shell); run the stack from WSL2 or Docker Desktop with the repository on a Linux path |

Then, **once, in a real terminal**: `mkcert -install` (adds the local CA to the
system trust store; may ask for a password). `make certs` runs it too, but
continues without it when no terminal is available — containers use
`harness/deploy/certs/rootCA.pem` directly and only the browser warns.

The certificate carries explicit names (`chat`, `auth`, `mcp`, `siebel` `.localhost`,
`localhost`, `127.0.0.1`), not a wildcard: OpenSSL 3 refuses wildcard matches
against `*.localhost`.

### Fallbacks (open item O6)

mkcert on Windows and behind a corporate proxy can fail. Not tested here; options:

- Use WSL2 for the whole stack and install mkcert inside it; import
  `rootCA.pem` into the Windows trust store for the browser.
- Create the certificate yourself with any tool (OpenSSL, your corporate CA):
  put `localhost.pem` / `localhost-key.pem` (with the SANs above) and the CA
  certificate as `rootCA.pem` into `harness/deploy/certs/`. The stack only needs
  those three files.
- If a proxy blocks image pulls, configure Docker's proxy settings or mirror the
  images (Keycloak, Traefik, Postgres, `python:3.12-slim`).

## Start

```bash
cp harness/deploy/.env.example harness/deploy/.env   # fill in every change-me
make certs
make up
```

`HARNESS_ENCRYPTION_KEY` must be a Fernet key; `.env.example` shows the one-liner.
`make up` starts the `example-idp` profile; `make down` stops it.

Open `https://chat.localhost`. Users `cable`, `ccheng`, `mnash`, password =
`KC_SAMPLE_PASSWORD`. `cable` is a reader, `ccheng` also a writer, `mnash` also
the audit admin. Each sees different Siebel data in the mock.

## A real LLM

The default model is the scripted llm-mock (no key). For a real one, set in `.env`:

```
HARNESS_LLM_PROVIDER=openai_compat        # or anthropic
HARNESS_LLM_BASE_URL=https://api.openai.com/v1   # https://api.anthropic.com for anthropic
HARNESS_LLM_MODEL=<model id>
HARNESS_LLM_API_KEY=<key>
```

and `make up` again. The key stays in `.env` (git-ignored). Prompts and tool
results go to that provider — only do this with data you may send there.

## Checks against the running stack

```bash
make e2e                                   # browser tests (Playwright) against the stack
set -a; . harness/deploy/.env; set +a
uv run python harness/eval/external_mcp_client.py --user cable   # external MCP client flow
uv run python harness/eval/bff_login_check.py --user cable --expect-roles siebel-reader
```

More in [`eval.md`](eval.md). `make e2e` restarts the stack with a generated tool
spec that enables `create_record` so the confirmation path can be exercised; run
`make up` afterwards to return to the bundled read-only spec.

## Reset and troubleshooting

- `make down` keeps the volumes. To start from nothing, remove them with
  `docker compose -f harness/deploy/compose.yaml --profile example-idp down -v`
  (this deletes the Keycloak database and the harness's SQLite data).
- Browser certificate warning → run `mkcert -install` in a real terminal and
  restart the browser.
- `curl` against the stack: `--cacert harness/deploy/certs/rootCA.pem`.
- Sign-in loops or "invalid redirect": the harness's redirect URI is
  `https://chat.localhost/auth/callback`, exact; check `HARNESS_PUBLIC_BASE_URL`.
- `rate_limited` in eval scripts: the limit is 20 requests per minute per user;
  wait a minute between runs for the same user.
