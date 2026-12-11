.PHONY: test m1
test:
	python -m pytest -q
m1:
	PYTHONPATH=src python -m clinic_toolkit.m1

.PHONY: m2
m2:
	PYTHONPATH=src python -m pytest -q -s tests/test_m2.py
