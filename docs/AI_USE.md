# AI-use statement

**Tool:** Claude Code (Anthropic), an AI coding assistant, used through the whole project.

**What the AI assistant did**

* Proposed the architecture and wrote the code: FastAPI routers and services, SQLAlchemy models,
  the Alembic migration, the Docker / docker-compose / nginx configuration.
* Wrote the test suite, the fault-injection script (`scripts/chaos.py`), the load test
  (`scripts/loadtest.py`), the Mermaid diagrams, the documentation and the slide deck.
* Ran the stack, the tests and the experiments on my laptop while developing, and fixed the problems
  they revealed: a deadlock between parallel bookings of one student (`FOR UPDATE` vs. foreign-key
  locks) and uneven load balancing (nginx workers without a shared `zone`).

**What I (the author) did**

* Chose the domain and the scope (a simple, explainable topic for a one-person project).
* **TODO before submitting - write only what is true:** e.g. "Reviewed the code module by module
  and re-ran the stack, the tests, `chaos.py` and `loadtest.py` myself on <date>."

**Evidence is real.** Every number in `docs/results/` (test report, coverage, fault-injection
report, benchmark) was produced by running the scripts in this repository; none were written by
hand. Re-running them gives new numbers of the same order.
