import { useEffect, useState } from 'react';
import { autofillItem } from '../../src/api/storage';
import {
  DEFAULT_SETTINGS,
  SITE_DEFAULTS,
  SITE_LABELS,
  aiDraftsOn,
  siteAllowed,
  withSite,
  type AutofillSettings,
} from '../../src/apply/settings';
import type { Site } from '../../src/extractors/types';
import { Icon } from '../../src/ui/Icon';
import { Switch } from '../../src/ui/kit';

const SITES = Object.keys(SITE_LABELS) as Site[];

/** Where autofill may run. The user decides; nothing is injected into a page of a site that is off. */
export function AutofillSettingsCard() {
  const [settings, setSettings] = useState<AutofillSettings>(DEFAULT_SETTINGS);

  useEffect(() => {
    autofillItem.getValue().then(setSettings);
    return autofillItem.watch((v) => setSettings(v ?? DEFAULT_SETTINGS));
  }, []);

  const save = (next: AutofillSettings) => {
    setSettings(next);
    autofillItem.setValue(next);
  };

  return (
    <section className="card stack-sm">
      <h3 className="card-title">
        <Icon name="clipboard" size={15} /> Autofill
      </h3>
      <p className="hint">
        Job Buddy reads an application form only when you scan it, and fills it only after you review every value. It
        never submits a form. Choose where it may work.
      </p>
      <div className="row">
        <span className="grow">Autofill</span>
        <Switch label="Autofill" checked={settings.enabled} onChange={(enabled) => save({ ...settings, enabled })} />
      </div>
      <div className="row">
        <span className="grow">
          Let the AI draft answers to open questions
          <span className="hint">
            {' '}
            (motivation, cover letter; written only from your profile's facts, never your name or contact details, and checked
            before you see them)
          </span>
        </span>
        <Switch
          label="AI drafts"
          checked={aiDraftsOn(settings)}
          disabled={!settings.enabled}
          onChange={(aiDrafts) => save({ ...settings, aiDrafts })}
        />
      </div>
      <ul className="site-list">
        {SITES.map((site) => (
          <li key={site} className="row">
            <span className="grow">
              {SITE_LABELS[site]}
              {!SITE_DEFAULTS[site] && <span className="hint"> (off unless you turn it on: read-only by design)</span>}
            </span>
            <Switch
              label={`Autofill on ${SITE_LABELS[site]}`}
              checked={siteAllowed({ ...settings, enabled: true }, site)}
              disabled={!settings.enabled}
              onChange={(on) => save(withSite(settings, site, on))}
            />
          </li>
        ))}
      </ul>
    </section>
  );
}
