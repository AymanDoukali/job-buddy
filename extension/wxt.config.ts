import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { defineConfig } from 'wxt';

const DEFAULT_PORT = '8765';

/**
 * The server port has one source: JOB_BUDDY_PORT, read from the environment or from server/.env
 * (the same setting the server uses). It is baked into the build, so rebuild after changing it.
 * Only this one value is read from the file; nothing else from it reaches the bundle.
 */
function serverPort(): string {
  const fromEnv = process.env.JOB_BUDDY_PORT?.trim();
  let port = fromEnv || '';
  const envFile = resolve(__dirname, '../server/.env');
  if (!port && existsSync(envFile)) {
    const line = readFileSync(envFile, 'utf-8')
      .split(/\r?\n/)
      .find((l) => /^\s*JOB_BUDDY_PORT\s*=/.test(l));
    port = line?.split('=')[1]?.trim().replace(/^["']|["']$/g, '') ?? '';
  }
  if (!port) return DEFAULT_PORT;
  if (!/^\d+$/.test(port) || Number(port) < 1 || Number(port) > 65535) {
    throw new Error(`JOB_BUDDY_PORT must be a port number (1-65535), got "${port}"`);
  }
  return port;
}

export default defineConfig({
  modules: ['@wxt-dev/module-react'],
  vite: () => ({
    define: { __JOB_BUDDY_PORT__: JSON.stringify(serverPort()) },
  }),
  manifest: {
    name: 'Job Buddy',
    description: 'Personal assistant to triage and apply to job listings. User-triggered, read-only.',
    action: { default_title: 'Open Job Buddy' },
    // Minimal permissions. `activeTab` + `scripting` let us read only the tab the user clicked on;
    // there are no site-wide host permissions and no content scripts declared in the manifest.
    permissions: ['sidePanel', 'storage', 'activeTab', 'scripting'],
    // Local companion server only (match patterns ignore the port).
    host_permissions: ['http://127.0.0.1/*'],
    content_security_policy: {
      extension_pages: "script-src 'self'; object-src 'self'",
    },
  },
});
