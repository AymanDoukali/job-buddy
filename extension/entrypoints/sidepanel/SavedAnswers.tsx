import { useCallback, useEffect, useState } from 'react';
import { send, type AnswerOut } from '../../src/api/protocol';
import { Icon } from '../../src/ui/Icon';
import { Alert, Button } from '../../src/ui/kit';

const shown = (a: AnswerOut) => (a.values.length > 0 ? a.values.join(', ') : (a.value ?? ''));

/** The answers Job Buddy remembers for application forms, with a way to forget each one. */
export function SavedAnswersCard() {
  const [answers, setAnswers] = useState<AnswerOut[] | null>(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    const res = await send({ type: 'answers:list' });
    if (res.ok) {
      setAnswers(res.answers);
      setError('');
    } else setError(res.message);
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const forget = async (id: number) => {
    const res = await send({ type: 'answers:delete', id });
    if (res.ok) await load();
    else setError(res.message);
  };

  return (
    <section className="card stack-sm">
      <h3 className="card-title">
        <Icon name="bookmark" size={15} /> Saved form answers
      </h3>
      <p className="hint">
        Answers you chose to remember on application forms (including sensitive questions, which Job Buddy never guesses).
        They stay on this computer and are never sent to an AI. Delete one to be asked again.
      </p>
      {error && <Alert tone="warn">{error}</Alert>}
      {answers && answers.length === 0 && <p className="hint">Nothing saved yet.</p>}
      <ul className="saved-answers">
        {answers?.map((a) => (
          <li key={a.id} className="row">
            <span className="grow">
              <strong>{a.label || a.topic}</strong>
              <span className="hint">
                {' '}
                → {shown(a)} {a.scope === 'topic' ? '(any form)' : ''}
              </span>
            </span>
            <Button size="sm" variant="ghost" icon="trash" iconOnly label={`Forget “${a.label || a.topic}”`} onClick={() => forget(a.id)} />
          </li>
        ))}
      </ul>
    </section>
  );
}
