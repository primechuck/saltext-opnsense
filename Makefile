.PHONY: gen-spec gen-models gen-wrappers bump verify check-drift test lint docs gen-all clean

CORE ?= 26.7.10
CORE_REF ?= $(CORE)
PLUGINS_REF ?= $(CORE_REF)

gen-spec:
	@mkdir -p src/saltext/opnsense/utils
	python3 tools/generate_spec.py --core-ref $(CORE_REF) --plugins-ref $(PLUGINS_REF) --output src/saltext/opnsense/utils/controllers.json
	@jq .meta src/saltext/opnsense/utils/controllers.json 2>/dev/null || python3 -c "import json,pathlib; print(json.loads(pathlib.Path('src/saltext/opnsense/utils/controllers.json').read_text()).get('meta'))"

gen-models:
	@mkdir -p src/saltext/opnsense/utils
	@if [ -d /tmp/opnsense-spec/core ] && [ -d /tmp/opnsense-spec/plugins ]; then \
		echo "Using cached clones"; \
		python3 tools/generate_models.py --core /tmp/opnsense-spec/core --plugins /tmp/opnsense-spec/plugins --output src/saltext/opnsense/utils/models.json; \
	else \
		python3 tools/generate_models.py --core-ref $(CORE_REF) --plugins-ref $(PLUGINS_REF) --output src/saltext/opnsense/utils/models.json; \
	fi
	@echo "Wrote src/saltext/opnsense/utils/models.json"

gen-wrappers:
	python3 tools/generate_wrappers.py

bump:
	python3 tools/generate_spec.py --core-ref $(CORE_REF) --plugins-ref $(PLUGINS_REF) --output src/saltext/opnsense/utils/controllers.json
	PYTHONPATH=src python3 tools/verify_import.py

verify:
	PYTHONPATH=src python3 tools/verify_import.py

# Offline sentinel/meta integrity; add --regenerate (git + network) for the full drift gate.
check-drift:
	python3 tools/check_codegen_drift.py $(DRIFT_ARGS)

test:
	pytest tests/unit -q --cov=src/saltext/opnsense --cov-report=term-missing --cov-fail-under=75

lint:
	ruff check src tests tools

docs:
	sphinx-build -b html docs docs/_build/html -W -n

gen-all:
	python3 tools/generate_all.py --core-ref $(CORE_REF) --plugins-ref $(PLUGINS_REF)

OPNSENSE_VERSION ?= 26.7
API_PORT         ?= 8443
WORKDIR          ?= ./opnsense-ci-$(OPNSENSE_VERSION)
SEEDED_IMG        = opnsense-$(OPNSENSE_VERSION)-seeded.img

.PHONY: opnsense-up opnsense-down opnsense-logs opnsense-clean test-live

# Create a persistent VM for local testing.
opnsense-up:
	API_PORT=$(API_PORT) WORKDIR=$(WORKDIR) \
		./scripts/ci/build-opnsense-ci.sh $(OPNSENSE_VERSION)

opnsense-down:
	@pkill -f "qemu-system-x86_64.*$(SEEDED_IMG)" 2>/dev/null || true

opnsense-logs:
	tail -f $(WORKDIR)/console.log

opnsense-clean: opnsense-down
	rm -f $(WORKDIR)/$(SEEDED_IMG) $(WORKDIR)/console.log $(WORKDIR)/config.xml

# Boot VM, run tests, and guarantee teardown even if tests fail
test-live: opnsense-up
	@status=0; \
	pytest tests/live/ || status=$$?; \
	$(MAKE) opnsense-down; \
	exit $$status

clean:
	rm -rf /tmp/opnsense-spec __pycache__ src/__pycache__ .pytest_cache .nox build dist *.egg-info src/*.egg-info
	rm -rf src/saltext/opnsense/__pycache__ src/saltext/opnsense/modules/__pycache__ src/saltext/opnsense/states/__pycache__ src/saltext/opnsense/utils/__pycache__
	rm -rf tests/__pycache__ tests/unit/__pycache__
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	@echo "Cleaned caches. Generated wrappers/json kept."
