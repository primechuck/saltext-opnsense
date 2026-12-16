"""Offline Salt 3008 master/minion integration tests using ``pytest-salt-factories``.

Exercises the real Salt 3008 loader, ``salt.utils.resources``, master mmap resource
registry, resource grain targeting, ``opnsense.*`` execution modules, dynamic
wrappers, ``opnsense.item_present`` / ``item_absent`` states, and ``opnsense_dns.managed``
against an in-process loopback mock OPNsense MVC API server.
"""

from __future__ import annotations

from typing import Any

from tests.support.mock_opnsense import MockOPNsenseState
from tests.support.salt_harness import (
    SaltDeployment,
    extract_target_result,
    run_salt_cli,
    run_salt_target,
)


def _state_entries(state_ret: Any) -> list[dict[str, Any]]:
    assert isinstance(state_ret, dict), f"Expected state result dict, got {state_ret!r}"
    return [v for v in state_ret.values() if isinstance(v, dict)]


def test_master_resource_registry_and_grains(salt_deployment: SaltDeployment) -> None:
    """Master registers ``opnsense:fw-mock`` and caches per-resource grains."""
    listed = run_salt_cli(salt_deployment.salt_run_cli, "resource.list_grains")
    srn = f"opnsense:{salt_deployment.resource_id}"
    assert srn in listed, f"Expected {srn!r} in {listed!r}"

    grains = run_salt_cli(
        salt_deployment.salt_run_cli,
        "resource.show_grains",
        "type=opnsense",
        f"id={salt_deployment.resource_id}",
    )
    assert isinstance(grains, dict)
    assert grains.get("resource_id") == salt_deployment.resource_id
    assert grains.get("opnsense_id") == salt_deployment.resource_id
    assert grains.get("opnsense_version") == "26.7.10"
    assert grains.get("opnsense_host")


def test_resource_targeting_ping_and_execution_modules(
    salt_deployment: SaltDeployment,
    mock_opnsense: MockOPNsenseState,
) -> None:
    """``salt -C 'T@opnsense'`` dispatches test.ping, opnsense.*, and dynamic wrappers."""
    rid = salt_deployment.resource_id
    mid = salt_deployment.minion.id

    ping_data = run_salt_target(
        salt_deployment.salt_cli, "T@opnsense", "test.ping", tgt_type="compound"
    )
    assert extract_target_result(ping_data, rid, mid) is True

    opn_ping = run_salt_target(
        salt_deployment.salt_cli, f"T@opnsense:{rid}", "opnsense.ping", tgt_type="compound"
    )
    assert extract_target_result(opn_ping, rid, mid) is True

    modules = run_salt_target(
        salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "opnsense.list_api_modules",
        tgt_type="compound",
    )
    mod_list = extract_target_result(modules, rid, mid)
    assert isinstance(mod_list, list)
    assert "firewall" in mod_list
    assert "unbound" in mod_list

    doctor = run_salt_target(
        salt_deployment.salt_cli, f"T@opnsense:{rid}", "opnsense.doctor", tgt_type="compound"
    )
    doctor_res = extract_target_result(doctor, rid, mid)
    assert isinstance(doctor_res, dict)
    assert doctor_res.get("status") == "OK"
    assert doctor_res.get("resource_id") == rid

    # Exercise dynamic wrapper dispatched through resources/opnsense/modules/opnsense.py.
    search_ret = run_salt_target(
        salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "opnsense.unbound_settings_search_host_alias",
        tgt_type="compound",
    )
    search_val = extract_target_result(search_ret, rid, mid)
    assert isinstance(search_val, dict)
    assert search_val.get("rows") == []


