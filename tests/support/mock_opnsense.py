"""Stateful loopback mock OPNsense MVC HTTP server for offline Salt 3008 tests.

Runs on ``127.0.0.1:<ephemeral-port>`` using only the Python standard library so a
real Salt 3008 ``salt-master`` + ``salt-minion`` subprocess pair can exercise the
full Resources pipeline (discovery, grains, execution modules, states, diffs, and
two-phase ``reconfigure``) without Docker, QEMU, or external network access.
"""

from __future__ import annotations

import base64
import copy
import json
import threading
import uuid
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


@dataclass(frozen=True)
class RecordedRequest:
    """Single HTTP request handled by :class:`MockOPNsenseServer`."""

    method: str
    path: str
    body: dict[str, Any] | None
    status: int


def _selection_map(options: list[tuple[str, str]], selected: set[str]) -> dict[str, dict[str, Any]]:
    return {
        key: {"value": label, "selected": 1 if key in selected else 0} for key, label in options
    }


def _split_multi(val: Any) -> set[str]:
    if val is None:
        return set()
    if isinstance(val, list):
        return {str(v).strip() for v in val if str(v).strip()}
    raw = str(val)
    parts: list[str] = []
    for chunk in raw.replace("\n", ",").split(","):
        cleaned = chunk.strip()
        if cleaned:
            parts.append(cleaned)
    return set(parts)


