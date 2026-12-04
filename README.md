# Amazon Shipping Enterprise Opportunity Copilot

This Streamlit app helps business developers assess a shipping opportunity from RFQs, emails, and spreadsheets. It cites the evidence it uses, identifies the parcels Amazon Shipping can serve, compares pricing scenarios, estimates win probability and risk, and drafts client follow-ups and a proposal.

[Open the Streamlit app](https://amazon-copilot-group2.streamlit.app/)

Academic exercise for the IE x Amazon Shipping Industry Challenge 2026; all data is fictional.

## Run the app

From the repository root, use Python 3.11. These commands are for PowerShell. On macOS or Linux, activate the environment with `source .venv/bin/activate` instead.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

The **Load demo** buttons work without an API key. To analyse your own files, set `GEMINI_API_KEY` in your environment or in `.streamlit/secrets.toml`. Keep credentials and the original challenge files out of Git. Run the tests with `python -m pytest -q`.

## Tech stack

Python 3.11, Streamlit, Google Gemini, Pydantic, pandas, scikit-learn, Plotly, pdfplumber, python-docx, openpyxl, and python-pptx.
