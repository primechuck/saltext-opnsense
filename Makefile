.PHONY: gen-spec gen-models gen-wrappers bump verify check-drift dev-install test test-salt lint check docs gen-all clean

VENV_BIN := $(if $(wildcard .venv/bin/python),.venv/bin,)
PYTHON   ?= $(if $(VENV_BIN),$(VENV_BIN)/python,python3)
PYTEST   ?= $(if $(VENV_BIN),$(VENV_BIN)/pytest,pytest)
RUFF     ?= $(if $(VENV_BIN),$(VENV_BIN)/ruff,ruff)
PYTEST_ARGS ?=

CORE ?= 26.7.10
CORE_REF ?= $(CORE)
PLUGINS_REF ?= $(CORE_REF)

gen-spec:
	@mkdir -p src/saltext/opnsense/utils
	$(PYTHON) tools/generate_spec.py --core-ref $(CORE_REF) --plugins-ref $(PLUGINS_REF) --output src/saltext/opnsense/utils/controllers.json
	@jq .meta src/saltext/opnsense/utils/controllers.json 2>/dev/null || $(PYTHON) -c "import json,pathlib; print(json.loads(pathlib.Path('src/saltext/opnsense/utils/controllers.json').read_text()).get('meta'))"

gen-models:
	@mkdir -p src/saltext/opnsense/utils
	@if [ -d /tmp/opnsense-spec/core ] && [ -d /tmp/opnsense-spec/plugins ]; then \
		echo "Using cached clones"; \
		$(PYTHON) tools/generate_models.py --core /tmp/opnsense-spec/core --plugins /tmp/opnsense-spec/plugins --output src/saltext/opnsense/utils/models.json; \
	else \
		$(PYTHON) tools/generate_models.py --core-ref $(CORE_REF) --plugins-ref $(PLUGINS_REF) --output src/saltext/opnsense/utils/models.json; \
	fi
	@echo "Wrote src/saltext/opnsense/utils/models.json"

gen-wrappers:
	$(PYTHON) tools/generate_wrappers.py

bump:
	$(PYTHON) tools/generate_spec.py --core-ref $(CORE_REF) --plugins-ref $(PLUGINS_REF) --output src/saltext/opnsense/utils/controllers.json
	PYTHONPATH=src $(PYTHON) tools/verify_import.py

verify:
	PYTHONPATH=src $(PYTHON) tools/verify_import.py

# Offline sentinel/meta integrity; add --regenerate (git + network) for the full drift gate.
check-drift:
	$(PYTHON) tools/check_codegen_drift.py $(DRIFT_ARGS)

# Editable install into the active Python / .venv so Salt 3008 loader entry points resolve locally.
dev-install:
	$(PYTHON) -m pip install -e . --no-deps

HAS_PYTEST_COV := $(shell $(PYTHON) -c "import pytest_cov" 2>/dev/null && echo 1 || echo 0)
ifeq ($(HAS_PYTEST_COV),1)
COV_ARGS := --cov=src/saltext/opnsense --cov-report=term-missing --cov-fail-under=75
else
COV_ARGS :=
endif

test:
	PYTHONPATH=src $(PYTEST) tests/unit -q $(COV_ARGS) $(PYTEST_ARGS)

# Local offline Salt 3008 master/minion integration tests via pytest-salt-factories (no VM required).
test-salt:
	PYTHONPATH=src $(PYTEST) tests/integration/test_salt_resources_integration.py -v $(PYTEST_ARGS)

lint:
	$(RUFF) check src tests tools
	$(RUFF) format --check src tests tools

# Full local offline verification gate (lint, unit tests, import/drift/boundary checks, Salt 3008 integration).
check: lint test verify check-drift test-salt
	$(PYTHON) tools/check_public_boundary.py
	$(PYTHON) tools/check_fixture_boundary.py

docs:
	sphinx-build -b html docs docs/_build/html -W -n

gen-all:
	$(PYTHON) tools/generate_all.py --core-ref $(CORE_REF) --plugins-ref $(PLUGINS_REF)

OPNSENSE_VERSION ?= 26.7
API_HOST         ?= 127.0.0.1
API_PORT         ?= 8443
API_PROTO        ?= https
API_KEY          ?= ci_test_key
API_SECRET       ?= ci_test_secret
OPNSENSE_RESOURCE_ID ?= opnsense-ci
WORKDIR          ?= ./opnsense-ci-$(OPNSENSE_VERSION)
SEEDED_IMG        = opnsense-$(OPNSENSE_VERSION)-seeded.img

.PHONY: opnsense-up opnsense-down opnsense-logs opnsense-clean test-live-only test-live

# Create a persistent VM for local testing.
opnsense-up:
	API_PORT=$(API_PORT) API_KEY=$(API_KEY) API_SECRET=$(API_SECRET) WORKDIR=$(WORKDIR) \
		./scripts/ci/build-opnsense-ci.sh $(OPNSENSE_VERSION)

opnsense-down:
	@pkill -f "qemu-system-x86_64.*$(SEEDED_IMG)" 2>/dev/null || true

opnsense-logs:
	tail -f $(WORKDIR)/console.log

opnsense-clean: opnsense-down
	rm -f $(WORKDIR)/$(SEEDED_IMG) $(WORKDIR)/console.log $(WORKDIR)/config.xml

# Run Salt 3008 master/minion integration tests against an already-running local OPNsense VM.
test-live-only:
	OPNSENSE_LIVE_TEST=1 \
	API_HOST=$(API_HOST) \
	API_PORT=$(API_PORT) \
	API_PROTO=$(API_PROTO) \
	API_KEY=$(API_KEY) \
	API_SECRET=$(API_SECRET) \
	OPNSENSE_RESOURCE_ID=$(OPNSENSE_RESOURCE_ID) \
	PYTHONPATH=src \
		$(PYTEST) tests/live/ -v $(PYTEST_ARGS)

# Boot VM, run live Salt 3008 master/minion integration tests, and guarantee teardown even if tests fail.
test-live: opnsense-up
	@status=0; \
	$(MAKE) test-live-only || status=$$?; \
	$(MAKE) opnsense-down; \
	exit $$status

clean:
	rm -rf /tmp/opnsense-spec __pycache__ src/__pycache__ .pytest_cache .nox build dist *.egg-info src/*.egg-info
	rm -rf src/saltext/opnsense/__pycache__ src/saltext/opnsense/modules/__pycache__ src/saltext/opnsense/states/__pycache__ src/saltext/opnsense/utils/__pycache__
	rm -rf tests/__pycache__ tests/unit/__pycache__
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	@echo "Cleaned caches. Generated wrappers/json kept."
