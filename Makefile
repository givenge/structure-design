.PHONY: setup native-topology-history dev test test-plan test-full build

TEST_ARGS = $(if $(BASE),--base $(BASE)) $(if $(FILES),--files $(FILES))

setup:
	python3 -m venv .venv
	.venv/bin/python -m pip install -r backend/requirements.lock
	$(MAKE) native-topology-history
	cd frontend && npm ci

native-topology-history:
	.venv/bin/python scripts/build-native-topology-history.py

dev:
	sh scripts/dev.sh

test:
	python3 scripts/ci_changed_tests.py --run $(TEST_ARGS)

test-plan:
	python3 scripts/ci_changed_tests.py $(TEST_ARGS)

test-full:
	python3 scripts/ci_changed_tests.py --full --run

build:
	cd frontend && npm run build

