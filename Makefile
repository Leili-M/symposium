PYTHON ?= python

.PHONY: help setup check lehmus voices audition demo eval clean

help:
	@echo "make setup     install the package and dev tools (inside your virtualenv)"
	@echo "make check     run the tests (Phase 1+: also the offline skeleton run)"
	@echo "make lehmus    test the Lehmus AI endpoints (needs VPN and .env)"
	@echo "make voices    render the two-voice Kokoro sample to samples/voices.wav"
	@echo "make audition  render one sentence per candidate Kokoro voice"
	@echo "make demo      real end-to-end episode (Phase 5)"
	@echo "make eval      evaluation runs (Phase 6)"

setup:
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -e ".[dev]"

check:
	$(PYTHON) -m pytest -q

lehmus:
	$(PYTHON) scripts/check_lehmus.py

voices:
	$(PYTHON) scripts/voice_test.py

audition:
	$(PYTHON) scripts/voice_test.py --audition

demo:
	symposium make "Black holes"

eval:
	symposium eval --systems B0,B1,D,A2 --topics all

clean:
	rm -rf .pytest_cache .ruff_cache build dist *.egg-info
