# `.agents/` — agent profile for this repository

Everything an AI agent needs to act as this project's dedicated maintainer, in a form that does
not depend on any one runtime. Human contributors can ignore this directory. `AGENTS.md` and
`CONTRIBUTING.md` are the rules for everyone.

| File | Role |
|---|---|
| [`agent.yaml`](agent.yaml) | Manifest: name, description, persona, contract, skills, required capabilities, hard limits |
| [`SOUL.md`](SOUL.md) | Persona and engineering instincts (system-prompt material) |
| [`../AGENTS.md`](../AGENTS.md) | The binding contract. Wins over everything here |
| [`skills/`](skills) | [Agent Skills](https://agentskills.io): one directory per skill, each with a `SKILL.md` |

Skills:

- `saltext-opnsense-maintainer`: the entry point for any change. Covers context loading, task
  routing, the work loop and the pull-request hand-back.
- `opnsense-mvc-idempotency`: states that report changes every run, writes that are not
  applied, and new MVC resources.
- `opnsense-release-bump`: regenerating the API registry for a new OPNsense release.

## Using it from a runtime

- **Claude Code** finds the skills through the `.claude/skills` symlink and `AGENTS.md` through
  the `CLAUDE.md` symlink. To use the persona, add `.agents/SOUL.md` to the session (for
  example with `@.agents/SOUL.md`).
- **Codex** reads `AGENTS.md` and `.agents/skills/` natively.
- **kagent** (`api.kagent.dev/v1alpha3`): reference each skill directory as a Git skill pinned
  to a full commit ID (`spec.template.inline.skills[].source.git` plus `path`). Use `SOUL.md`
  as the system prompt, or tell the agent in its prompt to load the
  `saltext-opnsense-maintainer` skill first.
- **Hermes, OpenCode and others**: use `SOUL.md` as the persona or system prompt, install
  the `skills/` directories as skills, and map the capabilities in `agent.yaml` to local tools.

Keep this directory runtime-neutral. Deployment-specific wiring (endpoints, credentials, model
names, MCP servers) belongs to whoever runs the agent, not here. `tools/check_public_boundary.py`
rejects private hostnames and addresses.

When you change `SOUL.md` or a skill, check that it still agrees with `AGENTS.md`. If they
disagree, `AGENTS.md` is right.
