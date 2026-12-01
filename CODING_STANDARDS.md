# Coding standard

Rules for humans and agents working in this repo. Each rule is derived from what the history
already does, so following it should rarely feel new. `AGENTS.md` holds project knowledge
(traps, provenance, checks); this file holds the conventions for how we write and hand over changes.

Keywords: **must** is required, **should** is the default unless there is a reason, **may** is optional.

## 1. Commit messages

Conventional Commits, one concern per commit.

```
<type>: <subject>

<body, optional>

Co-Authored-By: <agent trailer, see below>
```

- **Types:** `feat`, `fix`, `docs`, `refactor`, `perf`, `chore`, `test`, `style`.
  (`perf` and `style` are already in use; `test` is allowed although there is no suite yet.)
- **No scope.** The history never uses `feat(ui):`. Do not add one.
- **Subject:** imperative, lowercase, no trailing period, at most 72 characters
  (`feat: reset a dataspace to its scenario`). Describe the behaviour a user or reader gains,
  not the files touched.
- **Body:** only when the *why* is not obvious from the subject (cause, measurement, trade-off).
  Wrap at 72. Do not restate the diff.
- **Trailer:** a commit written by an agent ends with one of two accepted forms, the
  agent's own default:
  - `Co-Authored-By: <model> <noreply@anthropic.com>` (Claude, as in the history)
  - `Co-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>` (GitHub Copilot)

  Human commits have no trailer.
- **One concern per commit.** Split mixed changes. Docs that describe a feature go in their own
  `docs:` commit at the end of the branch, as the history does.
- **Merges:** merge through a pull request with a merge commit (GitHub's default,
  `Merge pull request #<n> from <owner>/<branch>`), so the branch stays visible as a unit.
  Before PRs existed, local `Merge branch '<branch>'` commits were used. Do not squash, and do
  not rewrite history already pushed.
- **Do not** use free-form subjects such as `Update README.md`.

Good: `fix: keep a deleted dataspace deleted during startup`
Bad: `fixed stuff in server.js`, `feat(backend): Add Endpoint.`

## 2. Branch names

```
[<issue>-]<type>/<short-kebab-description>
```

The issue number comes first so branches complete by number (`git switch 12<TAB>`).

- `<type>` is one of the commit types above; in practice `feat/`, `fix/`, `demo/`, `docs/`, `chore/`
  (`chore/github-templates`).
  `demo/` is for scenario/demo-specific work (`demo/fuse4ccam`).
- Description: two to four lowercase words, hyphen separated, naming the outcome
  (`feat/dataspace-management`, `fix/edit-keeps-distributions`).
- When the work implements an issue, prefix its number: `12-feat/metadata-validator`. Without
  an issue, omit the prefix (`feat/metadata-validator`). No issues exist on GitHub yet, so no
  branch has a prefix so far.
- Branch from `main`, keep branches short-lived, delete after merge.
- Agents must not commit directly to `main`; they work on a branch.

## 3. Issues

Issues live on GitHub, using the templates in `.github/ISSUE_TEMPLATE/` (`bug_report.md`,
`feature_request.md`, merged in #5; they set the `bug` / `enhancement` label). Those files are
the source of truth for the headings; do not duplicate them here. The older drafts in `issues/`
use the same headings and are still to be filed.

**Title:** imperative or descriptive, sentence case, no type prefix. Name the problem or the
capability, not the solution.
Good: `Catalog browse bypasses access policy`. Bad: `Bug`, `Use /api/catalog`.

**Labels:** the template sets `bug` or `enhancement`. Add `documentation` where it applies. The
repo only has GitHub's default labels; area labels (`frontend`, `backend`, `semantic`, `scenario`)
are a proposal, create them only if wanted.

**Bug report** headings: current behaviour, expected behaviour, context information (commit,
scenario and dataspace, dataspace services on/off, resources involved), steps to reproduce,
logs/screenshots, possible fixes.

**Feature request** headings: problem/goal, expected outcome, which users, how they will use it,
solution design, relevant documentation.

Rules for both:
- **Verify before filing.** Reproduce against the running stack and say so; include the
  `curl` or query that shows it. Check `TEST-LOG.md` first.
- **Evidence over assertion.** Quote output, name files and endpoints. An agent must be able to
  act on the issue without asking.
- **Say where it belongs.** If the cause is upstream (validator, a third-party profile), file it
  there and link it; do not describe it as a bug here.
- One problem per issue.

## 4. Pull requests

- **Title:** same form as a commit subject (`chore: add the semantic treehouse issue templates`,
  #5). Do not accept GitHub's branch-derived default (`Feat/pliades uc4 scenario`, #1 to #4).
- **Description must not be empty.** #1 to #4 have none; #5 is the model: a `### Summary`
  saying what changes and why, plus what takes effect when.
- **Size:** one concern per PR, the same unit as a branch.
- **Description:** (extends the `### Summary` of #5 with verification, which #5 lacked)

```
### What and why
One or two sentences: the behaviour that changes and the reason.

Closes #<issue>

### How it was verified
Commands run and what they showed, e.g. curl against the running stack, plus
`cd frontend && npx eslint src` (59 problems is the baseline; do not add to it) and
`cd frontend && npx vite build`.

### Notes for the reviewer
Trade-offs, known traps touched (see AGENTS.md), anything intentionally left out.
```

- **Before opening:** the checks in `AGENTS.md` section 6 pass; related docs (`README.md`,
  `DOCUMENTATION.md`, `AGENTS.md`) are updated in the same PR; if a defect was fixed, `TEST-LOG.md`
  reflects it.
- **Agent-authored PRs** must say so in the description and must state which verification was
  actually run versus inferred.
- Link the issue with `Closes #n` so it closes on merge.

## 5. Enforcement

- Issue templates, `config.yml` (blank issues disabled) and the PR template live in `.github/`.
  Section 4's description layout mirrors `pull_request_template.md`; change both together.
- Repo merge settings (needs admin): allow merge commits only, disable squash and rebase merging,
  keep "automatically delete head branches" on (it already is). Not yet applied; the current
  settings still allow all three merge types.
- Not adopted: commit-message linting (commitlint).

## 6. Code conventions

**Language.** Write new code, comments and identifiers in English. Much of the existing
codebase carries German comments from earlier development — leave them as they are unless
you are already rewriting that code for another reason. Do not open a translation pass
uninvited. German in demo *data* (participant tags, locations) is intentional.

**Comments.** Prefer code that does not need one. Where a comment earns its place, explain
*why*, not *what*.

**Style.** Match the surrounding file — it mixes inline styles and CSS classes; follow
whichever the file already uses. Theme via the CSS custom properties in `Components.css`;
never hardcode colours that only work in one theme.

**Verify before claiming.** This project rewards checking. Probe the running stack over HTTP
rather than inferring behaviour from source, and say plainly which you did.
