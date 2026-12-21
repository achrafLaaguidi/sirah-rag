.PHONY: help test

help:
	@printf '%s\n' 'Available targets:' '  help  Show this help' '  test  Run the lightweight standard-library scaffold tests'

test:
	python3 -m unittest discover -s backend/tests
