.PHONY: help test run-api

help:
	@printf '%s\n' 'Available targets:' '  help    Show this help' '  test    Run the lightweight unit and integration tests' '  run-api Start the local FastAPI server'

test:
	python3 -m unittest discover -s backend/tests

run-api:
	uvicorn backend.app.api.main:app --host 127.0.0.1 --port 8000 $(if $(wildcard .env),--env-file .env)
