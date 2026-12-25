.PHONY: install test lint eval up region demo replay

install:
	pip install -e ".[dev]"

test:
	pytest -q

lint:
	ruff check src tests scripts

up:
	docker compose up --build

region:           ## download and clip the screening rasters for $(REGION) (run once)
	python scripts/build_region_pack.py --region $${REGION:-kodagu}

demo:             ## build the demo cohort (synthetic growers, synthetic records, real terrain)
	python scripts/make_demo_cohort.py --region $${REGION:-kodagu} --out data/demo

eval:             ## run the suites that need no model key, and regenerate evaluation/RESULTS.md
	python -m understory.eval.e1_geo
	python scripts/make_demo_cohort.py --region $${REGION:-kodagu} --out data/e1b --benchmark
	python -m understory.eval.e1b_intake
	python -m understory.eval.e4_policy
	python -m understory.eval.e6_chaos
	python -m understory.eval.run_all

replay:           ## record the event stream of a finished cohort for the public demo
	python scripts/record_replay.py --cohort $${COHORT}
