PYTHON ?= python3
HOST ?= 127.0.0.1
PORT ?= 5000
NICK ?= alice

.PHONY: run client test test-protocol smoke

run:
	$(PYTHON) -B server.py --host "$(HOST)" --port "$(PORT)"

client:
	$(PYTHON) -B chat_protocol/client.py "$(HOST)" "$(PORT)" "$(NICK)"

test:
	$(PYTHON) -B -m unittest -v test_transport test_chat_manager chat_protocol.tests.test_protocol test_integration

test-protocol:
	$(PYTHON) -B -m unittest -v chat_protocol.tests.test_protocol

smoke:
	$(PYTHON) -B -m chat_protocol.smoke_chat --host "$(HOST)" --port "$(PORT)"

.PHONY: gui

gui:
	$(PYTHON) -B gui_client.py --host "$(HOST)" --port "$(PORT)"
