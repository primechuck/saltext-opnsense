"""Unit tests for ``resources/opnsense/modules/state.py``, ``opnsense_dns.py``, and state overrides."""

from __future__ import annotations

import importlib
import sys
import types
from unittest.mock import MagicMock

import pytest

from saltext.opnsense.resources.opnsense.modules import state as res_state


def _install_fake_salt_state_modules(monkeypatch: pytest.MonkeyPatch) -> None:
    """Provide minimal ``salt.*`` stubs so tests stay isolated from earlier sys.modules mocks."""
    salt_mod = types.ModuleType("salt")
    utils_mod = types.ModuleType("salt.utils")
    state_utils_mod = types.ModuleType("salt.utils.state")
    args_mod = types.ModuleType("salt.utils.args")
    functools_mod = types.ModuleType("salt.utils.functools")
    defaults_mod = types.ModuleType("salt.defaults")
    exitcodes_mod = types.ModuleType("salt.defaults.exitcodes")

    def get_sls_opts(opts, **kwargs):
        out = dict(opts)
        out.setdefault("saltenv", kwargs.get("saltenv"))
        return out

    def check_result(ret):
        if not isinstance(ret, dict):
            return False
        return all(
            entry.get("result") is not False for entry in ret.values() if isinstance(entry, dict)
        )

    def split_input(val):
        if isinstance(val, list):
            return list(val)
        return [x.strip() for x in str(val).split(",") if x.strip()]

    def namespaced_function(function, global_dict):
        new_fn = types.FunctionType(
            function.__code__,
            global_dict,
            name=function.__name__,
            argdefs=function.__defaults__,
            closure=function.__closure__,
        )
        new_fn.__kwdefaults__ = function.__kwdefaults__
        return new_fn

    state_utils_mod.get_sls_opts = get_sls_opts
    state_utils_mod.check_result = check_result
    args_mod.split_input = split_input
    functools_mod.namespaced_function = namespaced_function
    exitcodes_mod.EX_OK = 0
    exitcodes_mod.EX_STATE_FAILURE = 2
    exitcodes_mod.EX_STATE_COMPILER_ERROR = 1

    utils_mod.state = state_utils_mod
    utils_mod.args = args_mod
    utils_mod.functools = functools_mod
    defaults_mod.exitcodes = exitcodes_mod
    salt_mod.utils = utils_mod
    salt_mod.defaults = defaults_mod

    for name, mod in {
        "salt": salt_mod,
        "salt.utils": utils_mod,
        "salt.utils.state": state_utils_mod,
        "salt.utils.args": args_mod,
        "salt.utils.functools": functools_mod,
        "salt.defaults": defaults_mod,
        "salt.defaults.exitcodes": exitcodes_mod,
    }.items():
        monkeypatch.setitem(sys.modules, name, mod)


def test_resource_state_module_virtual_and_alias() -> None:
    assert res_state.__func_alias__ == {"apply_": "apply"}
    assert not hasattr(res_state, "__virtualname__")
    assert res_state.__virtual__() is True


def test_apply_dispatches_to_sls_or_highstate(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, object, dict]] = []

    def fake_sls(mods, **kwargs):
        calls.append(("sls", mods, kwargs))
        return {"ok": True}

    def fake_highstate(**kwargs):
        calls.append(("highstate", None, kwargs))
        return {"ok": True}

    monkeypatch.setattr(res_state, "sls", fake_sls)
    monkeypatch.setattr(res_state, "highstate", fake_highstate)

    assert res_state.apply_("fw.base", test=True) == {"ok": True}
    assert res_state.apply_(test=False) == {"ok": True}
    assert calls == [
        ("sls", "fw.base", {"test": True}),
        ("highstate", None, {"test": False}),
    ]


