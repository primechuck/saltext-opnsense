"""``opnsense_dns`` execution module override for the ``opnsense`` Salt 3008+ Resource type.

Re-exports ``saltext.opnsense.modules.dns`` functions (and internal helpers) via
``salt.utils.functools.namespaced_function`` so ``__salt__["opnsense.*"]`` and
``__pillar__`` resolve through the per-resource loader everywhere in the call graph.

Filename ``opnsense_dns.py`` fixes the module slot; do NOT define ``__virtualname__``.
"""

from __future__ import annotations

import inspect

from saltext.opnsense.utils.common import is_salt_version_ok


def __virtual__() -> bool | tuple[bool, str]:
    return is_salt_version_ok((3008,))


try:
    import salt.utils.functools

    import saltext.opnsense.modules.dns as _src

    for _name, _obj in list(vars(_src).items()):
        if _name.startswith("__"):
            continue
        if inspect.isfunction(_obj) and _obj.__module__ == _src.__name__:
            globals()[_name] = salt.utils.functools.namespaced_function(_obj, globals())
        elif _name not in globals():
            globals()[_name] = _obj
except Exception:  # pragma: no cover - fallback when salt is absent in minimal envs
    pass
