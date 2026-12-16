"""Live Salt 3008 master/minion integration tests against a running OPNsense VM.

Run locally with::

    make test-live           # boots QEMU OPNsense VM, runs suite, tears down VM
    make test-live-only      # runs against an already-booted `make opnsense-up` VM
"""

from __future__ import annotations

from typing import Any

from saltext.opnsense.utils.opnsense import OPNsenseClient
from tests.live.conftest import LiveCleanupTracker
from tests.support.salt_harness import (
    SaltDeployment,
    extract_target_result,
    run_salt_cli,
    run_salt_target,
)


def _state_entries(state_ret: Any) -> list[dict[str, Any]]:
    assert isinstance(state_ret, dict), f"Expected state dict, got {state_ret!r}"
    return [v for v in state_ret.values() if isinstance(v, dict)]


def _search_rows(
    client: OPNsenseClient,
    module: str,
    controller: str,
    type_name: str,
    phrase: str,
) -> list[dict[str, Any]]:
    res = client.search(module, controller, type_name, search_phrase=phrase, row_count=-1)
    return list(res.get("rows", []))


def test_live_master_resource_registry_and_grains(
    live_salt_deployment: SaltDeployment,
) -> None:
    """Master registers the live OPNsense VM resource and caches its grains."""
    rid = live_salt_deployment.resource_id
    listed = run_salt_cli(live_salt_deployment.salt_run_cli, "resource.list_grains")
    assert f"opnsense:{rid}" in listed

    grains = run_salt_cli(
        live_salt_deployment.salt_run_cli,
        "resource.show_grains",
        "type=opnsense",
        f"id={rid}",
    )
    assert isinstance(grains, dict)
    assert grains.get("resource_id") == rid
    assert grains.get("opnsense_id") == rid
    assert grains.get("opnsense_host")


def test_live_resource_execution_functions(
    live_salt_deployment: SaltDeployment,
) -> None:
    """Exercise Salt execution modules and dynamic wrappers against the live OPNsense VM."""
    rid = live_salt_deployment.resource_id
    mid = live_salt_deployment.minion.id

    ping = run_salt_target(
        live_salt_deployment.salt_cli, f"T@opnsense:{rid}", "test.ping", tgt_type="compound"
    )
    assert extract_target_result(ping, rid, mid) is True

    opn_ping = run_salt_target(
        live_salt_deployment.salt_cli, f"T@opnsense:{rid}", "opnsense.ping", tgt_type="compound"
    )
    assert extract_target_result(opn_ping, rid, mid) is True

    fw_info = run_salt_target(
        live_salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "opnsense.call",
        "core",
        "firmware",
        "info",
        "method=GET",
        tgt_type="compound",
    )
    fw_val = extract_target_result(fw_info, rid, mid)
    assert isinstance(fw_val, dict)
    assert fw_val.get("product_version")

    doctor = run_salt_target(
        live_salt_deployment.salt_cli, f"T@opnsense:{rid}", "opnsense.doctor", tgt_type="compound"
    )
    doc_val = extract_target_result(doctor, rid, mid)
    assert isinstance(doc_val, dict)
    assert doc_val.get("status") == "OK", f"opnsense.doctor failed: {doc_val!r}"

    # Dynamic wrapper via per-resource module loader
    overrides = run_salt_target(
        live_salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "opnsense.unbound_settings_search_host_override",
        tgt_type="compound",
    )
    ov_val = extract_target_result(overrides, rid, mid)
    assert isinstance(ov_val, dict)
    assert isinstance(ov_val.get("rows"), list)

    # Local minion resource targeting via salt-call -r
    local_ping = run_salt_cli(
        live_salt_deployment.salt_call_cli,
        "-r",
        "--tgt",
        f"T@opnsense:{rid}",
        "--tgt-type",
        "compound",
        "test.ping",
    )
    assert extract_target_result(local_ping, rid, mid) is True


