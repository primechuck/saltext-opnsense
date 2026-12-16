"""State execution module override for the ``opnsense`` Salt 3008+ Resource type.

Salt 3008's ``salt.loader.resource_modules`` is deny-by-default: only modules in
``resources/<type>/modules/`` are exposed when targeting ``T@opnsense``.
This module implements ``state.apply``, ``state.sls``, ``state.highstate``,
``state.single``, and ``state.show_sls`` using Salt's resource-aware
``salt.state.HighState`` / ``salt.state.State`` engine, which binds ``__salt__``
inside state modules to the per-resource ``opnsense`` execution loader.

Filename ``state.py`` fixes the module slot; do NOT define ``__virtualname__``.
"""

from __future__ import annotations

import logging
from typing import Any

from saltext.opnsense.utils.common import is_salt_version_ok, strip_salt_internal_kwargs

log = logging.getLogger(__name__)

__func_alias__ = {"apply_": "apply"}


def __virtual__() -> bool | tuple[bool, str]:
    return is_salt_version_ok((3008,))


def _initial_pillar() -> dict[str, Any]:
    try:
        pillar = __pillar__  # type: ignore[name-defined]
        if isinstance(pillar, dict) and pillar:
            return dict(pillar)
    except NameError:
        pass
    try:
        opts_pillar = __opts__.get("pillar")  # type: ignore[name-defined]
        if isinstance(opts_pillar, dict):
            return dict(opts_pillar)
    except NameError:
        pass
    return {}


def _build_state_opts(test: bool | None = None, **kwargs: Any) -> dict[str, Any]:
    import salt.utils.state

    base_opts = dict(__opts__)  # type: ignore[name-defined]
    opts = salt.utils.state.get_sls_opts(base_opts, **kwargs)
    opts["resource_type"] = base_opts.get("resource_type", "opnsense")
    if opts.get("saltenv") is None:
        opts["saltenv"] = "base"
    if test is not None:
        opts["test"] = bool(test)
    else:
        opts["test"] = bool(base_opts.get("test", False))
    try:
        rid = __resource__.get("id")  # type: ignore[name-defined]
        if rid:
            opts["resource_id"] = rid
    except Exception:
        pass
    return opts


def _set_retcode(ret: Any) -> None:
    import salt.defaults.exitcodes
    import salt.utils.state

    if not isinstance(ret, dict):
        __context__["retcode"] = salt.defaults.exitcodes.EX_STATE_COMPILER_ERROR  # type: ignore[name-defined]
        return
    if not salt.utils.state.check_result(ret):
        __context__["retcode"] = salt.defaults.exitcodes.EX_STATE_FAILURE  # type: ignore[name-defined]
    else:
        __context__["retcode"] = salt.defaults.exitcodes.EX_OK  # type: ignore[name-defined]


def _bind_trusted_functions(state_obj: Any) -> None:
    """Route Salt 3008 state-engine internal lookups (``config.option`` etc.) to minion mods.

    Salt 3008.3's ``State.load_modules`` builds ``minion_functions`` alongside the
    deny-by-default ``resource_modules`` loader, but leaves ``_trusted_functions``
    pointing at ``resource_modules`` (which intentionally omits ``config.option``,
    ``event.fire_master``, ``saltutil.refresh_modules``, and ``test.sleep``).
    Binding ``_trusted_functions`` to ``minion_functions`` keeps user/state ``__salt__``
    isolated to the per-resource ``opnsense`` loader while unblocking the state compiler.
    """
    minion_funcs = getattr(state_obj, "minion_functions", None)
    if minion_funcs is not None:
        state_obj._trusted_functions = minion_funcs


def _make_highstate(
    opts: dict[str, Any],
    *,
    pillar: dict[str, Any] | None = None,
    pillar_enc: str | None = None,
    jid: str | None = None,
    mock: bool = False,
) -> Any:
    import salt.state

    st_ = salt.state.HighState(
        opts,
        pillar_override=pillar,
        jid=jid,
        pillar_enc=pillar_enc,
        context=dict(__context__),  # type: ignore[name-defined]
        mocked=mock,
        initial_pillar=_initial_pillar(),
    )
    _bind_trusted_functions(st_.state)
    return st_


def apply_(mods: str | list[str] | None = None, **kwargs: Any) -> Any:
    """Apply SLS modules (``state.sls``) or top-file highstate (``state.highstate``)."""
    if mods:
        return sls(mods, **kwargs)
    return highstate(**kwargs)


