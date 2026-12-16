"""Pytest fixtures for live Salt 3008 master/minion tests against the OPNsense QEMU VM.

Skipped automatically unless ``OPNSENSE_LIVE_TEST=1`` is set (configured by
``make test-live`` and ``make test-live-only``).
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

from saltext.opnsense.utils.opnsense import OPNsenseClient, OPNsenseClientConfig
from tests.support.salt_harness import SaltDeployment, opnsense_salt_deployment


def _parse_bool(value: str | None, *, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _build_host_endpoint(host: str, port: str | None) -> str:
    clean = host.strip().rstrip("/")
    if not port:
        return clean
    port_str = port.strip()
    if not port_str:
        return clean
    if ":" in clean and not (clean.startswith("[") and clean.endswith("]")):
        return clean
    return f"{clean}:{port_str}"


def _live_enabled() -> bool:
    return os.getenv("OPNSENSE_LIVE_TEST") == "1"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if _live_enabled():
        return
    skip_marker = pytest.mark.skip(
        reason="live OPNsense Salt tests disabled — set OPNSENSE_LIVE_TEST=1 or run make test-live"
    )
    for item in items:
        if "live" in item.path.parts:
            item.add_marker(skip_marker)


@pytest.fixture(scope="session")
def live_target_config() -> dict[str, Any]:
    """Resolve live OPNsense VM connection parameters from environment variables."""
    host = os.getenv("API_HOST") or os.getenv("OPNSENSE_HOST") or "127.0.0.1"
    port = os.getenv("API_PORT")
    if port is None and ":" not in host:
        port = "8443"
    return {
        "resource_id": os.getenv("OPNSENSE_RESOURCE_ID", "opnsense-ci"),
        "host_config": {
            "host": _build_host_endpoint(host, port),
            "proto": os.getenv("API_PROTO", "https"),
            "api_key": os.getenv("API_KEY") or os.getenv("OPNSENSE_API_KEY") or "ci_test_key",
            "api_secret": (
                os.getenv("API_SECRET") or os.getenv("OPNSENSE_API_SECRET") or "ci_test_secret"
            ),
            "verify_ssl": _parse_bool(os.getenv("OPNSENSE_VERIFY_SSL"), default=False),
            "timeout": int(os.getenv("OPNSENSE_TIMEOUT", "30")),
        },
    }


@pytest.fixture(scope="session")
def live_salt_deployment(
    salt_factories: Any,
    live_target_config: dict[str, Any],
) -> Iterator[SaltDeployment]:
    """Start an ephemeral Salt 3008 master + minion targeting the live OPNsense VM."""
    with opnsense_salt_deployment(
        salt_factories,
        resource_id=live_target_config["resource_id"],
        host_config=live_target_config["host_config"],
        master_id="opnsense-live-master",
        minion_id="opnsense-live-minion",
        registration_timeout=60.0,
    ) as deployment:
        yield deployment


@pytest.fixture(scope="session")
def live_opnsense_client(live_target_config: dict[str, Any]) -> Iterator[OPNsenseClient]:
    """Direct OPNsenseClient for post-state assertions and best-effort cleanup."""
    cfg = OPNsenseClientConfig.from_dict(live_target_config["host_config"])
    with OPNsenseClient(cfg) as client:
        yield client


@pytest.fixture(scope="session")
def run_id() -> str:
    """Short unique token for naming live objects cleanly."""
    return uuid.uuid4().hex[:6]


class LiveCleanupTracker:
    """Best-effort LIFO cleanup for objects left behind if a live Salt test fails."""

    def __init__(self, client: OPNsenseClient) -> None:
        self._client = client
        self._matchers: list[tuple[str, str, str, str, str]] = []
        self._reconfigures: list[tuple[str, str, str]] = []

    def track_by_field(
        self,
        module: str,
        controller: str,
        type_name: str,
        field: str,
        value: str,
    ) -> None:
        self._matchers.append((module, controller, type_name, field, value))

    def track_reconfigure(self, module: str, controller: str, action: str = "reconfigure") -> None:
        entry = (module, controller, action)
        if entry not in self._reconfigures:
            self._reconfigures.append(entry)

    def cleanup_all(self) -> None:
        deleted_any = False
        for module, controller, type_name, field, value in reversed(self._matchers):
            try:
                res = self._client.search(
                    module, controller, type_name, search_phrase=value, row_count=-1
                )
                for row in res.get("rows", []):
                    if str(row.get(field, "")) == value and row.get("uuid"):
                        self._client.delete(module, controller, type_name, row["uuid"])
                        deleted_any = True
            except Exception:
                pass
        self._matchers.clear()
        if deleted_any:
            for module, controller, action in self._reconfigures:
                try:
                    self._client.request("POST", module, controller, action, data={})
                except Exception:
                    pass
        self._reconfigures.clear()


@pytest.fixture
def cleanup_tracker(live_opnsense_client: OPNsenseClient) -> Iterator[LiveCleanupTracker]:
    """Ensure any leftover OPNsense objects created during a test are cleaned up."""
    tracker = LiveCleanupTracker(live_opnsense_client)
    try:
        yield tracker
    finally:
        tracker.cleanup_all()
