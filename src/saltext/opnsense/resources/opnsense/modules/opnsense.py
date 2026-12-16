"""
Execution module override for opnsense resource type – API-only.

Thin delegation to connection module via __resource_funcs__.
Per Salt resources execution_modules docs: this file's location enforces the slot,
do NOT redefine __virtualname__ – filename wins.

__resource_funcs__["opnsense.call"] etc are functions defined in
resources/opnsense/__init__.py (connection module). They use
__resource__["id"] to select cached OPNsenseClient.

All other modules (bind, unbound, firewall, kea, etc) that call
__salt__["opnsense.search"] will automatically dispatch here via
per-resource merged loader.
"""

from saltext.opnsense.utils.common import strip_salt_internal_kwargs


def _strip(kw):
    return strip_salt_internal_kwargs(kw)


def call(module, controller, action, uuid=None, data=None, method=None, **kwargs):
    return __resource_funcs__["opnsense.call"](module, controller, action, uuid, data, method)  # type: ignore[name-defined]


def search(
    module,
    controller,
    type_name=None,
    search_phrase="",
    row_count=-1,
    current=1,
    sort=None,
    extra=None,
    **kwargs,
):
    _strip(kwargs)
    return __resource_funcs__["opnsense.search"](
        module, controller, type_name, search_phrase, row_count, current, sort, extra
    )  # type: ignore[name-defined]


def get(module, controller, type_name=None, uuid=None, **kwargs):
    _strip(kwargs)
    return __resource_funcs__["opnsense.get"](module, controller, type_name, uuid)  # type: ignore[name-defined]


def add(module, controller, type_name, data, **kwargs):
    _strip(kwargs)
    return __resource_funcs__["opnsense.add"](module, controller, type_name, data)  # type: ignore[name-defined]


def set_item(module, controller, type_name, uuid, data, **kwargs):
    _strip(kwargs)
    return __resource_funcs__["opnsense.set_item"](module, controller, type_name, uuid, data)  # type: ignore[name-defined]


def delete(module, controller, type_name, uuid, **kwargs):
    _strip(kwargs)
    return __resource_funcs__["opnsense.delete"](module, controller, type_name, uuid)  # type: ignore[name-defined]


def toggle(module, controller, type_name, uuid, enabled=None, **kwargs):
    _strip(kwargs)
    return __resource_funcs__["opnsense.toggle"](module, controller, type_name, uuid, enabled)  # type: ignore[name-defined]


def reconfigure(module, controller, action="reconfigure", data=None, **kwargs):
    _strip(kwargs)
    return __resource_funcs__["opnsense.reconfigure"](module, controller, action, data)  # type: ignore[name-defined]


def ping(**kwargs):
    _strip(kwargs)
    return __resource_funcs__["opnsense.ping"]()  # type: ignore[name-defined]


# Compatibility wrappers – same naming as execution module opnsense.py top-level also used
# Dynamic doc will be resolved via __resource__ path; keep alias for backward compat


def spec(**kwargs):
    _strip(kwargs)
    # spec is not per-resource – delegate to standard utils if available via __salt__ or load directly
    try:
        from saltext.opnsense.utils.api_spec import load_spec

        return load_spec()
    except Exception:
        return {}


def list_api_modules(**kwargs):
    _strip(kwargs)
    try:
        from saltext.opnsense.utils.api_spec import list_modules

        return list_modules()
    except Exception:
        return []


def list_api_controllers(module, **kwargs):
    _strip(kwargs)
    try:
        from saltext.opnsense.utils.api_spec import list_controllers

        return list_controllers(module)
    except Exception:
        return []


def list_api_actions(module, controller, **kwargs):
    _strip(kwargs)
    try:
        from saltext.opnsense.utils.api_spec import list_actions

        return list_actions(module, controller)
    except Exception:
        return []


def doctor(**kwargs):
    _strip(kwargs)
    res = {
        "spec_version": "26.7.10",
        "loaded_modules_count": len(list_api_modules()),
        "status": "UNKNOWN",
        "resource_id": __resource__["id"] if "__resource__" in globals() else "unknown",  # type: ignore[name-defined]
    }
    try:
        spec_data = spec()
        meta = spec_data.get("meta", {}) if isinstance(spec_data, dict) else {}
        if meta.get("core_ref"):
            res["spec_version"] = meta["core_ref"]
    except Exception:
        pass
    try:
        client_res = __resource_funcs__["opnsense.call"](
            "core", "firmware", "status", data={}, method="POST"
        )  # type: ignore[name-defined]
        res["status"] = "OK"
        res["firmware_status"] = client_res
        return res
    except Exception as status_exc:
        try:
            info_res = __resource_funcs__["opnsense.call"](
                "core", "firmware", "info", None, None, "GET"
            )  # type: ignore[name-defined]
            res["status"] = "OK"
            res["firmware_info"] = info_res
            return res
        except Exception:
            res["status"] = "ERROR"
            res["error"] = str(status_exc)
            return res


def _make_resource_dynamic_wrapper(mod_name, ctrl_name, action, func_name):
    def wrapper(data=None, uuid=None, search_phrase="", row_count=-1, **kwargs):
        kwargs = _strip(kwargs)
        if action.lower().startswith("search"):
            return call(
                mod_name,
                ctrl_name,
                action,
                data={"current": 1, "rowCount": row_count, "searchPhrase": search_phrase, **kwargs},
                method="POST",
            )
        if data is not None:
            return call(mod_name, ctrl_name, action, uuid=uuid, data=data, method="POST")
        return call(mod_name, ctrl_name, action, uuid=uuid, data=None, method=None)

    wrapper.__name__ = func_name
    wrapper.__doc__ = f"Auto-generated {mod_name}/{ctrl_name}/{action}. CLI: salt -C 'T@opnsense:fw-01' opnsense.{func_name}"
    return wrapper


def __getattr__(name):
    from saltext.opnsense.modules.opnsense import _build_dynamic_map

    mapping = _build_dynamic_map()
    if name in mapping:
        mod_name, ctrl_name, action = mapping[name]
        wrapper = _make_resource_dynamic_wrapper(mod_name, ctrl_name, action, name)
        globals()[name] = wrapper
        return wrapper
    raise AttributeError(f"module 'opnsense' has no attribute {name!r}")


def __dir__():
    from saltext.opnsense.modules.opnsense import _build_dynamic_map

    base = list(globals().keys())
    try:
        base.extend(_build_dynamic_map().keys())
    except Exception:
        pass
    return sorted(set(base))
