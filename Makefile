.PHONY: install test lint eval up region demo replay

install:
	pip install -e ".[dev]"

test:
	pytest -q

lint:
	ruff check src tests

up:
	docker compose up --build

region:           ## download and clip the screening rasters for $(REGION) (run once)
	python scripts/build_region_pack.py --region $${REGION:-kodagu}

demo:             ## build the demo cohort (synthetic growers, synthetic records, real terrain)
	python scripts/make_demo_cohort.py --region $${REGION:-kodagu} --out data/demo

eval:             ## run every evaluation suite and regenerate evaluation/RESULTS.md
	python -m understory.eval.e1_geo
	python -m understory.eval.run_all --skip e1

replay:           ## record the event stream of a finished cohort for the public demo
	python scripts/record_replay.py --cohort $${COHORT}
