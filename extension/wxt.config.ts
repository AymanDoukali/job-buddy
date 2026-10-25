import { defineConfig } from 'wxt';

export default defineConfig({
  modules: ['@wxt-dev/module-react'],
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
