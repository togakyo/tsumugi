# The first interpreter that is new enough. macOS still ships Python 3.9 as python3.
PY ?= $(shell for p in python3 python3.14 python3.13 python3.12 python3.11 python3.10; do \
	$$p -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null && echo $$p && exit; done; echo python3)

.PHONY: test test-claude demo install

test:
	PYTHONPATH=src:tests $(PY) -m unittest discover -s tests

test-claude:
	PYTHONPATH=src:tests $(PY) -m unittest claude_integration -v

demo:
	PYTHONPATH=src $(PY) -m tsumugi demo

install:
	$(PY) -m pip install .

.PHONY: eval eval-claude eval-codex eval-report

eval:
	PYTHONPATH=src:evals $(PY) -m unittest discover -s evals -v

eval-claude eval-codex:
	PYTHONPATH=src $(PY) evals/runner.py $(@:eval-%=%) $(EVAL_ARGS)

eval-report:
	PYTHONPATH=src $(PY) evals/runner.py report

.PHONY: replay-fetch replay-base replay-review replay-retry replay-refine replay-report
RUN ?= pilot
replay-fetch:
	$(PY) evals/replay/sources.py

replay-base replay-review replay-retry replay-refine replay-report:
	PYTHONPATH=src $(PY) evals/replay/cycle.py $(@:replay-%=%) "$(RUN)"

.PHONY: heldout-plan heldout-run heldout-report
heldout-plan:
	PYTHONPATH=src $(PY) evals/replay/heldout.py plan

heldout-run heldout-report:
	PYTHONPATH=src $(PY) evals/replay/heldout.py $(@:heldout-%=%) "$(RUN)"

.PHONY: stale-sample stale-plan stale-run stale-report
stale-sample:
	$(PY) evals/stale/sample.py

stale-plan:
	PYTHONPATH=src $(PY) evals/stale/stale01.py plan

stale-run stale-report:
	PYTHONPATH=src $(PY) evals/stale/stale01.py $(@:stale-%=%) "$(RUN)"

.PHONY: stale-label-plan stale-label-freeze stale-label-sheet stale-label-reveal
stale-label-plan stale-label-freeze:
	PYTHONPATH=src $(PY) evals/stale/stale03.py $(@:stale-label-%=%)

stale-label-sheet stale-label-reveal:
	PYTHONPATH=src $(PY) evals/stale/stale03.py $(@:stale-label-%=%) "$(RUN)"

.PHONY: evidence
evidence:
	$(PY) evals/evidence.py

.PHONY: preflight-run preflight-report audit-sample
preflight-run preflight-report:
	PYTHONPATH=src $(PY) evals/replay/history03.py $(@:preflight-%=%) "$(RUN)"

audit-sample:
	PYTHONPATH=src $(PY) evals/stale/stale02.py "$(RUN)"

.PHONY: transfer-fetch transfer-claude transfer-codex transfer-report
transfer-fetch transfer-claude transfer-codex transfer-report:
	PYTHONPATH=src $(PY) evals/replay/history04.py $(@:transfer-%=%) "$(RUN)"

.PHONY: pairs placement-run placement-report
pairs:
	PYTHONPATH=src:evals $(PY) -m unittest test_pairs -v

placement-run placement-report:
	PYTHONPATH=src $(PY) evals/replay/history05.py $(@:placement-%=%) "$(RUN)"

.PHONY: domains-fetch domains-auto domains-notes domains-report
domains-fetch:
	$(PY) evals/replay/inputs06.py

domains-auto domains-notes domains-report:
	PYTHONPATH=src $(PY) evals/replay/history06.py $(@:domains-%=%) "$(RUN)"

.PHONY: rubric-plan rubric-freeze rubric-auto rubric-notes rubric-blind rubric-report
rubric-plan rubric-freeze:
	PYTHONPATH=src $(PY) evals/replay/history07.py $(@:rubric-%=%)

rubric-auto rubric-notes rubric-blind rubric-report:
	PYTHONPATH=src $(PY) evals/replay/history07.py $(@:rubric-%=%) "$(RUN)"

.PHONY: domains-review
domains-review:
	PYTHONPATH=src $(PY) evals/replay/widget_review.py "$(RUN)"

.PHONY: stale-new-sample stale-new-plan stale-new-freeze stale-new-clone stale-new-sheet stale-new-settle stale-new-seal stale-new-reveal stale-new-settle-mixed stale-new-report
stale-new-sample:
	$(PY) evals/stale/sample04.py

stale-new-plan stale-new-freeze:
	PYTHONPATH=src $(PY) evals/stale/stale04.py $(@:stale-new-%=%)

stale-new-clone stale-new-sheet stale-new-settle stale-new-seal stale-new-reveal stale-new-settle-mixed stale-new-report:
	PYTHONPATH=src $(PY) evals/stale/stale04.py $(@:stale-new-%=%) "$(RUN)"

.PHONY: preflight-history-run preflight-history-report
preflight-history-run preflight-history-report:
	$(PY) evals/preflight/history.py $(@:preflight-history-%=%) "$(RUN)"

.PHONY: preflight-new-freeze preflight-new-clone preflight-new-run preflight-new-report
preflight-new-freeze:
	$(PY) evals/preflight/history02.py freeze

preflight-new-clone preflight-new-run preflight-new-report:
	$(PY) evals/preflight/history02.py $(@:preflight-new-%=%) "$(RUN)"
