# Starter pack
- AGENTS.md, PRD.md, CONTEXT.md: context files for Codex.
- TRAP_LOG.md: every inconsistency found in the challenge materials.
- CODEX_PROMPTS.md: ten build prompts, in order.
- copilot/: tested reference code for pricing, feasibility and win probability.
- data/: cost_table.csv (workbook flattened to EUR), historical_clean.csv, win_model.json.
- tests/: run `python -m pytest -q`.
Put the original challenge files in data/raw/ (do not commit them to a public repo: they are marked confidential).

## Run the app

Use Python 3.11 and run `python -m pip install -r requirements.txt`, then `python -m streamlit run app.py` from the repository root. Upload the files for one opportunity and select **Analyse opportunity** to run the full analysis. The two **Load demo** buttons use curated, source-cited snapshots under `data/cache/`. They work without the original source packs or a Gemini key. Deadline statuses are refreshed when you open a demo. Live analysis uses `GEMINI_API_KEY` and optional `GEMINI_MODEL` from the environment or `.streamlit/secrets.toml`. The default is `gemini-3.5-flash-lite`. If a rate limit persists after retrying, use either **Load demo** button to continue offline.

## Streamlit Community Cloud

In the authorized exercise environment, use a private repository and restrict viewer access to the exercise participants. Include the two demo snapshots, which contain excerpts from the challenge documents. Keep the originals in `data/raw/`, local credentials, and runtime model caches out of the deployment repository.

Set `app.py` as the entry point, select Python 3.11 in Advanced settings, and add `GEMINI_API_KEY` under Secrets if live analysis is enabled. The root `requirements.txt` supplies the Python dependencies. PowerPoint and PDF exports run in Python.

[Community Cloud deployment](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) · [Secrets management](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)
