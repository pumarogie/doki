# Reproduce an extraction evaluation

Run from the repository root with the locked environment. The generator and scorer live in
[`src/doki/evals/extraction.py`](../src/doki/evals/extraction.py) so the packaged CLI and local
runs use the same code.

```sh
uv sync --frozen
LLM_PROVIDER=mock uv run doki eval-extract --cases 50 --seed 7 > /tmp/doki-eval.json
```

The mock provider matches labels in text. Use it to check the pipeline and reproducibility.
Its score says nothing about Claude's extraction accuracy.

For an approved paid run, set `LLM_PROVIDER=claude`, supply `ANTHROPIC_API_KEY` through the
environment and pin `EXTRACT_MODEL`. Record the model ID, commit, seed and case count alongside
the JSON report. Reuse those inputs when comparing changes. The seed fixes the synthetic
documents. Model responses may vary. The CLI tests the extraction pass alone.

Review per-field scores and the first 50 mismatches, especially missing fields and totals.
Expected calibration error measures how far confidence differs from observed accuracy across
confidence bins. Lower is better. Use `--min-accuracy` to fail a run below a chosen threshold.
