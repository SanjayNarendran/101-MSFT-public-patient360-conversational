# Coding Command Center

This demo compares the diagnoses, procedures and charges on a simulated encounter with the evidence in its chart.
Open **Worklist**, choose a patient and expand a finding to read the supporting text and dated rules. A reviewer
can query a simulated clinician, correct codes and preview a replacement claim. Nothing is submitted to a payer.

Contoso Health and its three example Carolina campuses are fictional. The scenarios use public payment benchmarks,
including provider numbers to look up rates. Patient histories, providers, bills, payer behaviour, rollout dates
and hospital volumes are simulated. The five charts cover an inpatient stay and follow-up, observation after an
emergency visit, outpatient surgery, pregnancy and delivery, and a newborn.

## Offline coding demo

Use this path when the computer can reach GitHub, PyPI and npm but not CMS or the other data publishers.
The included [DuckDB snapshot](../../data/coding-demo.duckdb) is 5.3 MiB. It contains the five simulated charts,
26 findings, 49 notes and transcripts, and 42 precomputed claim selections. The Changes calendar spans January
2025 through December 2028 as known on **23 December 2026**. Of the 34 items with 2028 effective dates,
33 are expected and one is proposed. These are not final 2028 codes, rates or payment rules.

**Agent instructions:** Use a **fresh clone** with Python 3.12 and Node 22.12+ (22.x) or 24. Skip the full
build below, all numbered pipeline steps and any CMS, Java, Copilot or Fabric setup. Do not set `CCC_DB` to
this file. It supplies the existing web clients, not the live pricing engine.

```bash
git clone --depth 1 https://github.com/SanjayNarendran/101-MSFT-public-patient360-conversational.git coding-demo
cd coding-demo
python3.12 -m venv .venv
.venv/bin/python -m pip install duckdb==1.5.6
.venv/bin/python scripts/restore_coding_demo.py
npm --prefix apps/coding/web ci --no-audit --no-fund
npm --prefix apps/patient360 ci --legacy-peer-deps --no-audit --no-fund
```

Skip the first two lines if already in a fresh clone. The [restore script](../../scripts/restore_coding_demo.py)
verifies the download and expands the tables, document text and web assets once. It refuses to replace existing
data. For a repeat demo, just start the two clients. Use a separate clone for a full online build.

**Terminal 1**, from the repository root:

```bash
VITE_DATA=fixtures VITE_SNAPSHOT_LABEL="23 Dec 2026" npm --prefix apps/coding/web run dev -- --host 127.0.0.1 --port 8774 --strictPort
```

**Terminal 2**, from the same root:

```bash
VITE_CCC_OFF=1 npm --prefix apps/patient360 run dev:local -- --host 127.0.0.1 --port 5178 --strictPort
```

On Windows, use `py -3.12 -m venv .venv` and `.venv\Scripts\python.exe`. In PowerShell, set the variables
before the corresponding `npm` command (`$env:VITE_DATA='fixtures'; $env:VITE_SNAPSHOT_LABEL='23 Dec 2026'`
in terminal 1, `$env:VITE_CCC_OFF='1'` in terminal 2).