def test_grain_targeting_and_salt_call_resource_mode(
    salt_deployment: SaltDeployment,
    mock_opnsense: MockOPNsenseState,
) -> None:
    """Grain targeting (``-G``) and local ``salt-call -r`` both reach the OPNsense resource."""
    rid = salt_deployment.resource_id
    mid = salt_deployment.minion.id

    grain_ping = run_salt_target(
        salt_deployment.salt_cli, f"opnsense_id:{rid}", "test.ping", tgt_type="grain"
    )
    assert extract_target_result(grain_ping, rid, mid) is True

    local_ret = run_salt_cli(
        salt_deployment.salt_call_cli,
        "-r",
        "--tgt",
        f"T@opnsense:{rid}",
        "--tgt-type",
        "compound",
        "test.ping",
    )
    assert extract_target_result(local_ret, rid, mid) is True


def test_firewall_alias_state_test_mode_create_idempotent_update_and_absent(
    salt_deployment: SaltDeployment,
    mock_opnsense: MockOPNsenseState,
) -> None:
    """Verify full 4-step idempotency bridge via real ``state.apply`` on ``T@opnsense``."""
    rid = salt_deployment.resource_id
    mid = salt_deployment.minion.id

    present_sls = """
fw_alias_test:
  opnsense.item_present:
    - module: firewall
    - controller: alias
    - type: item
    - match:
        name: salt_integration_hosts
    - data:
        enabled: "1"
        name: salt_integration_hosts
        type: host
        content: "192.0.2.10,192.0.2.11"
        description: "Managed by Salt 3008 integration test"
"""
    salt_deployment.write_state("fw_alias_present.sls", present_sls)

    # 1. Dry-run (test=True): must return result=None and issue ZERO writes/reconfigures.
    mock_opnsense.clear_history()
    dry_raw = run_salt_target(
        salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "fw_alias_present",
        "test=True",
        tgt_type="compound",
    )
    dry_entries = _state_entries(extract_target_result(dry_raw, rid, mid))
    assert len(dry_entries) == 1
    assert dry_entries[0]["result"] is None
    assert dry_entries[0]["changes"]
    assert mock_opnsense.reconfigure_count("firewall/alias/reconfigure") == 0
    assert not any(
        "addItem" in r.path or "setItem" in r.path for r in mock_opnsense.snapshot_requests()
    )

    # 2. First real apply: creates alias and reconfigures exactly once.
    mock_opnsense.clear_history()
    create_raw = run_salt_target(
        salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "fw_alias_present",
        tgt_type="compound",
    )
    create_entries = _state_entries(extract_target_result(create_raw, rid, mid))
    assert len(create_entries) == 1
    assert create_entries[0]["result"] is True
    assert create_entries[0]["changes"]
    assert mock_opnsense.reconfigure_count("firewall/alias/reconfigure") == 1
    assert len(mock_opnsense.aliases) == 1

    # 3. Second real apply: strictly idempotent (no changes, no writes, no reconfigure).
    mock_opnsense.clear_history()
    idem_raw = run_salt_target(
        salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "fw_alias_present",
        tgt_type="compound",
    )
    idem_entries = _state_entries(extract_target_result(idem_raw, rid, mid))
    assert len(idem_entries) == 1
    assert idem_entries[0]["result"] is True
    assert idem_entries[0]["changes"] == {}
    assert mock_opnsense.reconfigure_count("firewall/alias/reconfigure") == 0
    assert not any(
        "addItem" in r.path or "setItem" in r.path for r in mock_opnsense.snapshot_requests()
    )

    # 4. Update apply: detects content/description diff and reconfigures once.
    updated_sls = present_sls.replace(
        '"192.0.2.10,192.0.2.11"', '"192.0.2.10,192.0.2.11,192.0.2.12"'
    ).replace("Managed by Salt 3008 integration test", "Updated by Salt 3008 integration test")
    salt_deployment.write_state("fw_alias_present.sls", updated_sls)
    mock_opnsense.clear_history()
    update_raw = run_salt_target(
        salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "fw_alias_present",
        tgt_type="compound",
    )
    update_entries = _state_entries(extract_target_result(update_raw, rid, mid))
    assert len(update_entries) == 1
    assert update_entries[0]["result"] is True
    assert update_entries[0]["changes"]
    assert mock_opnsense.reconfigure_count("firewall/alias/reconfigure") == 1

    # 5. Absent apply: removes alias, reconfigures once; second run is no-op.
    absent_sls = """
fw_alias_absent:
  opnsense.item_absent:
    - module: firewall
    - controller: alias
    - type: item
    - match:
        name: salt_integration_hosts
"""
    salt_deployment.write_state("fw_alias_absent.sls", absent_sls)
    mock_opnsense.clear_history()
    del_raw = run_salt_target(
        salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "fw_alias_absent",
        tgt_type="compound",
    )
    del_entries = _state_entries(extract_target_result(del_raw, rid, mid))
    assert len(del_entries) == 1
    assert del_entries[0]["result"] is True
    assert del_entries[0]["changes"]
    assert mock_opnsense.aliases == {}
    assert mock_opnsense.reconfigure_count("firewall/alias/reconfigure") == 1

    mock_opnsense.clear_history()
    del_idem_raw = run_salt_target(
        salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "fw_alias_absent",
        tgt_type="compound",
    )
    del_idem_entries = _state_entries(extract_target_result(del_idem_raw, rid, mid))
    assert del_idem_entries[0]["result"] is True
    assert del_idem_entries[0]["changes"] == {}
    assert mock_opnsense.reconfigure_count("firewall/alias/reconfigure") == 0


