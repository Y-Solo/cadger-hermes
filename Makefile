# cadger-hermes — check and test the two Hermes plugins (stdlib only, no Hermes needed).
PYTHON := $(shell command -v python3 2>/dev/null || echo python)

.PHONY: help check test

help:
	@printf 'cadger-hermes\n\n'
	@printf 'make check   syntax-check the Python modules, manifests and shell script\n'
	@printf 'make test    run the unittest suite (fake Hermes context + fake cadger server)\n'

check:
	$(PYTHON) -m compileall -q plugin provider tests
	sh -n install-all.sh
	@echo "check: ok"

test:
	PYTHONPATH=. $(PYTHON) -m unittest discover -s tests -t . -v
