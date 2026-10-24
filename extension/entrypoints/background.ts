import type { Request } from '../src/api/protocol';
import { tokenItem } from '../src/api/storage';
import { checkStatus } from '../src/background/server';

export default defineBackground(() => {
  // Toolbar icon opens the side panel (Chrome/Edge).
  browser.sidePanel?.setPanelBehavior({ openPanelOnActionClick: true }).catch(console.error);

  browser.runtime.onMessage.addListener((req: Request, _sender, sendResponse) => {
    (async () => {
      switch (req.type) {
        case 'pair':
          await tokenItem.setValue(req.token.trim());
          return checkStatus();
        case 'unpair':
          await tokenItem.removeValue();
          return { ok: true };
        case 'status':
          return checkStatus();
      }
    })().then(sendResponse);
    return true; // keep the channel open for the async response
  });
});