def test_sls_runs_highstate_and_sets_retcode(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_salt_state_modules(monkeypatch)
    monkeypatch.setattr(res_state, "__opts__", {"resource_type": "opnsense"}, raising=False)
    monkeypatch.setattr(res_state, "__context__", {}, raising=False)
    monkeypatch.setattr(res_state, "__pillar__", {"resources": {}}, raising=False)
    monkeypatch.setattr(res_state, "__resource__", {"id": "fw-01"}, raising=False)

    fake_highstate = MagicMock()
    fake_highstate.__enter__.return_value = fake_highstate
    fake_highstate.render_highstate.return_value = ({"fw_alias": {}}, [])
    fake_highstate.state.call_high.return_value = {
        "opnsense_|-fw_alias_|-fw_alias_|-item_present": {
            "name": "fw_alias",
            "result": True,
            "changes": {"created": "uuid-1"},
            "comment": "ok",
        }
    }
    monkeypatch.setattr(res_state, "_make_highstate", lambda *a, **kw: fake_highstate)

    out = res_state.sls("fw_alias", test=False, exclude="skip_me")
    assert isinstance(out, dict)
    assert res_state.__context__["retcode"] == 0
    fake_highstate.push_active.assert_called_once()
    fake_highstate.pop_active.assert_called_once()
    fake_highstate.state.call_high.assert_called_once()


def test_sls_returns_compiler_errors_and_nonzero_retcode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_salt_state_modules(monkeypatch)
    monkeypatch.setattr(res_state, "__opts__", {"resource_type": "opnsense"}, raising=False)
    monkeypatch.setattr(res_state, "__context__", {}, raising=False)
    monkeypatch.setattr(res_state, "__pillar__", {}, raising=False)
    monkeypatch.setattr(res_state, "__resource__", {"id": "fw-01"}, raising=False)

    fake_highstate = MagicMock()
    fake_highstate.__enter__.return_value = fake_highstate
    fake_highstate.render_highstate.return_value = ({}, ["No matching sls found"])
    monkeypatch.setattr(res_state, "_make_highstate", lambda *a, **kw: fake_highstate)

    out = res_state.sls("missing_sls")
    assert out == ["No matching sls found"]
    assert res_state.__context__["retcode"] != 0


def test_single_rejects_malformed_function() -> None:
    with pytest.raises(ValueError, match="expected '<module>.<function>'"):
        res_state.single("not_qualified", "demo")


def test_bind_trusted_functions_prefers_minion_functions() -> None:
    class DummyState:
        def __init__(self) -> None:
            self.minion_functions = {"config.option": lambda *a, **kw: None}
            self._trusted_functions = {}

    st = DummyState()
    res_state._bind_trusted_functions(st)
    assert st._trusted_functions is st.minion_functions


def test_resource_state_override_rebinds_internal_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_salt_state_modules(monkeypatch)
    import saltext.opnsense.resources.opnsense.states.opnsense as res_opn_state

    res_opn_state = importlib.reload(res_opn_state)
    called: list[tuple[str, str, str]] = []

    def fake_reconfigure(mod: str, ctrl: str, action: str = "reconfigure") -> dict[str, str]:
        called.append((mod, ctrl, action))
        return {"status": "ok"}

    monkeypatch.setattr(
        res_opn_state,
        "__salt__",
        {"opnsense.reconfigure": fake_reconfigure, "opnsense.search": lambda *a, **kw: {}},
        raising=False,
    )
    assert res_opn_state._search_fn() is not None
    ok, msg = res_opn_state._verify_reconfigure("firewall", "alias", "reconfigure")
    assert ok is True
    assert msg == ""
    assert called == [("firewall", "alias", "reconfigure")]


def test_client_reconfigure_allows_inherited_service_actions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from saltext.opnsense.utils.opnsense import OPNsenseClient, OPNsenseClientConfig

    client = OPNsenseClient(
        OPNsenseClientConfig(host="opnsense.example.com", api_key="k", api_secret="s")
    )
    sent: list[tuple[str, str, str, str]] = []

    def fake_request(method, module, controller, action, **kwargs):
        sent.append((method, module, controller, action))
        return {"status": "ok"}

    monkeypatch.setattr(client, "request", fake_request)
    assert client.reconfigure("unbound", "service", "reconfigure") == {"status": "ok"}
    assert client.reconfigure("firewall", "filter", "apply") == {"status": "ok"}
    assert sent == [
        ("POST", "unbound", "service", "reconfigure"),
        ("POST", "firewall", "filter", "apply"),
    ]
    with pytest.raises(FileNotFoundError):
        client.reconfigure("unbound", "nonexistent_controller", "reconfigure")
    client.close()


def test_resource_dns_module_rebinds_internal_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_salt_state_modules(monkeypatch)
    import saltext.opnsense.resources.opnsense.modules.opnsense_dns as res_dns

    res_dns = importlib.reload(res_dns)

    def fake_search(mod: str, ctrl: str, typ: str, **kwargs):
        if typ == "host_override":
            return {"rows": [{"uuid": "u-parent", "hostname": "cluster", "domain": "example.com"}]}
        if typ == "host_alias":
            return {
                "rows": [
                    {
                        "uuid": "u-alias",
                        "hostname": "www",
                        "domain": "example.com",
                        "host": "u-parent",
                        "enabled": "1",
                    }
                ]
            }
        return {"rows": []}

    monkeypatch.setattr(res_dns, "__salt__", {"opnsense.search": fake_search}, raising=False)
    aliases = res_dns.list_aliases(domain="example.com")
    assert "www.example.com" in aliases
    assert aliases["www.example.com"]["parent"] == "cluster.example.com"


def test_resource_doctor_falls_back_to_firmware_info(monkeypatch: pytest.MonkeyPatch) -> None:
    import saltext.opnsense.resources.opnsense.modules.opnsense as res_mod

    def fake_call(mod, ctrl, action, *args, **kwargs):
        if action == "status":
            raise RuntimeError("offline mirror status error")
        if action == "info":
            return {"product_version": "26.7"}
        return {}

    monkeypatch.setattr(res_mod, "__resource__", {"id": "fw-01"}, raising=False)
    monkeypatch.setattr(res_mod, "__resource_funcs__", {"opnsense.call": fake_call}, raising=False)
    doc = res_mod.doctor()
    assert doc["status"] == "OK"
    assert doc["firmware_info"] == {"product_version": "26.7"}


def test_shutdown_salt_temp_logging_clears_deferred_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tests.conftest as root_conftest

    class FakeDeferredHandler:
        def __init__(self) -> None:
            self._DeferredStreamHandler__messages = ["msg1", "msg2"]
            self.closed = False

        def close(self) -> None:
            self.closed = True

    handler = FakeDeferredHandler()
    shutdown_called = False

    def fake_shutdown() -> None:
        nonlocal shutdown_called
        shutdown_called = True

    fake_impl = types.ModuleType("salt._logging.impl")
    fake_impl.get_temp_handler = lambda: handler
    fake_impl.shutdown_temp_handler = fake_shutdown
    fake_logging = types.ModuleType("salt._logging")
    fake_logging.impl = fake_impl
    monkeypatch.setitem(sys.modules, "salt._logging", fake_logging)
    monkeypatch.setitem(sys.modules, "salt._logging.impl", fake_impl)

    root_conftest._shutdown_salt_temp_logging()
    assert handler._DeferredStreamHandler__messages == []
    assert shutdown_called is True
