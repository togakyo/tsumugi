PY ?= python3

.PHONY: test test-claude demo install

test:
	PYTHONPATH=src:tests $(PY) -m unittest discover -s tests

test-claude:
	PYTHONPATH=src:tests $(PY) -m unittest claude_integration -v

demo:
	PYTHONPATH=src $(PY) -m tsumugi demo

install:
	$(PY) -m pip install .
