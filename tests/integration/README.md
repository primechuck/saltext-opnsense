# Integration & Live Tests (Salt 3008+ Resources)

`saltext-opnsense` ships two layers of Salt 3008 integration tests powered by `pytest-salt-factories` (an ephemeral local `salt-master` + `salt-minion` pair — no Docker or external Salt server required):

## 1. Local Offline Salt 3008 Master/Minion Tests (`tests/integration/`)

Runs a real Salt 3008 `salt-master` + `salt-minion` against an in-process loopback mock OPNsense MVC HTTP server (`tests/support/mock_opnsense.py`). Exercises the full Salt 3008 loader, `salt.utils.resources`, master mmap resource registry, grain targeting, execution modules, and state idempotency offline:

```bash
make test-salt
```

## 2. Live OPNsense QEMU VM Salt 3008 Integration Tests (`tests/live/`)

Runs the same `pytest-salt-factories` Salt 3008 `salt-master` + `salt-minion` deployment against a live OPNsense QEMU VM (`scripts/ci/build-opnsense-ci.sh`).

### Single-command lifecycle (boot VM -> run Salt integration tests -> shut down VM)

```bash
make test-live
```

### Fast iterative local dev loop (keep QEMU VM running between test runs)

```bash
make opnsense-up
make test-live-only
# re-run a single test while iterating:
make test-live-only PYTEST_ARGS="-k firewall_alias"
make opnsense-down
```

## 3. Direct Client Smoke Tests (`tests/integration/test_live_opnsense.py`)

Opt-in smoke tests against any reachable OPNsense instance (skipped unless `OPNSENSE_LIVE_TEST=1`):

```bash
export OPNSENSE_LIVE_TEST=1
export OPNSENSE_HOST=opnsense.example.com
export OPNSENSE_API_KEY=xxx
export OPNSENSE_API_SECRET=yyy
pytest tests/integration/test_live_opnsense.py -v -s
```
