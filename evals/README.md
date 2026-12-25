# Agent evals

The eval generates a synthetic PDF and exercises the real installed CLI:

1. discover document structure;
2. locate a label;
3. perform a bounded read;
4. add an overlay transactionally;
5. verify the output contains the overlay text;
6. list the field of a form, fill it, and read the value from the page;
7. read a dynamic XFA form, fill it, and read the value from its data.

```bash
uv run python evals/run_evals.py
```

The runner emits one JSON result and exits nonzero on failure. It never uses
external documents or network services.
