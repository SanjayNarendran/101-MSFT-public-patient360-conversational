# Digital Quality Measures

Explore a synthetic Contoso Health quality scorecard for seven fictional hospitals. Compare 2019–2025 with simulated 2026 year-to-date results, filter by campus, inspect data readiness and review the care-gap worklist.

## Run locally

Use the root [setup guide](../../docs/setup.md) and Python 3.12 `.venv` with the root `requirements.txt`. Complete stages 1–3 through step `14`, retaining the generated local files. The builder uses `data/generated/clarity/*.csv.gz`, `data/generated/documents/{document_index,document_facts}.csv` and `data/generated/omop/cdm/*.parquet`. A person must read and accept the healthcare data solutions licence before step `13`. Step `14` does not need `--upload`. No research data or patient images are used by the dashboard.

From the repository root:

```bash
.venv/bin/python apps/dqm/build_dqm_data.py
NO_CHAT=1 .venv/bin/python apps/dqm/copilot/server.py
```

Open `http://127.0.0.1:8772/` and choose **Quality measures**. `/healthz` should report `"db": true`. The builder creates `apps/dqm/data/dqm.duckdb` and `apps/dqm/assets/data.js` from local outputs of the same pipeline that writes OneLake Delta. Stop the server and rebuild to refresh.

For **Ask your data** and Quick chat, sign in with `gh auth login` or `copilot login` and restart without `NO_CHAT=1`. You need a GitHub Copilot seat and network access for its SDK and model. The server listens on loopback and saves local chat history in `apps/dqm/data/chats/`.

For protected Fabric hosting and the optional shared Copilot relay, see [deployment](../rcm/FABRIC_DEPLOY.md).

## Scope and licences

The synthetic records come from the MITRE Synthea Coherent Data Set (CC BY 4.0). The code joins document facts and models additional evidence deterministically. The claims, NLP and external evidence tiers, subgroup differences, thresholds and scenarios are simulations, not an NLP service or measurements of any real hospital. CQL, FHIR and program examples are illustrative, not licensed specifications, certified results, clinical advice or submissions.

The application uses system fonts and [D3 7.9.0 (ISC)](assets/vendor/LICENSE-d3.txt). Application code is covered by the [repository licence](../../LICENSE).
