# Self-hosted runner for the harness end-to-end test

The container end-to-end test of the harness (`.github/workflows/harness-e2e.yml`)
needs Docker, so it runs on a self-hosted runner. **This page is for a person
to carry out. Nothing in the repository registers or starts a runner, and the
runner does not exist yet** — until it does, the job stays queued; the other
harness checks (`harness.yml`: backend, frontend, UI tests) run on
GitHub-hosted runners and need nothing from this page.

## Why this needs care

A self-hosted runner executes whatever the workflow tells it to, on a machine
you own. On a public repository, anyone can open a pull request — so a
workflow that starts on a pull request would let a stranger run code on that
machine (open item O7 of the release plan). The rules below exist for that
reason; follow them exactly.

- The e2e workflow has **no `pull_request` and no `pull_request_target`
  trigger**, by design in a file of its own. It starts only on a **push to a
  branch of this repository** (people with write access; a fork's push never
  triggers a workflow here) and on **manual runs** (`workflow_dispatch`).
  Never add another trigger, and never add a job that uses this runner to
  `harness.yml` or any workflow that runs on pull requests.
- The job needs **no repository secrets.** Every secret of the test stack is
  generated inside the job (`openssl rand`) and deleted at the end.
- The job builds images from the checked-out sources and runs them — that is
  the point of the test, and the reason the machine must be disposable and
  isolated.

## The machine

- A dedicated Linux VM, for example Ubuntu 24.04 LTS on the PaW Proxmox, with
  **nothing else on it**: no other projects, no credentials, no access to
  customer networks or internal systems. Outbound access only to what the job
  needs: image registries (Docker Hub, `quay.io`), package registries (PyPI,
  npm), GitHub, the Playwright browser download.
- About 4 vCPU, 8 GB RAM and 40 GB disk are enough (Keycloak plus Postgres,
  Traefik, three small Python services, Chromium).
- Docker Engine with the compose plugin (from Docker's own apt repository).
- A dedicated unprivileged user, e.g. `gh-runner`, in the `docker` group.
  (Being in the `docker` group is root-equivalent on that VM — another reason
  for the VM to hold nothing of value.) No sudo.
- Tools the job expects on `PATH` (installed once by an administrator):
  `mkcert` (the job uses a throwaway CA via `CAROOT`), `openssl`, `curl`,
  `git`, `make`, `python3` and `base64`/`head` (standard).
- **Name resolution for `*.localhost`.** The stack's hostnames
  (`chat.localhost`, `auth.localhost`, `mcp.localhost`, `siebel.localhost`)
  must resolve to `127.0.0.1` for the job's scripts. systemd-resolved does
  this by default on Ubuntu; if yours does not, add the four names to
  `/etc/hosts` once.
- **Chromium's system libraries**, once, as an administrator:
  `sudo npx playwright install-deps chromium` (the job itself only downloads
  the browser into the runner user's home — it has no sudo).
- Ports 80 and 443 free on the VM: the stack publishes Traefik on them (they
  are bound to the VM, not to anything else).

## Registering the runner

1. In GitHub: *Settings → Actions → Runners → New self-hosted runner*, at the
   **repository** level (or in an organisation runner group restricted to this
   repository only). Not at the organisation level for all repositories.
2. Labels exactly: `self-hosted`, `linux`, `docker`, `mcp-siebel-e2e` (the
   workflow selects `runs-on: [self-hosted, linux, docker, mcp-siebel-e2e]`).
3. Run it **ephemeral**: register with `--ephemeral`, so it takes one job and
   exits, and let a systemd unit re-register a fresh one for the next job
   (the registration token comes from the GitHub API; keep that automation's
   credential on the VM readable by root only). If you cannot run it
   ephemeral, at least wipe the workspace and Docker state after every job —
   the job's last step already runs `docker compose down -v` and removes its
   `.env` and certificates, but images and build cache stay:
   `docker system prune -af --volumes` from a systemd timer after each job is
   the blunt, effective option on a dedicated VM.

## GitHub settings

- *Settings → Actions → General → Fork pull request workflows from outside
  collaborators*: **Require approval for all outside collaborators.** (The e2e
  workflow does not run for pull requests at all; this protects the
  GitHub-hosted jobs and is the baseline for any public repository.)
- Keep *Workflow permissions* at read-only (the workflow also declares
  `permissions: contents: read`).
- Do not add repository or organisation secrets for this job.
- Optionally require the `harness` checks (not `harness-e2e`) for merging;
  `harness-e2e` is informational for pushes to branches.

## What the job does

1. checks out the pushed commit (without keeping the token in the checkout);
2. generates `harness/deploy/.env` with random secrets, the scripted `llm-mock`
   and the topic filter in `rules+llm` mode;
3. `make certs` with a throwaway CA under the job's temp directory;
4. `make e2e` — builds the images, starts the stack **with the write-enabled
   tool spec** (the bundled spec disables every write tool), runs the
   Playwright `stack` project: login as `cable`, tool call and table,
   `ccheng` sees different data, reader never offered a write tool, writer
   asked before a write tool, off-topic blocked, audit view for the admin,
   sign-out;
5. `make eval-tools` — every enabled tool over MCP as each user against the
   mock read directly; `make eval-edge` — the mock refuses token-less and
   `SBL_USER`-only requests, and only ever sees exchanged tokens; `make
   eval-smoke` — the smoke subset of the English and German suites through
   the chat as every test user; the scripted external MCP client; the BFF
   login flow; a chat turn with the second user's isolation check;
6. always: uploads the compose logs and the evaluation reports as an artifact
   (7 days), then `docker compose down -v`, and removes the generated `.env`
   and the certificates.

A run takes roughly ten minutes once images are cached.

## Maintenance

- Keep the OS and Docker patched; update the runner application when GitHub
  asks (an outdated runner stops receiving jobs).
- Watch disk: images and build cache grow. Prune on a schedule if the runner
  is not ephemeral.
- Rotate nothing by hand for the job itself — its secrets live for one run.
  The runner's registration credential is the one long-lived secret: store it
  with root-only permissions and revoke it if the VM is ever suspected.
- If a job hangs, cancel it in GitHub; the always-run teardown step takes the
  stack down. On a stuck Docker Desktop style hang on a developer laptop, see
  `docs/harness/deploy-poc.md` operating notes.
- To retire the runner: remove it in the repository's runner settings, then
  delete the VM.
