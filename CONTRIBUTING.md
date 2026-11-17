# Contributing

On a verified macOS/Python 3.12 environment:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip==26.3
.venv/bin/python -m pip install -r docs/dev-requirements.txt
.venv/bin/python -m pip install --no-deps -e .
.venv/bin/ruff check src tests examples
.venv/bin/ruff format --check src tests examples
.venv/bin/python -m compileall -q src
.venv/bin/python -m pip check
.venv/bin/python -m pytest -q
.venv/bin/pip-audit -r docs/dev-requirements.txt --no-deps
```

Use synthetic fixtures. For move changes, test interrupted, stale and conflicting paths and verify the resulting file digests. See [requirement traceability](docs/requirements_traceability.csv).
