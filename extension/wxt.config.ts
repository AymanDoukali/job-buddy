import { defineConfig } from 'wxt';

export default defineConfig({
  modules: ['@wxt-dev/module-react'],
  manifest: {
    name: 'Job Buddy',
    description: 'Personal assistant to triage and apply to job listings. User-triggered, read-only.',
    action: { default_title: 'Open Job Buddy' },
    // Minimal permissions. Site host permissions are added per feature, in later steps.
    permissions: ['sidePanel', 'storage'],
    // Local companion server only (match patterns ignore the port).
    host_permissions: ['http://127.0.0.1/*'],
    content_security_policy: {
      extension_pages: "script-src 'self'; object-src 'self'",
    },
  },
});
