# Firewall filter apply / savepoint safety pattern

## Summary

The OPNsense `firewall` API historically offered a rollback safety timer for
filter rules, documented at `https://docs.opnsense.org/development/api/core/firewall.html`
as `filter_base/savepoint`, `apply(rollback_revision)`, `cancelRollback`,
`revert`. As of **core@17b84612 Jun 18 2026 PR #10411**, this mechanism was
**removed from core** — message: "Remove safepoint actions, no callers should be left".
A simplified `applyAction` was re-added Jun 23 2026 (#10440) that only does:

```php
return ["status" => (new Backend())->configdRun('filter reload')]
// current master on Jul 2026:
return ["status" => (new Backend())->configdRun('filter reload skip_alias')]
```

The docs page still lists the old endpoints at time of writing, but
`FilterBaseController.php` on master contains only `apply`, not `savepoint`. The bundled
registry in this repo (`src/saltext/opnsense/utils/controllers.json`) lists the actions
`filter` (and the NAT controllers) inherit from it: `apply`, `listCategories`, ... — no savepoint.

**Conclusion:** Do **not** implement automatic savepoint+apply+check in
`opnsense.reconfigured`. Keep simple explicit batch + apply. Document safety
separately.

## How the old pattern worked (historical)

From old core + docs + commit diff:

```
savepoint() -> returns {"status":"ok","revision":"1718...","retention":"..."}
  Config::save() first to freeze revision time.

administration: addRule/setRule/delRule/toggleRule (model changes only)

apply(rollback_revision) -> starts background rollback_timer with flock:
  configd action [rollback_timer] = flock /tmp/filter_rollback_timer.lock
    scripts/filter/rollback_timer.php <revision>
  Timer sleeps 60s, checks if cancel file exists, else rollback Filter component
  to revision backup and reload.

cancelRollback(revision) -> calls rollback_cancel.php, touches cancel marker,
  stops timer.

revert(revision) -> manual rollback: getBackupFilename, model->rollback(revision),
  save(), reload.

Note: rollback only touched OPNsense->Firewall->Filter subtree, not other
config (e.g. interfaces added between savepoint and revert stay).
```

Source: removed files `rollback_timer.php`, `rollback_cancel.php`, actions_filter.conf
entries `[rollback_timer]`, `[cancel_rollback]`, `Filter.php::rollback()`.

XXX comment in old controller: "// Not directly used by GUI, should be removed at some point"

## How other automation handles it

* **OPNsense GUI itself** — stopped using savepoint before removal (hence comment).
* **Ansible community** — `ansible` OPNsense modules (e.g. `ansibleguy.opnsense`,
  `browningluke/ansible-collection`) pattern: `setRule` / `addRule` then separate
  `apply` task. No savepoint in typical playdocs; safety handled by
  check-mode / `onchanges` and manual verification. Web search
  "opnsense firewall filter apply ansible savepoint" returns only official docs,
  no third-party usage — confirming niche adoption.

* **Terraform `browningluke/opnsense` & `bargonauts/xopnsense`** — resource lifecycle
  `Create/Update` calls `setRule` then `apply` via `filter reload`. No savepoint.
  Provider docs omit rollback; user responsible for not locking self out.

* **Go API `pmeier/opnsense-go-api`, `browningluke/opnsense-go`** — exposes
  `FilterBase/Apply`, `Savepoint` was present in older go client but marked
  deprecated; recent code only calls reload.

Overall: community treats firewall like other modules — *change then apply*.
Safety nice in theory, fiddly in practice (requires caller keep revision token,
must reliably call cancel within 60s even on network blip, only reverts one
component, adds extra config saves).

## Recommended Salt behavior

Keep explicit, no auto-savepoint:

* Aliases have their own apply endpoint, `firewall/alias/reconfigure`. Filter rules are applied
  with `firewall/filter/apply`. The generic state infers both automatically for the `firewall`
  module, so you only need `reconfigure:` to override or to turn it off.

* Batch filter-rule changes and apply once with `onchanges`, so a bad rule set is never applied
  piecemeal:

```yaml
allow_lan_to_app:
  opnsense.item_present:
    - module: firewall
    - controller: filter
    - type: rule
    - match: {description: "Salt: allow lan->app"}
    - data:
        action: pass
        interface: lan
        direction: in
        source_net: lan
        destination_net: "192.0.2.0/24"
        protocol: TCP
        description: "Salt: allow lan->app"
        enabled: "1"
    - reconfigure: False   # applied once below

allow_wg_to_services:
  opnsense.item_present:
    - module: firewall
    - controller: filter
    - type: rule
    - match: {description: "Salt: wg->services"}
    - data:
        action: pass
        interface: wireguard
        destination_net: "198.51.100.0/24"
        description: "Salt: wg->services"
        enabled: "1"
    - reconfigure: False

apply_filter:
  opnsense.reconfigured:
    - module: firewall
    - controller: filter
    - action: apply
    - onchanges:
      - opnsense: allow_lan_to_app
      - opnsense: allow_wg_to_services
```

* For aliases (no lockout risk), letting each state apply on its own is fine:

```yaml
svc_alias:
  opnsense.item_present:
    - module: firewall
    - controller: alias
    - type: item
    - match: {name: SERVICES}
    - data: {name: SERVICES, type: network, content: "203.0.113.0/24"}
```

## Safety recommendations without savepoint

Since rollback timer no longer exists in >=25.7/26.x:

1. **Anti-lockout**: Keep default anti-lockout rule enabled, don't manage it
   via Salt. Put restrictive rules after anti-lockout.

2. **Test mode first**: `salt T@opnsense:fw-01 state.apply opnsense.firewall test=True`

3. **Out-of-band access**: Ensure IPMI / console / separate mgmt VLAN so
   failed filter doesn't brick.

4. **Separate apply**: Use `onchanges` as above — one reload after all edits,
   easier to reason about.

5. **If on older OPNsense (<25.x) where savepoint still exists**, you can
   manually implement safety if you really want:

```yaml
# optional manual safety wrapper for old hosts — only needed if host still has endpoint
manual_savepoint:
  opnsense.call:
    - module: firewall
    - controller: filter
    - action: savepoint
    - method: POST

# ... make changes, apply with revision from previous call ...

# cancel:
# opnsense.call firewall filter cancelRollback <revision>
```

But don't bake into module — opt-in SLS if operator wants it. The generic
`opnsense.call` already supports it; no code change needed.

## Migration

* When the bundled registry (or your firewall) moves past the removal commit, any SLS
  calling `savepoint` will start failing (unknown action / 404). Replace it with plain `apply`.

* Docs page `https://docs.opnsense.org/development/api/core/firewall.html`
  still shows old table — expect upstream docs update soon.

## Decision

* No savepoint/rollback logic in the `opnsense.reconfigured` state.
* Provide this doc.
* Apply filter rules with `firewall/filter/apply`, once per batch.
* If future OPNsense re-introduces guard with different semantics (e.g. pf-safe
  with auto-rollback built into reload), reassess — but explicit remains safer
  for idempotent Salt than hidden timers.

Refs:
- Removal: opnsense/core@17b84612 #10411
- Re-add simple apply: opnsense/core@311c3c05 #10440
- Docs: firewall.rst (still lists savepoint, pending doc PR)
- Current controller: FilterBaseController.php apply => filter reload skip_alias
