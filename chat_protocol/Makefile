PYTHON ?= python3
HOST ?= 127.0.0.1
PORT ?= 6667

.PHONY: check smoke
check:
	$(PYTHON) -B -m unittest discover -s tests -v

smoke:
	$(PYTHON) -B smoke_chat.py --host $(HOST) --port $(PORT)
