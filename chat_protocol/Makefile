PYTHON ?= python3
HOST ?= 127.0.0.1
PORT ?= 5000

.PHONY: check smoke
check:
	$(MAKE) -C .. test-protocol PYTHON="$(PYTHON)"

smoke:
	$(MAKE) -C .. smoke PYTHON="$(PYTHON)" HOST="$(HOST)" PORT="$(PORT)"