def test_unbound_host_override_and_dns_managed_state_lifecycle(
    salt_deployment: SaltDeployment,
    mock_opnsense: MockOPNsenseState,
) -> None:
    """Verify ``opnsense.item_present`` + ``opnsense_dns.managed`` via Salt 3008 Resources."""
    rid = salt_deployment.resource_id
    mid = salt_deployment.minion.id

    dns_sls = """
unbound_parent_host:
  opnsense.item_present:
    - module: unbound
    - controller: settings
    - type: host_override
    - match:
        hostname: cluster
        domain: example.com
    - data:
        enabled: "1"
        hostname: cluster
        domain: example.com
        rr: A
        server: 192.0.2.50
        description: "Cluster VIP"
    - reconfigure: False

unbound_cluster_aliases:
  opnsense_dns.managed:
    - parent: cluster.example.com
    - aliases:
        example.com:
          - www
          - api
    - require:
        - opnsense: unbound_parent_host
"""
    salt_deployment.write_state("unbound_dns_test.sls", dns_sls)

    # First apply: creates parent host override + 2 aliases, reconfigures Unbound once.
    mock_opnsense.clear_history()
    first_raw = run_salt_target(
        salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "unbound_dns_test",
        tgt_type="compound",
    )
    first_entries = _state_entries(extract_target_result(first_raw, rid, mid))
    assert len(first_entries) == 2
    assert all(e["result"] is True for e in first_entries)
    assert all(e["changes"] for e in first_entries)
    assert len(mock_opnsense.host_overrides) == 1
    assert len(mock_opnsense.host_aliases) == 2
    assert mock_opnsense.reconfigure_count("unbound/service/reconfigure") == 1

    # Verify opnsense_dns.list_aliases works through the per-resource execution loader.
    listed_raw = run_salt_target(
        salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "opnsense_dns.list_aliases",
        "domain=example.com",
        tgt_type="compound",
    )
    listed = extract_target_result(listed_raw, rid, mid)
    assert isinstance(listed, dict)
    assert "www.example.com" in listed
    assert "api.example.com" in listed

    # Second apply: completely idempotent with zero additional reconfigures.
    mock_opnsense.clear_history()
    second_raw = run_salt_target(
        salt_deployment.salt_cli,
        f"T@opnsense:{rid}",
        "state.apply",
        "unbound_dns_test",
        tgt_type="compound",
    )
    second_entries = _state_entries(extract_target_result(second_raw, rid, mid))
    assert len(second_entries) == 2
    assert all(e["result"] is True for e in second_entries)
    assert all(e["changes"] == {} for e in second_entries)
    assert mock_opnsense.reconfigure_count("unbound/service/reconfigure") == 0
