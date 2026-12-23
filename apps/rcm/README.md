# Revenue Cycle

Contoso Health is fictional. The simulation links synthetic visits to billing, claims, denials, collections and work queues. Payer names are real; the simulated contracts, behavior and scores are not statements about those payers. Actions and letters are demonstrations, not instructions to bill, collect or contact anyone.

## Run locally

From the repository root, create the Python 3.12 `.venv` and install `requirements.txt` as in [setup](../../docs/setup.md). Use the **local outputs** of scripts `01`, `02`, `08` and `11` (`11_generate_documents.py --no-upload` is sufficient). These include the Synthea encounters, Clarity CSVs, patient and imaging crosswalks, and clinical documents. The dashboard does not download pixels, query a tenant or require the research pipelines.

```bash
.venv/bin/python apps/rcm/build_rcm_data.py
NO_CHAT=1 .venv/bin/python apps/rcm/copilot/server.py
```

Open `http://127.0.0.1:8773/`. Try **Briefing**, **Explore** → a total → an account, or **Reports** → Excel. To enable **Ask Copilot** and Quick chat, restart without `NO_CHAT=1` after `gh auth login` or `copilot login`. This needs a Copilot seat and network access for the SDK and model. Keep the server on loopback. Local chat history is in `apps/rcm/data/chats/`.

The build simulates about 1.9 million accounts and trains scikit-learn models. Allow several minutes and run it separately from other large builds. Optional downloads from CMS, HealthCare.gov and the MITRE Synthea Coherent Data Set (CC BY 4.0) are cached in `data/raw/`. Use `--offline` to use only cached references, approximate weights and simulated payer assignments where needed. **Overview → Where the data comes from** shows availability. See [build/public.py](build/public.py) for the publisher files.

The builder writes `apps/rcm/data/rcm.duckdb`, `assets/{data,accounts,explore}.js`, `assets/js/icons.js` and `data/generated/rcm/clarity/*.parquet` (repository root). Stop the server before rebuilding. The main pipeline writes the corresponding EHR inputs directly to OneLake as Delta. This app uses a local snapshot, not a live semantic model.

## Checks and hosting

`/healthz` should report `"db": true`. For a browser regression check, install Chrome and `playwright` in the project `.venv`, then run against the same build and local server:

```bash
.venv/bin/python apps/rcm/slop_check.py
.venv/bin/python apps/rcm/tests/baseline.py capture
.venv/bin/python apps/rcm/tests/baseline.py check
```

The baseline is local and ignored. Use `--only console,kpis,operations,explore` for a shorter run.

For optional protected Fabric hosting, see [Fabric deployment and shared relay](FABRIC_DEPLOY.md). The app uses system fonts, [D3 7.9.0 (ISC)](assets/vendor/LICENSE-d3.txt) and [Fluent System Icons (MIT)](assets/icons/NOTICE.md). Application code is covered by the [repository licence](../../LICENSE).