def test_live_firewall_category_and_alias_states(
    live_salt_deployment: SaltDeployment,
    live_opnsense_client: OPNsenseClient,
    cleanup_tracker: LiveCleanupTracker,
    run_id: str,
) -> None:
    """Exercise firewall category + alias states (test=True, create, idempotent, update, absent)."""
    rid = live_salt_deployment.resource_id
    mid = live_salt_deployment.minion.id
    cat_name = f"salt_live_cat_{run_id}"
    alias_name = f"salt_live_hosts_{run_id}"

    cleanup_tracker.track_by_field("firewall", "category", "item", "name", cat_name)
    cleanup_tracker.track_by_field("firewall", "alias", "item", "name", alias_name)
    cleanup_tracker.track_reconfigure("firewall", "alias", "reconfigure")

    present_sls = f"""
live_fw_category:
  opnsense.item_present:
    - module: firewall
    - controller: category
    - type: item
    - match:
        name: {cat_name}
    - data:
        category:
          name: {cat_name}
          color: "336699"
    - reconfigure: False

live_fw_alias:
  opnsense.item_present:
    - module: firewall
    - controller: alias
    - type: item
    - match:
        name: {alias_name}
    - data:
        enabled: "1"
        name: {alias_name}
        type: host
        content: "192.0.2.10\\n192.0.2.11"
        description: "Salt live test alias {run_id}"
    - require:
        - opnsense: live_fw_category
"""
    live_salt_deployment.write_state("live_fw_present.sls", present_sls)

    # 1. test=True: reports planned changes without mutating OPNsense
    dry_raw = run_salt_target(
        live_salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "live_fw_present",
        "test=True",
        tgt_type="compound",
    )
    dry_entries = _state_entries(extract_target_result(dry_raw, rid, mid))
    assert len(dry_entries) == 2
    assert all(e["result"] is None for e in dry_entries)
    assert not any(
        r.get("name") == alias_name
        for r in _search_rows(live_opnsense_client, "firewall", "alias", "item", alias_name)
    )

    # 2. Create: succeeds with changes and persists on live OPNsense
    create_raw = run_salt_target(
        live_salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "live_fw_present",
        tgt_type="compound",
    )
    create_entries = _state_entries(extract_target_result(create_raw, rid, mid))
    assert len(create_entries) == 2
    assert all(e["result"] is True for e in create_entries), create_entries
    assert all(e["changes"] for e in create_entries), create_entries
    assert any(
        r.get("name") == alias_name
        for r in _search_rows(live_opnsense_client, "firewall", "alias", "item", alias_name)
    )

    # 3. Second apply: strictly idempotent (empty changes)
    idem_raw = run_salt_target(
        live_salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "live_fw_present",
        tgt_type="compound",
    )
    idem_entries = _state_entries(extract_target_result(idem_raw, rid, mid))
    assert len(idem_entries) == 2
    assert all(e["result"] is True for e in idem_entries), idem_entries
    assert all(e["changes"] == {} for e in idem_entries), idem_entries

    # 4. Update alias description & content
    updated_sls = present_sls.replace(
        "192.0.2.10\\n192.0.2.11", "192.0.2.10\\n192.0.2.11\\n192.0.2.12"
    ).replace(f"Salt live test alias {run_id}", f"Salt live test alias updated {run_id}")
    live_salt_deployment.write_state("live_fw_present.sls", updated_sls)
    update_raw = run_salt_target(
        live_salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "live_fw_present",
        tgt_type="compound",
    )
    update_entries = _state_entries(extract_target_result(update_raw, rid, mid))
    assert all(e["result"] is True for e in update_entries), update_entries
    assert any(e["changes"] for e in update_entries), update_entries

    # 5. Absent: removes alias & category cleanly
    absent_sls = f"""
live_fw_alias_absent:
  opnsense.item_absent:
    - module: firewall
    - controller: alias
    - type: item
    - match:
        name: {alias_name}

live_fw_category_absent:
  opnsense.item_absent:
    - module: firewall
    - controller: category
    - type: item
    - match:
        name: {cat_name}
    - reconfigure: False
    - require:
        - opnsense: live_fw_alias_absent
"""
    live_salt_deployment.write_state("live_fw_absent.sls", absent_sls)
    del_raw = run_salt_target(
        live_salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "live_fw_absent",
        tgt_type="compound",
    )
    del_entries = _state_entries(extract_target_result(del_raw, rid, mid))
    assert len(del_entries) == 2
    assert all(e["result"] is True for e in del_entries), del_entries
    assert not any(
        r.get("name") == alias_name
        for r in _search_rows(live_opnsense_client, "firewall", "alias", "item", alias_name)
    )


