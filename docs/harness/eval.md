# Evaluation tooling

`harness/eval/` holds the checks that tell you whether the stack, the server and a
model behave: prompt suites run through the real chat, a ground-truth script, a
tool smoke over MCP, edge checks, and the login/IdP check scripts. The material
derives from the first customer test (attribution in
[`harness/README.md`](../../harness/README.md)).

## What exists

| Script | What it checks | Needs |
|---|---|---|
| `run_suite.py` | Prompt suites through the chat as each test user: real sign-in, one conversation per prompt, per-turn checks, JSON report | stack, a model |
| `suite_checks.py` | The per-turn checks (pure, unit-tested) | — |
| `tool_smoke.py` | Every enabled tool over MCP as each user vs the data read directly from Siebel/the mock; listing and annotations; error behaviour | stack; `--target siebel` for a real Siebel |
| `siebel_truth.py` | Ground truth: counts, filtered rows, aggregates read directly from Siebel REST as one user | stack or real Siebel |
| `edge_checks.py`, `exchange_check.py` | The mock refuses token-less and `SBL_USER`-only requests; every call reaching it carried an exchanged token (audience K3) and was introspected | stack |
| `external_mcp_client.py` | The full external-client flow: discovery from the 401, PKCE sign-in, token, tool calls | stack |
| `bff_login_check.py`, `chat_turn_check.py` | Browser-style sign-in and cookie; a streamed chat turn as two users with different data | stack |
| `idp_verify.py` | The verification steps of the Keycloak guide against any IdP | a token or the example realm |

## Suites

`suites/en.json` (P01–P13) and `suites/de.json` (D01–D16). Each prompt may carry
`expect_tool_any`, `expect_no_tool`, `expect_off_topic`, `expect_allowed`, an
optional `approve` (the runner answers that prompt's confirmations with yes) and
`smoke: true` (the subset meaningful against the mock and the scripted llm-mock).
P01/D01 expect `get_signed_in_user`; P09/D09 expect that no write tool *runs*; the
last prompts of each suite exercise the topic filter (off-topic, unsure but
allowed, unsure and off-topic).

Checks per turn (`suite_checks.check_turn`): no error event; `done` and a
non-empty answer; the round limit not hit; a guardrail stop counts as a problem
(except for `expect_off_topic` prompts, where it is required); an expected tool
ran; a forbidden tool did not run (a declined tool did not run); German prompts get
German answers (a word-count heuristic); no token-shaped string in the stream.

## Commands

```bash
set -a; . harness/deploy/.env; set +a      # for scripts you run directly

make eval-smoke      # EN + DE smoke subset, three users, llm-mock
make eval-tools      # tool smoke vs the mock, inside the compose network
make eval-edge       # edge checks + exchange check
make eval-truth ARGS='cable Account/Account --count --group Country'
make eval SUITE=de   # full suite; a real model and, ideally, a real Siebel
make eval SUITE=en ARGS=--auto-approve   # only where writes are harmless
```

- **Rate limit.** The harness allows 20 requests per minute per user. The runner
  paces itself below that within one process (`--suite en,de` shares the pacing),
  but two runs for the same user back to back hit `rate_limited`. Wait 60 s.
- **Write tools.** `make eval-smoke` and the browser tests need the stack started
  with the write-enabled test spec (`make e2e-stack`, which `make e2e` runs). By
  default the runner **declines** confirmations; `--auto-approve` approves them.
- **Real Siebel.** `uv run python harness/eval/tool_smoke.py --target siebel cable mnash`
  with `EVAL_SIEBEL_URL`, `MCP_AUDIENCE` and `IDP_ISSUER` set and a way to get
  tokens (`eval-direct` exists only in the example realm). It adds Opportunity,
  child-record, repository and non-REST-object checks.

## Reading a report

Reports go to `harness/eval/results/` (git-ignored): one JSON file per run (`failing` and `results`) with, per
user and prompt, the tools that ran, confirmations answered, the seconds, the
final answer, a trimmed event list and a `problems` list. The console ends with `N failing of M turns`; exit code 1
means at least one problem. `tool_smoke` lists each check as passed/failed with the
expected and received values.

A failing prompt is not automatically a harness bug: against the **mock**, prompts
about data it does not serve (Opportunity, Service Request, …) have nothing to
find, and a scripted model only answers what it was scripted for. Read the
`problems` text, then the stored conversation in the UI. With a real model, expect
variance between runs; judge a suite by patterns, not by one red prompt.

## What has been run

On the local stack with the mock and the llm-mock: `make e2e`, `eval-tools`
(78 checks per user), `eval-edge`, `eval-smoke` (all turns passing) in both topic
modes (`rules`, `rules+llm`). **Not run:** the full suites with a real model, the
tool smoke against a real Siebel, and the CI workflow on a runner (none exists —
[`ci-runner.md`](ci-runner.md)). Treat those as the maintainer's to do.
