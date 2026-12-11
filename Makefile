.PHONY: test m1
test:
	python -m pytest -q
m1:
	PYTHONPATH=src python -m clinic_toolkit.m1

.PHONY: m2
m2:
	PYTHONPATH=src python -m pytest -q -s tests/test_m2.py

.PHONY: m3
m3:
	PYTHONPATH=src python -m clinic_toolkit.m3 demo
	PYTHONPATH=src python -m pytest -q tests/test_m3.py
