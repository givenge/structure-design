.PHONY: setup dev test build

setup:
	python3 -m venv .venv
	.venv/bin/python -m pip install -r backend/requirements.lock
	cd frontend && npm ci

dev:
	sh scripts/dev.sh

test:
	sh scripts/test-backend.sh -q
	.venv/bin/python -m unittest discover -s scripts/solvers -p 'test_baselines.py'
	cd frontend && npm test

build:
	cd frontend && npm run build

