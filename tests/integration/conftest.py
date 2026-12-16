"""Pytest fixtures for offline Salt 3008 master/minion integration tests."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from tests.support.mock_opnsense import MockOPNsenseServer, MockOPNsenseState
from tests.support.salt_harness import SaltDeployment, opnsense_salt_deployment

MOCK_RESOURCE_ID = "fw-mock"
MOCK_API_KEY = "mock_key"
MOCK_API_SECRET = "mock_secret"  # noqa: S105 - offline loopback test fixture


@pytest.fixture(scope="session")
def mock_opnsense_server() -> Iterator[MockOPNsenseServer]:
    """Run an in-process loopback OPNsense MVC mock API server for the session."""
    with MockOPNsenseServer(api_key=MOCK_API_KEY, api_secret=MOCK_API_SECRET) as server:
        yield server


@pytest.fixture(scope="session")
def salt_deployment(
    salt_factories: Any,
    mock_opnsense_server: MockOPNsenseServer,
) -> Iterator[SaltDeployment]:
    """Start an ephemeral Salt 3008 master + minion configured for ``fw-mock``."""
    host_cfg = {
        "host": mock_opnsense_server.host,
        "proto": "http",
        "api_key": MOCK_API_KEY,
        "api_secret": MOCK_API_SECRET,
        "verify_ssl": False,
        "timeout": 10,
    }
    extra_pillar = {
        "opnsense": {
            "cluster_parent": {"hostname": "cluster", "domain": "example.com"},
            "aliases": {"example.com": ["www", "api"]},
        }
    }
    with opnsense_salt_deployment(
        salt_factories,
        resource_id=MOCK_RESOURCE_ID,
        host_config=host_cfg,
        master_id="opnsense-offline-master",
        minion_id="opnsense-offline-minion",
        extra_pillar=extra_pillar,
    ) as deployment:
        yield deployment


@pytest.fixture
def mock_opnsense(mock_opnsense_server: MockOPNsenseServer) -> MockOPNsenseState:
    """Reset the mock OPNsense store and request history before each test."""
    mock_opnsense_server.state.reset()
    return mock_opnsense_server.state