def sls(
    mods: str | list[str],
    test: bool | None = None,
    exclude: str | list[Any] | None = None,
    pillar: dict[str, Any] | None = None,
    pillar_enc: str | None = None,
    saltenv: str | None = None,
    **kwargs: Any,
) -> Any:
    """Execute one or more SLS files against the targeted OPNsense resource."""
    import salt.defaults.exitcodes
    import salt.utils.args

    jid = kwargs.get("__pub_jid")
    orchestration_jid = kwargs.get("orchestration_jid")
    mock = bool(kwargs.get("mock", False))
    opts_kwargs = strip_salt_internal_kwargs(kwargs)
    if saltenv is not None:
        opts_kwargs["saltenv"] = saltenv

    opts = _build_state_opts(test=test, **opts_kwargs)
    st_ = _make_highstate(opts, pillar=pillar, pillar_enc=pillar_enc, jid=jid, mock=mock)

    mod_list = salt.utils.args.split_input(str(mods) if isinstance(mods, int) else mods)
    with st_:
        st_.push_active()
        try:
            high_, errors = st_.render_highstate({opts["saltenv"]: mod_list})
            if errors:
                __context__["retcode"] = salt.defaults.exitcodes.EX_STATE_COMPILER_ERROR  # type: ignore[name-defined]
                return errors
            if exclude:
                exc_list = salt.utils.args.split_input(exclude)
                high_.setdefault("__exclude__", []).extend(exc_list)
            ret = st_.state.call_high(high_, orchestration_jid)
        finally:
            st_.pop_active()

    _set_retcode(ret)
    return ret


def highstate(
    test: bool | None = None,
    exclude: str | list[Any] | None = None,
    pillar: dict[str, Any] | None = None,
    pillar_enc: str | None = None,
    saltenv: str | None = None,
    **kwargs: Any,
) -> Any:
    """Run ``highstate`` against the targeted OPNsense resource."""
    jid = kwargs.get("__pub_jid")
    orchestration_jid = kwargs.get("orchestration_jid")
    mock = bool(kwargs.get("mock", False))
    opts_kwargs = strip_salt_internal_kwargs(kwargs)
    if saltenv is not None:
        opts_kwargs["saltenv"] = saltenv

    opts = _build_state_opts(test=test, **opts_kwargs)
    st_ = _make_highstate(opts, pillar=pillar, pillar_enc=pillar_enc, jid=jid, mock=mock)
    with st_:
        ret = st_.call_highstate(
            exclude=exclude,
            cache=kwargs.get("cache", None),
            cache_name=kwargs.get("cache_name", "highstate"),
            orchestration_jid=orchestration_jid,
        )
    _set_retcode(ret)
    return ret


def single(fun: str, name: str, test: bool | None = None, **kwargs: Any) -> Any:
    """Execute a single state function against the targeted OPNsense resource."""
    state_mod, _, state_fun = fun.partition(".")
    if not state_mod or not state_fun:
        raise ValueError(f"Invalid state function {fun!r}; expected '<module>.<function>'")

    import salt.state

    clean_kwargs = strip_salt_internal_kwargs(kwargs)
    saltenv = clean_kwargs.pop("saltenv", "base")
    opts = _build_state_opts(test=test, saltenv=saltenv)
    st_ = salt.state.State(
        opts,
        context=dict(__context__),  # type: ignore[name-defined]
        initial_pillar=_initial_pillar(),
    )
    _bind_trusted_functions(st_)
    low = {
        "state": state_mod,
        "fun": state_fun,
        "name": name,
        "__id__": name,
        "__sls__": "none",
        "__env__": opts["saltenv"],
        **clean_kwargs,
    }
    ret = st_.call(low)
    key = f"{state_mod}_|-{name}_|-{name}_|-{state_fun}"
    out = {key: ret}
    _set_retcode(out)
    return out


def show_sls(
    mods: str | list[str],
    saltenv: str | None = None,
    test: bool | None = None,
    pillar: dict[str, Any] | None = None,
    pillar_enc: str | None = None,
    **kwargs: Any,
) -> Any:
    """Render and return the highdata for one or more SLS files without executing them."""
    import salt.utils.args

    opts_kwargs = strip_salt_internal_kwargs(kwargs)
    if saltenv is not None:
        opts_kwargs["saltenv"] = saltenv
    opts = _build_state_opts(test=test, **opts_kwargs)
    st_ = _make_highstate(opts, pillar=pillar, pillar_enc=pillar_enc, jid=kwargs.get("__pub_jid"))
    mod_list = salt.utils.args.split_input(str(mods) if isinstance(mods, int) else mods)
    with st_:
        st_.push_active()
        try:
            high_, errors = st_.render_highstate({opts["saltenv"]: mod_list})
        finally:
            st_.pop_active()
    return errors if errors else high_
