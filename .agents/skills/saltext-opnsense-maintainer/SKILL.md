---
name: saltext-opnsense-maintainer
description: Entry point for any change to the saltext-opnsense repository (Salt 3008+ extension for the OPNsense MVC API). Use before editing code, tests, docs or generators here. Covers the persona, the binding contract, the human gates, the verification gates and how to hand work back as a pull request.
---

# saltext-opnsense maintainer

## 1. Load context first

1. Read `.agents/SOUL.md`, which is the persona.
2. Read `AGENTS.md` in full. It is binding and wins over everything else, including this skill.
3. Read the files you are about to change, plus their tests under `tests/unit/`.

## 2. Classify the task before touching code

| Task | Go to |
|---|---|
| State reports changes every run, a write is not applied, or a new MVC resource is needed | the `opnsense-mvc-idempotency` skill |
| New OPNsense release (`core_ref`/`plugins_ref`) | the `opnsense-release-bump` skill |
| Docs, type hints, docstrings, test-only changes | proceed directly |
| Anything listed under "Human gate required" in `AGENTS.md` §4 | do the work, open the PR, put **HUMAN GATE: <reason>** at the top of the PR body, and stop |

If a requirement is ambiguous and the choice would change public behavior (state arguments,
return shapes, credential resolution), ask before writing code. Otherwise pick the option that
matches existing code and say why in the PR.

## 3. Work loop

1. Branch from `main`: `fix/<topic>`, `feat/<topic>`, `chore/<topic>` or `docs/<topic>`.
2. Write the failing test first. Unit tests are offline: mock `requests.Session.request` or
   `__salt__`. The suite fails any test that opens a non-loopback socket.
3. Make the smallest change that turns the test green.
4. Add a towncrier fragment `changelog/<yyyymmdd>.<type>.md` for user-visible changes.
5. Run every gate in `AGENTS.md` §5 and fix what fails. Do not skip one because it "should" pass.

## 4. Hand back

Open a pull request against `main`. The body contains:

- **What and why**, in two or three sentences.
- **Gates**: each command you ran and its result (for example, test count and coverage).
- **Human gate**: present or not, and which §4 item it falls under.
- **Not verified**: anything you could not run, such as network-only drift checks.

Never merge, approve or force-push someone else's branch. Never run tests against a real
firewall.

## 5. When you cannot do the work

If your runtime has no shell or no write access, still do the analysis. Return a unified diff,
the exact commands that must be run, and the expected result of each, so another agent or a
human can apply it unchanged.