class MockOPNsenseState:
    """In-memory OPNsense MVC object store with realistic GET/POST asymmetry."""

    def __init__(self, api_key: str, api_secret: str, version: str = "26.7.10") -> None:
        self.api_key = api_key
        self.api_secret = api_secret
        self.version = version
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.categories: dict[str, dict[str, Any]] = {}
            self.aliases: dict[str, dict[str, Any]] = {}
            self.host_overrides: dict[str, dict[str, Any]] = {}
            self.host_aliases: dict[str, dict[str, Any]] = {}
            self.requests: list[RecordedRequest] = []
            self.reconfigure_counts: dict[str, int] = {}

    def record(self, method: str, path: str, body: dict[str, Any] | None, status: int) -> None:
        with self._lock:
            self.requests.append(
                RecordedRequest(method=method, path=path, body=copy.deepcopy(body), status=status)
            )

    def snapshot_requests(self) -> list[RecordedRequest]:
        with self._lock:
            return list(self.requests)

    def clear_history(self) -> None:
        with self._lock:
            self.requests.clear()
            self.reconfigure_counts.clear()

    def reconfigure_count(self, key: str) -> int:
        with self._lock:
            return self.reconfigure_counts.get(key, 0)

    def check_auth(self, header: str | None) -> bool:
        if not header or not header.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(header.split(" ", 1)[1]).decode("utf-8")
        except Exception:
            return False
        return decoded == f"{self.api_key}:{self.api_secret}"

    # ------------------------------------------------------------------
    # Asymmetric GET formatters (matching real OPNsense MVC responses)
    # ------------------------------------------------------------------
    def _format_category_get(self, item: dict[str, Any]) -> dict[str, Any]:
        return {
            "category": {
                "auto": str(item.get("auto", "0")),
                "name": str(item.get("name", "")),
                "color": str(item.get("color", "")),
            }
        }

    def _format_alias_get(self, item: dict[str, Any]) -> dict[str, Any]:
        alias_type = str(item.get("type", "host"))
        content_items = sorted(_split_multi(item.get("content", "")))
        selected_cats = _split_multi(item.get("categories", ""))
        cat_opts = [(cid, c.get("name", cid)) for cid, c in self.categories.items()]
        return {
            "alias": {
                "enabled": str(item.get("enabled", "1")),
                "name": str(item.get("name", "")),
                "type": _selection_map(
                    [
                        ("host", "Host(s)"),
                        ("network", "Network(s)"),
                        ("port", "Port(s)"),
                        ("url", "URL (IPs)"),
                    ],
                    {alias_type},
                ),
                "content": {entry: {"value": entry, "selected": 1} for entry in content_items},
                "categories": _selection_map(cat_opts, selected_cats),
                "description": str(item.get("description", "")),
            }
        }

    def _format_host_override_get(self, item: dict[str, Any]) -> dict[str, Any]:
        rr = str(item.get("rr", "A"))
        return {
            "host": {
                "enabled": str(item.get("enabled", "1")),
                "hostname": str(item.get("hostname", "")),
                "domain": str(item.get("domain", "")),
                "rr": _selection_map(
                    [
                        ("A", "A (IPv4 address)"),
                        ("AAAA", "AAAA (IPv6 address)"),
                        ("MX", "MX (Mail server)"),
                        ("TXT", "TXT (Text)"),
                    ],
                    {rr},
                ),
                "server": str(item.get("server", "")),
                "txtdata": str(item.get("txtdata", "")),
                "description": str(item.get("description", "")),
            }
        }

    def _format_host_alias_get(self, item: dict[str, Any]) -> dict[str, Any]:
        host_uuid = str(item.get("host", ""))
        host_opts = [
            (uid, f"{h.get('hostname', '')}.{h.get('domain', '')}")
            for uid, h in self.host_overrides.items()
        ]
        return {
            "alias": {
                "enabled": str(item.get("enabled", "1")),
                "host": _selection_map(host_opts, {host_uuid} if host_uuid else set()),
                "hostname": str(item.get("hostname", "")),
                "domain": str(item.get("domain", "")),
                "description": str(item.get("description", "")),
            }
        }

    def _search_rows(
        self, store: dict[str, dict[str, Any]], body: dict[str, Any] | None
    ) -> dict[str, Any]:
        phrase = ""
        if isinstance(body, dict):
            phrase = str(body.get("searchPhrase", "")).strip().lower()
        rows: list[dict[str, Any]] = []
        for item_uuid, item in store.items():
            row = {"uuid": item_uuid, **item}
            if phrase:
                haystack = " ".join(str(v).lower() for v in row.values())
                if phrase not in haystack:
                    continue
            rows.append(row)
        return {"rows": rows, "rowCount": len(rows), "total": len(rows), "current": 1}

    # ------------------------------------------------------------------
    # Request dispatcher
    # ------------------------------------------------------------------
    def handle(self, method: str, path: str, body: dict[str, Any] | None) -> tuple[int, dict]:
        clean = path.split("?", 1)[0].strip("/")
        parts = clean.split("/")
        if len(parts) < 4 or parts[0] != "api":
            return 404, {"message": f"unknown endpoint {path}"}

        module, controller, action = parts[1], parts[2], parts[3]
        item_uuid = parts[4] if len(parts) >= 5 else None

        with self._lock:
            # Core firmware status / info
            if (module, controller) == ("core", "firmware") and action in ("status", "info"):
                return 200, {
                    "status": "ok",
                    "product_name": "OPNsense",
                    "product_version": self.version,
                }

            # Reconfigure endpoints
            if (module, controller, action) in {
                ("firewall", "alias", "reconfigure"),
                ("unbound", "service", "reconfigure"),
                ("firewall", "filter", "apply"),
            }:
                key = f"{module}/{controller}/{action}"
                self.reconfigure_counts[key] = self.reconfigure_counts.get(key, 0) + 1
                return 200, {"status": "ok"}

            # Firewall categories
            if (module, controller) == ("firewall", "category"):
                return self._crud(
                    self.categories,
                    "category",
                    action,
                    item_uuid,
                    body,
                    self._format_category_get,
                    defaults={"auto": "0", "name": "", "color": ""},
                )

            # Firewall aliases
            if (module, controller) == ("firewall", "alias"):
                return self._crud(
                    self.aliases,
                    "alias",
                    action,
                    item_uuid,
                    body,
                    self._format_alias_get,
                    defaults={
                        "enabled": "1",
                        "name": "",
                        "type": "host",
                        "content": "",
                        "categories": "",
                        "description": "",
                    },
                )

            # Unbound settings (HostOverride + HostAlias)
            if (module, controller) == ("unbound", "settings"):
                if action.endswith("HostOverride"):
                    return self._crud(
                        self.host_overrides,
                        "host",
                        action.removesuffix("HostOverride") + "Item",
                        item_uuid,
                        body,
                        self._format_host_override_get,
                        defaults={
                            "enabled": "1",
                            "hostname": "",
                            "domain": "",
                            "rr": "A",
                            "server": "",
                            "txtdata": "",
                            "description": "",
                        },
                    )
                if action.endswith("HostAlias"):
                    return self._crud(
                        self.host_aliases,
                        "alias",
                        action.removesuffix("HostAlias") + "Item",
                        item_uuid,
                        body,
                        self._format_host_alias_get,
                        defaults={
                            "enabled": "1",
                            "host": "",
                            "hostname": "",
                            "domain": "",
                            "description": "",
                        },
                    )

            # Bind primary_domain probe used by resources/opnsense grains()
            if (module, controller, action) == ("bind", "domain", "searchPrimaryDomain"):
                return 200, {"rows": [], "rowCount": 0, "total": 0, "current": 1}

        return 404, {"message": f"endpoint not mocked: {module}/{controller}/{action}"}

    def _crud(
        self,
        store: dict[str, dict[str, Any]],
        root_key: str,
        action: str,
        item_uuid: str | None,
        body: dict[str, Any] | None,
        get_formatter: Any,
        *,
        defaults: dict[str, Any],
    ) -> tuple[int, dict[str, Any]]:
        if action == "searchItem":
            return 200, self._search_rows(store, body)

        if action == "getItem":
            if not item_uuid:
                return 200, get_formatter(defaults)
            if item_uuid not in store:
                return 200, {}
            return 200, get_formatter(store[item_uuid])

        if action == "addItem":
            payload = (body or {}).get(root_key, {})
            if not isinstance(payload, dict):
                return 200, {"result": "failed", "validations": {root_key: "invalid payload"}}
            if payload.get("hostname") == "INVALID!":
                return 200, {
                    "result": "failed",
                    "validations": {f"{root_key}.hostname": "Invalid hostname"},
                }
            new_uuid = str(uuid.uuid4())
            merged = {**defaults, **{k: str(v) for k, v in payload.items()}}
            store[new_uuid] = merged
            return 200, {"result": "saved", "uuid": new_uuid}

        if action == "setItem":
            if not item_uuid or item_uuid not in store:
                return 200, {"result": "failed", "validations": {"uuid": "not found"}}
            payload = (body or {}).get(root_key, {})
            if not isinstance(payload, dict):
                return 200, {"result": "failed", "validations": {root_key: "invalid payload"}}
            store[item_uuid] = {**store[item_uuid], **{k: str(v) for k, v in payload.items()}}
            return 200, {"result": "saved"}

        if action == "delItem":
            if not item_uuid or item_uuid not in store:
                return 200, {"result": "not found"}
            del store[item_uuid]
            return 200, {"result": "deleted"}

        if action == "toggleItem":
            if not item_uuid or item_uuid not in store:
                return 200, {"result": "failed"}
            cur = str(store[item_uuid].get("enabled", "1"))
            nxt = "0" if cur == "1" else "1"
            store[item_uuid]["enabled"] = nxt
            return 200, {"result": "Enabled" if nxt == "1" else "Disabled", "changed": True}

        return 404, {"message": f"unsupported CRUD action {action}"}


