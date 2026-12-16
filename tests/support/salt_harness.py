"""Reusable Salt 3008 master/minion deployment harness via ``pytest-salt-factories``.

Used by both:
- ``tests/integration/`` (offline loopback mock OPNsense server)
- ``tests/live/`` (live local QEMU OPNsense VM via ``make test-live``)
"""

from __future__ import annotations

import contextlib
import pathlib
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import yaml


@dataclass
class SaltDeployment:
    """Running ephemeral Salt 3008 master + minion pair configured for OPNsense Resources."""

    master: Any
    minion: Any
    salt_cli: Any
    salt_run_cli: Any
    salt_call_cli: Any
    resource_id: str
    pillar_dir: pathlib.Path
    state_dir: pathlib.Path

    def write_state(self, rel_path: str, content: str) -> pathlib.Path:
        """Write an SLS file under the master's ``base`` state tree."""
        target = self.state_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target


def _write_yaml(path: pathlib.Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def run_salt_target(
    cli: Any,
    target: str,
    *args: str,
    tgt_type: str | None = None,
    timeout: int = 90,
) -> Any:
    """Run ``salt`` against ``target`` (glob, ``compound`` / ``-C``, or ``grain`` / ``-G``).

    ``saltfactories.cli.salt.Salt.cmdline`` inserts ``minion_tgt`` right before
    ``*args``; passing ``minion_tgt="-C"`` / ``"-G"`` with ``target`` as the first
    positional argument places the targeting flag directly before the target expression.
    """
    flag_map = {"compound": "-C", "grain": "-G"}
    if tgt_type is None:
        ret = cli.run(*args, minion_tgt=target, _timeout=timeout)
    else:
        flag = flag_map.get(tgt_type)
        if not flag:
            raise ValueError(f"Unsupported tgt_type: {tgt_type!r}")
        ret = cli.run(target, *args, minion_tgt=flag, _timeout=timeout)
    assert ret.returncode == 0, (
        f"Salt CLI failed (rc={ret.returncode}): target={target!r} tgt_type={tgt_type!r} "
        f"args={args!r}\nSTDOUT:\n{ret.stdout}\nSTDERR:\n{ret.stderr}"
    )
    return ret.data


def run_salt_cli(cli: Any, *args: str, timeout: int = 90) -> Any:
    """Execute ``salt-run`` or ``salt-call`` CLI wrapper and return parsed ``.data``."""
    ret = cli.run(*args, _timeout=timeout)
    assert ret.returncode == 0, (
        f"Salt CLI failed (rc={ret.returncode}): args={args!r}\n"
        f"STDOUT:\n{ret.stdout}\nSTDERR:\n{ret.stderr}"
    )
    return ret.data


def extract_target_result(data: Any, resource_id: str, minion_id: str) -> Any:
    """Unwrap Salt 3008 resource-targeted CLI JSON output for ``resource_id``.

    Depending on Salt command and merge mode, responses may be keyed as:
    - ``{resource_id: result}``
    - ``{f"opnsense:{resource_id}": result}``
    - ``{minion_id: {resource_id: result}}``
    - ``{minion_id: result}`` (merged state output)
    """
    if not isinstance(data, dict):
        return data
    for key in (resource_id, f"opnsense:{resource_id}"):
        if key in data:
            return data[key]
    if minion_id in data:
        inner = data[minion_id]
        if isinstance(inner, dict):
            for key in (resource_id, f"opnsense:{resource_id}"):
                if key in inner:
                    return inner[key]
        return inner
    return data


def wait_for_resource_registration(
    deployment: SaltDeployment,
    *,
    resource_type: str = "opnsense",
    timeout: float = 45.0,
) -> dict[str, Any]:
    """Refresh minion pillar and wait until the master registers ``<type>:<id>`` grains."""
    srn = f"{resource_type}:{deployment.resource_id}"
    deployment.salt_cli.run("saltutil.refresh_pillar", minion_tgt=deployment.minion.id, _timeout=60)

    deadline = time.monotonic() + timeout
    last_grains: Any = None
    refreshed = False
    while time.monotonic() < deadline:
        ret = deployment.salt_run_cli.run("resource.list_grains", _timeout=30)
        if ret.returncode == 0 and isinstance(ret.data, dict):
            last_grains = ret.data
            if srn in ret.data:
                return ret.data
        if not refreshed:
            deployment.salt_run_cli.run(
                "resource.refresh", f"minion={deployment.minion.id}", _timeout=30
            )
            refreshed = True
        time.sleep(0.5)

    raise AssertionError(
        f"Timed out waiting for resource {srn!r} in master resource_grains registry. "
        f"Last resource.list_grains output: {last_grains!r}"
    )


@contextlib.contextmanager
def opnsense_salt_deployment(
    salt_factories: Any,
    *,
    resource_id: str,
    host_config: dict[str, Any],
    master_id: str = "opnsense-test-master",
    minion_id: str = "opnsense-test-minion",
    extra_pillar: dict[str, Any] | None = None,
    state_files: dict[str, str] | None = None,
    registration_timeout: float = 45.0,
) -> Iterator[SaltDeployment]:
    """Start an ephemeral Salt 3008 master + minion wired to an OPNsense API target."""
    master_overrides: dict[str, Any] = {
        "minion_data_cache": True,
        "resource_index_primary_capacity": 1024,
        "worker_threads": 3,
    }
    master = salt_factories.salt_master_daemon(master_id, overrides=master_overrides)

    pillar_dir = pathlib.Path(master.config["pillar_roots"]["base"][0])
    state_dir = pathlib.Path(master.config["file_roots"]["base"][0])
    pillar_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)

    pillar_modules = ["resources"]
    _write_yaml(
        pillar_dir / "resources.sls",
        {
            "resources": {
                "opnsense": {
                    "hosts": {
                        resource_id: host_config,
                    }
                }
            }
        },
    )
    if extra_pillar:
        pillar_modules.append("opnsense")
        _write_yaml(pillar_dir / "opnsense.sls", extra_pillar)

    _write_yaml(pillar_dir / "top.sls", {"base": {"*": pillar_modules}})

    if state_files:
        for rel_path, content in state_files.items():
            target = state_dir / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

    minion = master.salt_minion_daemon(
        minion_id,
        overrides={
            "resource_pillar_key": "resources",
        },
    )

    with master.started(), minion.started():
        deployment = SaltDeployment(
            master=master,
            minion=minion,
            salt_cli=master.salt_cli(timeout=60),
            salt_run_cli=master.salt_run_cli(timeout=60),
            salt_call_cli=minion.salt_call_cli(timeout=60),
            resource_id=resource_id,
            pillar_dir=pillar_dir,
            state_dir=state_dir,
        )
        wait_for_resource_registration(deployment, timeout=registration_timeout)
        yield deployment
