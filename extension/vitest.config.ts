import { defineConfig } from 'vitest/config';

// Extractors are pure DOM functions, so tests run in happy-dom without the WXT runtime.
export default defineConfig({
  test: { environment: 'happy-dom', include: ['test/**/*.test.ts'] },
});
