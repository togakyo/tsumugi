PY ?= python3

.PHONY: test demo install

test:
	PYTHONPATH=src:tests $(PY) -m unittest discover -s tests

demo:
	PYTHONPATH=src $(PY) -m tsumugi demo

install:
	$(PY) -m pip install .