Open [Coding Command Center](http://127.0.0.1:8774/#/worklist), select a finding and follow its link to
[Patient 360](http://127.0.0.1:5178). You can also click **Code mismatches** in the patient list to read
the chart evidence and preview a supported claim selection. Approvals and submissions are simulated in the
browser. Live recalculation, data refresh, chat, source websites and imaging are outside this snapshot.

For direct analysis, open the file read-only. `changes` holds the calendar, `p360.p360_coding_finding` the
findings, and `clarity`, `documents` and `p360` the chart tables. `assets` contains the compressed display
files. Only the prepared demo outputs are included, not the build database, publisher archives, grouper
software, model caches or licensed codebooks. See [References and terms](#references-and-terms).

## Build from a fresh checkout

Run from the repository root on macOS or Linux. Use Python 3.12, Node 22.12+ (22.x) or 24 and a JDK 17 with
`java`, `javac` and `jar`. Set `JAVA_HOME` or `CCC_JAVA_HOME` to the JDK directory. On Homebrew:

```bash
brew install python@3.12 node@22 openjdk@17
export PATH="$(brew --prefix node@22)/bin:$PATH"
export CCC_JAVA_HOME="$(brew --prefix openjdk@17)"
```

Review the [reference terms](#references-and-terms) first. Create `.venv` only if absent. The first build downloads
the reference files. The second command generates the Contoso charts, population, findings, actions and changes
without sending notes to a model. It uses deterministic text rules when there are no previously saved answers.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r apps/coding/requirements.txt
.venv/bin/python apps/coding/build/all.py --only reference
.venv/bin/python apps/coding/build/all.py --skip reference -- --offline
.venv/bin/python apps/coding/build/export_p360.py
(cd apps/coding/web && npm ci && npm run check)
CCC_JOBS=0 CCC_CHANGEWATCH=0 .venv/bin/python apps/coding/server/server.py
```

Open **http://127.0.0.1:8774**. Check `/api/health` for `"status":"ok"` and `/api/findings?scope=demo`
for open findings. Try **Changes** and **Rules and sources**. On subsequent starts, run just the last command.
`npm run dev` in `apps/coding/web` serves the development client on port 5179 with a proxy to 8774.
Stop the server before regenerating data. Repeat the reference step after a failed download; it reuses completed
files under `apps/coding/data/reference/`. Leave `apps/coding/data/` and the generated JSON out of Git.

The scripted notes are in `scenarios/templates/`. The build derives the charts and checks the quoted text, groups
the claims using the CMS grouper, and prices them from the downloaded files. Tests verify the reference cases,
challenge set, transitions, claim math and the merge into Patient 360. Run them **after** the build:

```bash
.venv/bin/python -m pytest -q apps/coding/tests scripts/tests
```

The [reader](ccc/reader/README.md) can use GitHub Copilot instead of local rules. Only with the user's permission
and a Copilot seat, run `build_reader.py` without `--offline` in `apps/coding/build/` to send **simulated** text to
the configured model. It can make many requests. Rebuild findings, actions and exports after changing reader mode.
Leave background checks off for a reproducible demo.

## Patient 360 integration

1. Build the Patient 360 index first, following [local setup](../../docs/setup.md#local-setup-without-fabric) or
   [step 9](../../docs/setup.md#9-stage-6-patient-360-and-ask-optional) for a Fabric workspace. Keep the local
   Bronze copy. The standalone command center also runs without Patient 360.
2. With the Coding server stopped, run the commands below. Repeat after rebuilding the index with `24` or
   regenerating the coding findings. The export uses the local Clarity keys; `33` merges only the demo rows,
   adds the notes and transcripts, updates the index and checks every citation.

   ```bash
   .venv/bin/python apps/coding/build/export_p360.py
   .venv/bin/python scripts/33_patient360_coding.py
   CCC_JOBS=0 CCC_CHANGEWATCH=0 .venv/bin/python apps/coding/server/server.py
   ```

3. In a second terminal, generate claim previews and run Patient 360. Generating the previews uses a temporary
   database copy. No approvals are saved on the server.

   ```bash
   .venv/bin/python apps/coding/build/claim_snapshot.py
   (cd apps/patient360 && npm ci --legacy-peer-deps && npm run dev:local -- --host 127.0.0.1)
   ```

4. At **http://127.0.0.1:5178**, check that the first five demo patients have **Code mismatches**. Open one
   to see the Coding tab, its episodes, encounters, codes, evidence, actions and claims. Check the link from a
   finding in Worklist back to the patient. Append `&ccc=off` to a Coding tab URL to test the snapshot; use
   `&ccc=on` to return to the live server. Restart the server with `CCC_PORT` and set `VITE_CCC_URL` and
   `VITE_CCC_APP_URL` in Patient 360 if 8774 is already occupied. For another Patient 360 port, set
   `P360_BASE_URL` on the server and `VITE_P360_BASE` when building the Coding client.

## Optional Fabric hosting

Use only a dedicated demo workspace. The local build command below reads the running Coding server and writes
`apps/coding/fabric-app/dist/` and the local web build. It needs neither an active capacity nor a Fabric login.
The snapshot includes simulated encounters, rules and actions. Changes in the hosted app stay in the browser;
**Reset the demo** clears them.

```bash
.venv/bin/python apps/coding/deploy_fabric.py build
(cd apps/coding/fabric-app && npm run preview)  # http://127.0.0.1:5182
```

For deployment, select the [named environment](../../docs/setup.md#32-the-environments-settings), complete
workspace step `03` and sign in with the Rayfin CLI. If connecting both apps, publish Patient 360 once first
so the snapshot has its address. Rebuild the snapshot after its address changes. With user approval:

```bash
.venv/bin/python apps/coding/deploy_fabric.py deploy
```

To enable the tab in the **hosted patient record**, complete the public OneLake steps through `24 --fabric`,
then repeat the local integration above. A workspace built with the earlier 32-bit Clarity encounter IDs must
reload those tables using the current `05_onelake_load.py` first. That step replaces tables; confirm with the
workspace owner before reloading. Keep the Patient 360 local server running on 5178 for the SQL comparison.
Review the preview and confirm the target before writing:

```bash
.venv/bin/python scripts/33_patient360_coding.py --fabric --dry-run
.venv/bin/python scripts/33_patient360_coding.py --fabric
.venv/bin/python scripts/27_patient360_app.py
```

`33` merges the demo rows into native Delta tables in `Bronze_Clarity` and `Bronze_ClinicalDocuments`, writes
the coding tables in `Patient360` and compares SQL results with the local records. The check uses Azure CLI,
`npx tsx` and Patient 360's installed function dependencies. `27` picks up the coding lakehouse and hosted app
address from the environment's state. Run it again after either address changes. The tab works from the
generated claim previews in Fabric. Keep generated state, redirects, local settings and snapshots private.

## References and terms

Use only synthetic charts. The rules, comparisons and suggested actions are for education, not professional
coding guidance, claims submission or regulatory reporting.

- The build reads [CMS MS-DRGs and Medicare Code Editor](https://www.cms.gov/medicare/payment/prospective-payment-systems/acute-inpatient-pps/ms-drg-classifications-and-software),
  [physician fee schedules](https://www.cms.gov/medicare/payment/fee-schedules/physician/pfs-relative-value-files),
  ICD-10-CM/PCS, HCPCS, inpatient and outpatient pricing, risk adjustment files, Federal Register notices,
  NC Medicaid rates, CDC and AHRQ materials. The [code set](ccc/refdata/sources.py) and [pricing](ccc/drg/sources.py)
  catalogs list the downloads, including the CMS Java dependencies. The local reference manifest records hashes.
- Review each publisher's terms. If a source requires a licence or acceptance, the person running the demo must
  obtain it themselves. Do not redistribute downloaded code sets, software, licensed content or reference extracts.
  CPT is copyright American Medical Association. The examples use identifiers and the project's own short labels;
  the repository does not ship the AMA descriptor database or licensed edit tables.
- Code uses the [repository licence](../../LICENSE). The [Fira fonts](web/src/kit/fonts/FiraSans-OFL.txt) use the
  SIL Open Font License. Real payer and publisher names identify public references, not endorsements or customers.
