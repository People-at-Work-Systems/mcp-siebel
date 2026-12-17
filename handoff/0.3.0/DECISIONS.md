# Release 0.3.0 — decisions

Append-only log of every decision taken during implementation that
PLAN.md did not fix (date, WP, decision, reason, alternatives).

| Date | WP | Decision | Reason | Alternatives |
|---|---|---|---|---|
| 2026-12-17 | WP0 | `fix/ci-stdio-dev-user` (`efb091b`) merged into `main` as a **local fast-forward**; nothing pushed. | PLAN.md section 3.1 left the method to the maintainer; asked, the maintainer chose the local fast-forward. The branch is a single commit directly on top of `main`, so no merge commit was needed. | Pull request (would have required pushing the branch and waiting for GitHub CI); merge commit (no advantage); pushing `main` immediately (declined — maintainer pushes when ready). |
