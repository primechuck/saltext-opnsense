---
name: opnsense-release-bump
description: Pick up a new OPNsense release in saltext-opnsense by regenerating controllers.json and models.json from opnsense/core and opnsense/plugins at a tag, reviewing API and model deltas, updating version pins in docs, and opening a human-gated pull request.
---

# OPNsense release bump

Bumping `core_ref`/`plugins_ref` changes the public API surface, so the result is always a
**human-gated** PR (`AGENTS.md` §4). Background: `tools/README.md`.

## Procedure

1. **Pick the tag.** Use a released `opnsense/core` tag (for example `26.7.10`) and the matching
   `opnsense/plugins` tag. Note the current refs from `controllers.json` `meta.core_ref` /
   `meta.plugins_ref` and the current totals (modules, controllers, actions).
2. **Regenerate both registries together** (this needs network for the shallow clones):

   ```bash
   make gen-all CORE=<tag>
   ```

   `make bump` alone refreshes only `controllers.json` and leaves `models.json` drifted, so
   don't use it on its own.
3. **Commit the regenerated JSON by itself:**
   `chore(codegen): regenerate registries at OPNsense <tag>`.
4. **Review the deltas** between the old and new registries:
   - Actions or controllers that were added or removed. A removed action can break user SLS
     files, so call it out in the changelog.
   - New controllers that have no `reconfigure` endpoint. Their writes persist on their own, so
     the state must skip the apply step for them (handled in `states/opnsense.py`; see the
     `opnsense-mvc-idempotency` skill).
   - Model field changes: new required fields, option values that were dropped, constraint
     changes, and new `relation_targets` that may need a `_RESOLVE_MAP` entry.
5. **Write an offline test for each meaningful delta**, checked against the upstream XML or PHP
   at the new tag. Commit these together with any hand-written handling:
   `feat: support OPNsense <tag> (...)`.
6. **Update the pins:** `Makefile` `CORE`, and the version or action counts in `AGENTS.md`,
   `README.md`, `CONTRIBUTING.md` and `docs/`. Search the tree for the old tag and the old
   action count.
7. **Add a changelog fragment** `changelog/<yyyymmdd>.feature.md`. Include upstream deprecation
   warnings.
8. **Run the gates:** every command in `AGENTS.md` §5, plus `nox -s codegen_drift` (network).
9. **Open the PR** with **HUMAN GATE: OPNsense core_ref/plugins_ref bump** at the top, the
   delta summary, and the gate results.

## Do not

- Hand-patch `controllers.json` or `models.json` to match a live firewall.
- Mix regenerated JSON and hand-written logic in one commit.
