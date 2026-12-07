PYTHON ?= python

.PHONY: run test

run:
	$(PYTHON) demo_server.py --host 127.0.0.1 --port 5000

test:
	$(PYTHON) -m unittest -v test_transport.py
