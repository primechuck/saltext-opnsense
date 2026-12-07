---
name: opnsense-mvc-idempotency
description: Diagnose and fix saltext-opnsense states that report changes on every run, writes that return 200 but are not saved or applied, and add support for an OPNsense MVC resource that needs name-to-UUID resolution or a custom reconfigure endpoint.
---

# OPNsense MVC idempotency

The contract is `AGENTS.md` §3, "The idempotency bridge". This skill is the debugging order.

## Symptom → first suspect

| Symptom | First suspect | Where |
|---|---|---|
| `changes` on every run, same values | A `get*` selection map or a `"0"`/`"1"` boolean compared without normalization | `utils/diff.py` (`diff_models`, `normalize_field_value`) |
| `changes` on every run for a relation field | Name vs UUID mismatch; the field is missing from the relation map | `states/opnsense.py::_RESOLVE_MAP`, `models.json` `relation_targets` |
| Multi-select field always differs | Ordering or comma-joining differs between GET and POST | `utils/diff.py` |
| Write "succeeds" but nothing changes | `{"result": "failed", "validations": ...}` inside a 200 response was not raised | `utils/opnsense.py` response checks |
| Saved but not live | Wrong or missing reconfigure endpoint | `_RECONFIGURE_DEFAULTS` / `_RECONFIGURE_OVERRIDES` in `states/opnsense.py` **and** `utils/common.py::RECONFIGURE_DEFAULTS` (keep both in step) |
| Reconfigure called with no change | The mutation check is missing; reconfigure must run only when `changes != {}` | the state function |
| Controller has no reconfigure endpoint (writes persist on their own) and the state fails at the apply step | The state still tries to apply | `states/opnsense.py` reconfigure handling: skip the apply step for that controller (a no-reconfigure table if one exists, otherwise add one there rather than a third endpoint table) |

## Procedure

1. **Reproduce offline.** Build the `get*`/`search*` fixture from the model shape in
   `models.json` (or from upstream model XML at the pinned `core_ref`), not from a live firewall.
   Write a unit test that runs the state twice. The second run must return `result: True` with
   empty `changes`.
2. **Assert the write path.** In the same test, check the exact `add*`/`set*` payload (model
   wrapper, flat values, comma-joined multi-selects, UUID relations). Check that reconfigure is
   called once after a change and never on a no-op.
3. **Assert test mode.** With `__opts__["test"] = True`, no write or reconfigure happens and the
   result is `None` with the projected `changes`.
4. **Fix in hand-written code only.** Use `utils/diff.py`, `utils/common.py`, the tables in
   `states/opnsense.py` or `states/dns.py`. If the registry itself is wrong, the fix belongs in
   the generator under `tools/` (see `opnsense-release-bump`), never in the JSON.
5. Run the gates in `AGENTS.md` §5.

## Do not

- Add savepoint or auto-rollback to `opnsense.reconfigured` (see `docs/FIREWALL_SAFETY.md`).
- Add a third reconfigure table.
- Read `__pillar__` directly for credentials, or log or compare whole pillar subtrees. Salt 3008
  masks them.
