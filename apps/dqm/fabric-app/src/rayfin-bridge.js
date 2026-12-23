// Rayfin bridge for the Fabric-hosted Healthcare DQM app.
// Bundled into dist/assets/rayfin-bridge.js and loaded before assets/js/chat.js in Fabric builds only.
import { RayfinClient, resolveRayfinConfig } from '@microsoft/rayfin-client';
import { ensureSignedInWithFabric, initEmbeddedAuth } from '@microsoft/rayfin-auth-provider-fabric';

let client = null;
let options = null;

const usable = (session) => session && session.isAuthenticated && !session.isAnonymous;

async function start() {
  const resolved = await resolveRayfinConfig({});
  if (!resolved.baseUrl || !resolved.publishableKey) return false;
  client = new RayfinClient({
    baseUrl: resolved.baseUrl,
    publishableKey: resolved.publishableKey,
    authStorage: true,
    runtimeConfig: resolved.runtimeConfig,
  });
  const { workspaceId, itemId, portalUrl } = client.runtimeConfig || {};
  if (!workspaceId || !itemId || !portalUrl) return false;
  options = { workspaceId, projectId: itemId, fabricPortalUrl: portalUrl, returnOrigin: window.location.origin };
  if (await initEmbeddedAuth(client.auth, options)) return true;
  if (usable(client.auth.getSession())) return true;
  if (client.auth.getSession().isAnonymous) await client.auth.signOut();
  if (client.auth.hasRefreshToken()) {
    try {
      await client.auth.refreshSession();
      if (usable(client.auth.getSession())) return true;
    } catch {
      // Offer the explicit Fabric sign-in button in chat.js
    }
  }
  return false;
}

let ready = start().catch((err) => {
  console.warn('[dqm-rayfin-bridge]', err);
  return false;
});

window.RayfinBridge = {
  get ready() {
    return ready;
  },
  async signIn() {
    await ready;
    if (!client) throw new Error('This app is not configured for Fabric sign-in.');
    await ensureSignedInWithFabric(client.auth, options);
    ready = Promise.resolve(true);
  },
  async call(name, args) {
    if (!(await ready)) throw new Error('Sign in with your Fabric account first.');
    const fn = client.functions[name];
    if (!fn) throw new Error(`The app has no function ${name}.`);
    return fn.invoke(args === undefined ? undefined : args, { timeoutMs: 60000 });
  },
};