class MockOPNsenseServer:
    """Threaded loopback HTTP server wrapping :class:`MockOPNsenseState`."""

    def __init__(
        self,
        *,
        api_key: str = "mock_key",
        api_secret: str = "mock_secret",  # noqa: S107 - local loopback test fixture
        version: str = "26.7.10",
    ) -> None:
        self.state = MockOPNsenseState(api_key=api_key, api_secret=api_secret, version=version)
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def host(self) -> str:
        assert self._server is not None, "MockOPNsenseServer not started"
        addr, port = self._server.server_address[:2]
        return f"{addr}:{port}"

    @property
    def port(self) -> int:
        assert self._server is not None, "MockOPNsenseServer not started"
        return int(self._server.server_address[1])

    def start(self) -> MockOPNsenseServer:
        state = self.state

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _dispatch(self, method: str) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length > 0 else b""
                body: dict[str, Any] | None = None
                if raw:
                    try:
                        body = json.loads(raw.decode("utf-8"))
                    except Exception:
                        body = None

                if not state.check_auth(self.headers.get("Authorization")):
                    state.record(method, self.path, body, 401)
                    self._send_json(401, {"status": 401, "message": "Authentication Failed"})
                    return

                status, payload = state.handle(method, self.path, body)
                state.record(method, self.path, body, status)
                self._send_json(status, payload)

            def _send_json(self, status: int, payload: dict[str, Any]) -> None:
                encoded = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def do_GET(self) -> None:  # noqa: N802
                self._dispatch("GET")

            def do_POST(self) -> None:  # noqa: N802
                self._dispatch("POST")

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def __enter__(self) -> MockOPNsenseServer:
        return self.start()

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.stop()
