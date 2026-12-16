"""
State module override for opnsense resource type.

Re-exports ``saltext.opnsense.states.opnsense`` functions (and their internal
helpers) via ``salt.utils.functools.namespaced_function`` so that ``__salt__``,
``__opts__``, ``__grains__``, etc. resolve to the per-resource loader everywhere
in the module call graph.

This allows ``state.apply`` to run per-resource HighState with per-resource
``__salt__["opnsense.search"]``, ``__salt__["opnsense.reconfigure"]``, etc.
"""

from __future__ import annotations

import inspect

try:
    import salt.utils.functools

    import saltext.opnsense.states.opnsense as _src

    # Copy module-level constants/imports and rebind every function defined in
    # saltext.opnsense.states.opnsense to this module's globals() so internal
    # helpers (_search_fn, _verify_reconfigure, _auto_resolve, etc.) share the
    # per-resource __salt__ and __opts__ injected by Salt's state loader.
    for _name, _obj in list(vars(_src).items()):
        if _name.startswith("__"):
            continue
        if inspect.isfunction(_obj) and _obj.__module__ == _src.__name__:
            globals()[_name] = salt.utils.functools.namespaced_function(_obj, globals())
        elif _name not in globals():
            globals()[_name] = _obj

except Exception:
    # Fallback – if salt.utils.functools not available (unit test without salt), define minimal stubs
    def item_present(*args, **kwargs):
        return {
            "name": kwargs.get("name") or args[0] if args else "unknown",
            "result": False,
            "changes": {},
            "comment": "fallback: salt not available",
        }

    def item_absent(*args, **kwargs):
        return {
            "name": kwargs.get("name") or args[0] if args else "unknown",
            "result": False,
            "changes": {},
            "comment": "fallback: salt not available",
        }
