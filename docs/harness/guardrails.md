# Harness guardrails

The harness adds guardrails **on top of** the server's own (a Siebel-only scope
rule and a read-only notice in the server's instructions, and — the hard limit —
the server's tool set). Harness guardrails only **narrow**; they never widen what
the server and Siebel allow. Siebel still decides which data a person sees.

Order of checks for every chat message, before the model is called:

1. **Rate limit** — `rate_limited`
2. **Role** — `no_role`
3. **Topic filter** — `topic_blocked` / `topic_unavailable`

A stopped request is sent to the browser as an SSE `error` event with a fixed
code (the UI shows the text in the person's language), an audit row is written,
and **nothing is stored in the conversation**. During the turn, the role policy,
confirmation, round limit and result-size limit apply.

## System prompt

The model's instructions are the server's `instructions` (scope rule, read-only
notice when every exposed tool is read-only) **followed by** the harness prompt
(`mcp_siebel_harness/prompts/harness-system.md`: answer in the user's language,
use tools, never invent data, tables for lists, confirmations, no credentials,
Siebel work only). `guardrails.system_prompt_path` replaces the harness prompt
only; the server's part cannot be dropped. A prompt steers the model — it is not
a security boundary. The boundaries are the tool list and the server.

## Roles and tool policy

Roles come from the person's **access token** (`oidc.role_claim`, default
`realm_access.roles`). `guardrails.roles` maps a role to what it may use:

```json
"roles": {
  "siebel-reader": { "allow": ["read_only"], "deny": [] },
  "siebel-writer": { "allow": ["read_only", "write"], "deny": [] },
  "harness-admin": { "allow": ["read_only"], "deny": [] }
}
```

An entry is an annotation class or a tool name:

| Entry | Matches |
|---|---|
| `read_only` | tools with `readOnlyHint: true` |
| `destructive` | tools with `destructiveHint: true` |
| `write` | every other tool (changes data, not flagged destructive) |
| anything else | the tool with that name |

A tool is allowed when one of the person's **known** roles allows it and none
denies it (**deny wins**). `write` does not include destructive tools: a writer
gets those only if the policy names `destructive` or the tool. Roles the
configuration does not list are ignored; with none left the request is stopped
with `no_role`. The policy is applied **per turn** to the conversation's frozen
tool list, so a role change (new token after a refresh) takes effect at once.

**Confirmation.** Independent of roles, every tool that is not
`readOnlyHint: true` waits for the person's confirmation in the chat ("Allow" /
"Decline"; Escape declines, and "Decline" has the initial focus). A declined
tool does not run, and the model is told not to retry it. A confirmation nobody
answers counts as declined.

The admin role (`guardrails.admin_role`) opens the audit view. It is not a tool
policy and grants no Siebel access.

## Topic filter

`guardrails.topic_filter.mode`:

| Mode | Behaviour |
|---|---|
| `off` | every message goes to the model |
| `rules` | EN/DE regex lists (`guardrails/topic_rules.json`, or `rules_path`): a match on the *allowed* list wins over a match on the *blocked* list; no match is "unsure" and is **allowed** — the model's prompt declines what is not Siebel work |
| `rules+llm` | "unsure" goes to a short classification call: a fixed instruction plus the user's message only — never a token, a tool result or the conversation. Answer `ALLOWED` / `BLOCKED`. **If the classifier fails or answers unusably, the message is held back** (`topic_unavailable`) rather than let through unchecked |

The rules are a coarse net, not a classifier of intent; they are meant to be
edited per deployment.

## Limits

| Limit | Default | Behaviour |
|---|---|---|
| `requests_per_minute_per_user` | 20 | Sliding one-minute window per person, in memory; refused requests count too. |
| `max_message_chars` | 8000 | Longer messages: HTTP 413. |
| `max_tool_rounds` | 15 | A turn that reaches the limit ends with a notice. |
| `max_tool_result_chars` | 20000 | A longer result is cut, and the model is told it was truncated so it can say so. |

## Audit log

`GET /api/admin/audit` (admin role) and the page `/admin/` show two kinds of rows:

- **`tool`** — a tool call the model made: tool, a short argument summary,
  outcome (`ok`, `error`, `declined`, `refused`), duration.
- **`guardrail`** — a decision that stopped a request: `blocked`,
  `unavailable`, `limited`, `no_role`.

Filters: kind, user, tool, outcome, conversation, time range; paged. Rows older
than `audit.retention_days` (90) are deleted at startup and then at most hourly.

### Privacy notes

- **Not logged:** tokens, passwords, full tool results, the text of ordinary
  messages. Argument values are truncated (80 characters each, 500 in total) and
  anything under a secret-looking key (`password`, `secret`, `token`,
  `authorization`, `credential`, `api_key`) is replaced by `[redacted]`.
- **Logged on purpose:** the text of a message the **topic filter blocked**
  (whitespace-normalised, truncated to 160 characters). "What was refused" is the
  point of that entry, but it is user-typed text: it can contain personal data.
  Decide whether that is acceptable for your deployment (retention, who holds the
  admin role) before you enable the filter for real users. A `no_role` row lists
  the person's role names.
- Audit rows identify people by the Siebel login and the token subject. Treat the
  admin view as personal data.
- The conversation store holds the full conversations (text and tool results as
  sent to the model) per person until they delete them; only the owner can read
  a conversation.

### Operational limits

- **One worker.** The rate limiter and pending confirmations live in memory, so
  run the harness as a single uvicorn worker (the stack does). Restarting forgets
  the counters.
- **Session expiry mid-stream.** If the IdP refuses a refresh during a long turn,
  the session ends and the turn stops with an error; the person signs in again.
- **Library logging.** The HTTP client used for the MCP and IdP calls logs request
  URLs at INFO. URLs here carry no tokens, but keep log retention in mind.
