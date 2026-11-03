import type { ServerStatus } from '../../src/api/protocol';
import { Icon } from '../../src/ui/Icon';
import { Button, Collapsible } from '../../src/ui/kit';
import { AiConnection } from './AiConnection';
import { AutofillSettingsCard } from './AutofillSettings';
import { SavedAnswersCard } from './SavedAnswers';
import { Debug } from './Debug';
import type { Tone } from './App';

type Props = {
  status: ServerStatus | null;
  tone: Tone;
  text: string;
  tabId: number | null;
  onUnpair: () => void;
};

export function SettingsTab({ status, tone, text, tabId, onUnpair }: Props) {
  return (
    <div className="stack">
      <section className="card stack-sm">
        <h3 className="card-title">
          <Icon name="user" size={15} /> Your profile
        </h3>
        <p className="hint">
          Your profile is the only source for matching and CV tailoring. Edit it, and import your master CV, on the full page.
        </p>
        <Button icon="external" onClick={() => browser.runtime.openOptionsPage()}>
          Edit profile &amp; master CV
        </Button>
      </section>

      <section className="card stack-sm">
        <h3 className="card-title">
          <Icon name="plug" size={15} /> Server
        </h3>
        <p className={`status ${tone}`}>
          <span className="dot" /> {text}
        </p>
        {status?.auth === 'ok' && (
          <>
            <Button variant="danger" size="sm" onClick={onUnpair} className="self-start">
              Unpair this browser
            </Button>
            <p className="hint">You will need the pairing token again to reconnect.</p>
          </>
        )}
      </section>

      <AiConnection />

      <AutofillSettingsCard />

      <SavedAnswersCard />

      <Collapsible title={<><Icon name="wrench" size={15} /> Advanced</>} plain>
        <Debug tabId={tabId} />
      </Collapsible>
    </div>
  );
}
