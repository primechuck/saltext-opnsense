"""Inherited controller actions in the API registry.

OPNsense routes ``/api/<module>/<controller>/<action>`` by normal PHP method resolution, so a
controller answers every action of the classes it extends. ``FilterController`` (and the four NAT
controllers) get ``apply`` from the abstract ``FilterBaseController``; Kea's
``Leases4Controller``/``Leases6Controller`` get everything from the abstract ``LeasesController``.

The generator used to read each file's own ``*Action`` methods only, so the registry listed
``apply`` under the unroutable ``filterbase`` controller and the client's spec check rejected the
real endpoint ``firewall/filter/apply`` that the generic state uses for filter rules.
"""

from __future__ import annotations

import importlib.util
import pathlib
from unittest import mock

import pytest

from saltext.opnsense.utils import api_spec
from saltext.opnsense.utils.opnsense import OPNsenseClient, OPNsenseClientConfig

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _generator():
    spec = importlib.util.spec_from_file_location(
        "_tool_generate_spec", ROOT / "tools" / "generate_spec.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _php(root: pathlib.Path, module: str, name: str, body: str) -> None:
    path = root / "src/opnsense/mvc/app/controllers/OPNsense" / module / "Api" / f"{name}.php"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"<?php\nnamespace OPNsense\\{module}\\Api;\n{body}\n")


# --- generator -------------------------------------------------------------------------------


def test_generator_merges_abstract_base_actions(tmp_path):
    gen = _generator()
    _php(
        tmp_path,
        "Firewall",
        "FilterBaseController",
        "abstract class FilterBaseController extends ApiMutableModelControllerBase {\n"
        "    public function applyAction() {}\n}",
    )
    _php(
        tmp_path,
        "Firewall",
        "FilterController",
        "class FilterController extends FilterBaseController {\n"
        "    public function searchRuleAction() {}\n}",
    )
    _php(
        tmp_path,
        "Firewall",
        "NptController",
        "class NptController extends FilterBaseController\n{\n"
        "    public function searchRuleAction() {}\n}",
    )
    mods = gen.scan_controllers(tmp_path)
    assert mods["firewall"]["filter"] == ["apply", "searchRule"]
    assert mods["firewall"]["npt"] == ["apply", "searchRule"]
    assert "filterbase" not in mods["firewall"], "abstract controllers cannot be routed to"


def test_generator_subclass_without_own_actions_inherits_all(tmp_path):
    gen = _generator()
    _php(
        tmp_path,
        "Kea",
        "LeasesController",
        "abstract class LeasesController extends ApiControllerBase {\n"
        "    public function searchAction() {}\n    public function delLeaseAction($ips) {}\n}",
    )
    _php(
        tmp_path,
        "Kea",
        "Leases4Controller",
        "class Leases4Controller extends LeasesController\n{\n}",
    )
    mods = gen.scan_controllers(tmp_path)
    assert mods["kea"] == {"leases4": ["delLease", "search"]}


def test_generator_resolves_qualified_parent_across_trees(tmp_path):
    gen = _generator()
    core, plugins = tmp_path / "core", tmp_path / "plugins"
    _php(
        core,
        "Proxy",
        "ServiceController",
        "class ServiceController extends ApiMutableServiceControllerBase {\n"
        "    public function reconfigureAction() {}\n}",
    )
    _php(
        plugins,
        "ProxySSO",
        "ServiceController",
        "class ServiceController extends \\OPNsense\\Proxy\\Api\\ServiceController {\n"
        "    public function showkeytabAction() {}\n}",
    )
    core_entries = gen.collect_controllers(core)
    mods = gen.resolve_controllers(gen.collect_controllers(plugins), known=core_entries)
    assert mods["proxysso"]["service"] == ["reconfigure", "showkeytab"]


def test_generator_keeps_service_base_fallback(tmp_path):
    gen = _generator()
    _php(
        tmp_path,
        "Monit",
        "ServiceController",
        "class ServiceController extends \\OPNsense\\Base\\ApiMutableServiceControllerBase\n{\n}",
    )
    mods = gen.scan_controllers(tmp_path)
    assert mods["monit"]["service"] == sorted(gen.SERVICE_BASE_ACTIONS)


def test_generator_does_not_loop_on_self_named_parent(tmp_path):
    gen = _generator()
    _php(
        tmp_path,
        "Foo",
        "ServiceController",
        "class ServiceController extends ServiceController {\n    public function xAction() {}\n}",
    )
    assert gen.scan_controllers(tmp_path)["foo"]["service"] == ["x"]


# --- bundled registry ------------------------------------------------------------------------


@pytest.mark.parametrize("controller", ["filter", "dnat", "npt", "onetoone", "sourcenat"])
def test_registry_rule_controllers_have_apply(controller):
    assert api_spec.has_action("firewall", controller, "apply")


def test_registry_has_no_abstract_controllers():
    assert "filterbase" not in api_spec.list_controllers("firewall")
    assert "leases" not in api_spec.list_controllers("kea")
    assert api_spec.has_action("kea", "leases4", "search")
    assert api_spec.has_action("kea", "leases6", "delLease")


# --- end to end: the client accepts the endpoint the generic state uses ---------------------


def test_client_filter_apply_passes_spec_check():
    client = OPNsenseClient(
        OPNsenseClientConfig(host="fw-01.example.com", api_key="k", api_secret="s")
    )
    with mock.patch.object(client, "request", return_value={"status": "OK"}) as req:
        assert client.reconfigure("firewall", "filter", "apply") == {"status": "OK"}
    assert req.call_args.args[:4] == ("POST", "firewall", "filter", "apply")
