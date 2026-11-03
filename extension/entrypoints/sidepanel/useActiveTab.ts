import { useEffect, useState } from 'react';

async function activeTabId(): Promise<number | null> {
  const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
  return tab?.id ?? null;
}

/** The id of the tab the user is looking at, kept current as they switch tabs. */
export function useActiveTab() {
  const [tabId, setTabId] = useState<number | null>(null);
  useEffect(() => {
    const update = () => activeTabId().then(setTabId);
    update();
    browser.tabs.onActivated.addListener(update);
    return () => browser.tabs.onActivated.removeListener(update);
  }, []);
  return tabId;
}
