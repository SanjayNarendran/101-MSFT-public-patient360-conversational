# Optional Fabric hosting for Revenue Cycle and Digital Quality Measures

Use the [setup guide](../../docs/setup.md), a named environment (`COHORT_ENV` or `config/.cohort-env`) and Node 22. Set `NODE_HOME` if needed, for example `/opt/homebrew/opt/node@22` on macOS. Run the [Revenue Cycle](README.md) or [Digital Quality Measures](../dqm/README.md) builder first. All commands below run from the repository root.

## Build and publish

`build` installs the locked npm dependencies if absent, compiles the ticket function and produces `fabric-app/dist/`. It does not call Fabric. Choose either dashboard:

```bash
.venv/bin/python apps/rcm/deploy_fabric.py build
.venv/bin/python apps/dqm/deploy_fabric.py build
```

To publish, the named environment must have `FABRIC_TENANT_ID` in `config/settings.<name>.env` and a workspace ID from setup step `03` in `data/state.<name>.json`. Resume the capacity, sign in to the correct Azure subscription and tenant, and ensure you can create Fabric apps and functions. Rayfin prompts for sign-in as needed.

```bash
.venv/bin/python apps/rcm/deploy_fabric.py app
.venv/bin/python apps/dqm/deploy_fabric.py app
```

Each command builds and runs `rayfin up`, configures the app's own redirect origin and checks deployment status. Open the address saved under `rcm_app.url` or `dqm_app.url` in the environment's state. Hosting is protected with Fabric sign-in. The published charts read a static snapshot, not live queries against OneLake. Publishing alone does not enable chat or Revenue Cycle's server-side row detail.

## Optional shared relay

The relay serves Digital Quality Measures under `/api` and Revenue Cycle under `/rcm/api`. Both use the **same access boundary**: share these apps only with an audience allowed to see both synthetic datasets. Build both databases before deploying the relay. Do not use real patient data.

1. Provide an Azure Container Registry and a **dedicated** Azure Container App with HTTPS external ingress, one replica maximum and permission to pull images from that registry. Do not reuse a Discovery or Patient 360 Container App. Use the Azure prerequisites in [setup §8](../../docs/setup.md); an existing Container Apps environment and registry can be shared. You need the Azure CLI with `containerapp`, permission to run ACR builds and update this app, and permission to read its ticket key.
2. Register a GitHub OAuth App for this relay. Use the Container App's HTTPS origin as homepage and append `/auth/github/callback` for its callback. Each viewer needs GitHub Copilot access. In the Container App's **Secrets** settings store `github-client-secret` and `chat-ticket-key` (a new random secret of at least 32 bytes). Never put secret values in a settings file, browser bundle or command line.
3. Add these non-secret settings to `config/settings.<name>.env`:

   ```dotenv
   RCM_DQM_RESOURCE_GROUP=<resource-group>
   RCM_DQM_CONTAINER_APP=<dedicated-container-app>
   RCM_DQM_REGISTRY=<registry-name>
   RCM_DQM_GITHUB_CLIENT_ID=<oauth-client-id>
   ```

4. Connect the desired apps **before** deploying the relay. This supplies the relay URL to each ticket function and transfers the key to Rayfin via stdin. The relay allows only the connected origins in this environment.

   ```bash
   .venv/bin/python apps/rcm/deploy_fabric.py app --with-chat
   .venv/bin/python apps/dqm/deploy_fabric.py app --with-chat
   .venv/bin/python apps/rcm/deploy_fabric.py relay
   ```

The last command builds a Linux image in ACR from the two synthetic DuckDB files and allowlisted Python sources, updates the Container App on port 8080 and checks `/healthz` for both databases. The relay uses per-viewer GitHub sign-in; sessions are in memory and hosted history stays in the browser. Test **Ask** and **Explore** after sign-in. Rebuild and republish the apps **and** relay after a data refresh, keeping `--with-chat` on connected apps. Set minimum replicas to zero and pause capacity when finished.

Only `rayfin-template.yml` is versioned. Settings, generated function config, the working `rayfin.yml` with hosting redirects, build outputs, chat history and deployment state stay out of Git.