def test_live_unbound_host_override_and_dns_managed_states(
    live_salt_deployment: SaltDeployment,
    live_opnsense_client: OPNsenseClient,
    cleanup_tracker: LiveCleanupTracker,
    run_id: str,
) -> None:
    """Exercise Unbound host_override + ``opnsense_dns.managed`` + ``opnsense_dns.list_aliases``."""
    rid = live_salt_deployment.resource_id
    mid = live_salt_deployment.minion.id
    parent_host = f"cluster-{run_id}"
    domain = "example.com"
    alias_a = f"www-{run_id}"
    alias_b = f"api-{run_id}"

    cleanup_tracker.track_by_field("unbound", "settings", "host_override", "hostname", parent_host)
    cleanup_tracker.track_by_field("unbound", "settings", "host_alias", "hostname", alias_a)
    cleanup_tracker.track_by_field("unbound", "settings", "host_alias", "hostname", alias_b)
    cleanup_tracker.track_reconfigure("unbound", "service", "reconfigure")

    dns_sls = f"""
live_unbound_parent:
  opnsense.item_present:
    - module: unbound
    - controller: settings
    - type: host_override
    - match:
        hostname: {parent_host}
        domain: {domain}
    - data:
        enabled: "1"
        hostname: {parent_host}
        domain: {domain}
        rr: A
        server: 192.0.2.50
        description: "Salt live parent {run_id}"
    - reconfigure: False

live_unbound_aliases:
  opnsense_dns.managed:
    - parent: {parent_host}.{domain}
    - aliases:
        {domain}:
          - {alias_a}
          - {alias_b}
    - require:
        - opnsense: live_unbound_parent
"""
    live_salt_deployment.write_state("live_unbound_dns.sls", dns_sls)

    # 1. Create parent + 2 aliases
    create_raw = run_salt_target(
        live_salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "live_unbound_dns",
        tgt_type="compound",
    )
    create_entries = _state_entries(extract_target_result(create_raw, rid, mid))
    assert len(create_entries) == 2
    assert all(e["result"] is True for e in create_entries), create_entries
    assert all(e["changes"] for e in create_entries), create_entries

    # 2. Verify opnsense_dns.list_aliases execution function sees both aliases
    listed_raw = run_salt_target(
        live_salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "opnsense_dns.list_aliases",
        f"domain={domain}",
        tgt_type="compound",
    )
    listed = extract_target_result(listed_raw, rid, mid)
    assert isinstance(listed, dict)
    assert f"{alias_a}.{domain}" in listed
    assert f"{alias_b}.{domain}" in listed

    # 3. Second apply is strictly idempotent
    idem_raw = run_salt_target(
        live_salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "live_unbound_dns",
        tgt_type="compound",
    )
    idem_entries = _state_entries(extract_target_result(idem_raw, rid, mid))
    assert len(idem_entries) == 2
    assert all(e["result"] is True for e in idem_entries), idem_entries
    assert all(e["changes"] == {} for e in idem_entries), idem_entries

    # 4. Purge aliases and remove parent host override cleanly
    purge_sls = f"""
live_unbound_purge:
  opnsense_dns.managed:
    - parent: {parent_host}.{domain}
    - aliases: {{}}
    - purge:
        {domain}:
          - {alias_a}
          - {alias_b}

live_unbound_parent_absent:
  opnsense.item_absent:
    - module: unbound
    - controller: settings
    - type: host_override
    - match:
        hostname: {parent_host}
        domain: {domain}
    - require:
        - opnsense_dns: live_unbound_purge
"""
    live_salt_deployment.write_state("live_unbound_purge.sls", purge_sls)
    purge_raw = run_salt_target(
        live_salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "live_unbound_purge",
        tgt_type="compound",
    )
    purge_entries = _state_entries(extract_target_result(purge_raw, rid, mid))
    assert len(purge_entries) == 2
    assert all(e["result"] is True for e in purge_entries), purge_entries
    assert not any(
        r.get("hostname") == parent_host
        for r in _search_rows(
            live_opnsense_client, "unbound", "settings", "host_override", parent_host
        )
    )
