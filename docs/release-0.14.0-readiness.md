# prettynb 0.14.0 readiness

The selected release scope is tracked by PUB-06 #240, PUB-07 #241, CLI-03 #242,
CODE-03 #243, MODEL-01 #244, MODEL-02 #245 and REL-14 #246 in
[Project 20](https://github.com/orgs/wispsy/projects/20).

## Qualification gates

- Focused publication diagnostics, complete pagination and old-server rejection.
- Actual client/server create/delete/tombstone move/republish preserving identity,
  plus stale tokens, competing moves, rollback, namespace isolation and lost replies.
- Code-block light/dark, plain/highlighted, narrow/wide scrolling checks.
- Typed metadata safety/budgets/source positions and current-property queries,
  with read-only reference-note checks and no changes to private source.
- Complete final core regressions, protected web/schema/worker/deployment/container
  CI, strict documentation/links and executable examples.
- Wheel/source inspection, strict package metadata, dependency checks and a clean
  installed-wheel notebook/metadata/query/CLI/old-server diagnostic exercise.
- Trusted PyPI workflow success, registry/workflow artifact digest equality,
  provenance and a fresh registry-resolved installation.

Existing certifi 2026.10.18 and setuptools 84.1.0 pins meet the current upstream
advisory fixed-version floors. The GitHub alert feed still reports four older
manifest alerts despite these pins; no unrelated upgrade or alert dismissal is
included. Current owning inputs and derived locks govern the release environment.

## Recorded local checks

Focused checks passed during implementation: client planning/execution/sync;
server route/revision/recovery/ownership/schema; actual lifecycle CLI integration;
metadata/query/note state/search; code tools and eight real browser layout cases.
The reference notebook's 37 metadata sections parsed read-only, including integer
fields and type/generation queries. The local complete core suite passed 1,638 tests with two Linux-only verifier
skips. Strict documentation/link checks, six documentation checks and all 70
executable examples passed. Wheel/source inspection and strict Twine metadata
checks passed; a clean wheel installation passed notebook, metadata/query,
underscore-route, CLI and older-server diagnostics. Another 21 installed-wheel
client/server recovery checks passed. Final CI and registry results are recorded
in REL-14 after those gates finish.

## Release and deployment boundaries

Package publication is authorized for 0.14.0. Live server deployment and notebook
republishing are separate. The web app remains a repository deployment; its
packaging and future product direction are deferred to v0.15 discussion.
The release does not migrate existing live URLs automatically.
