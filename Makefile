.PHONY: help test

help:
	@printf '%s\n' 'Available targets:' '  help  Show this help' '  test  Run the lightweight unit and integration tests'

test:
	python3 -m unittest discover -s backend/tests
