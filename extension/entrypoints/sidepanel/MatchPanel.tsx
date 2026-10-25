import { useCallback, useEffect, useState } from 'react';
import { send, type MatchOut } from '../../src/api/protocol';
import { PREF_LABEL, STATUS_ICON, VERDICT_LABEL, evidenceLabels, formatCost, staleReason } from './match-format';

type Props = { jobId: number; onScored?: () => void };

/** Score of one job against the profile: loads the stored one, scores on a click. */
export function MatchPanel({ jobId, onScored }: Props) {
  const [match, setMatch] = useState<MatchOut | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [added, setAdded] = useState<string[]>([]); // skills added to the profile from this panel

  const load = useCallback(async () => {
    const res = await send({ type: 'match:get', jobId });
    if (res.ok) setMatch(res.match);
    else setError(res.message);
    setLoaded(true);
  }, [jobId]);

  useEffect(() => {
    setMatch(null);
    setError('');
    setAdded([]);
    setLoaded(false);
    load();
  }, [load]);

  const score = async (force: boolean) => {
    setBusy(true);
    setError('');
    const res = await send({ type: 'match:run', jobId, force });
    if (res.ok) {
      setMatch(res.match);
      onScored?.();
    } else {
      setError(res.message);
    }
    setBusy(false);
  };

  const addSkill = async (skill: string) => {
    setError('');
    const res = await send({ type: 'profile:add-skill', skill });
    if (!res.ok) return setError(res.message);
    setAdded((a) => [...a, skill]);
    onScored?.(); // the profile changed: saved-job scores are now out of date
  };

  const needsScoring = !match || match.stale;
  return (
    <section className="match">
      {match && <MatchResult m={match} added={added} onAdd={addSkill} />}
      {loaded && (
        <button onClick={() => score(!needsScoring)} disabled={busy} className={needsScoring ? '' : 'secondary'}>
          {busy ? 'Scoring…' : needsScoring ? 'Score this job' : 'Score again'}
        </button>
      )}
      {busy && (
        <p className="hint">
          Calls the AI (embeddings and two chat requests): usually 10–30 seconds. Your job text and profile (without
          name, email or phone) are sent to Eden AI.
        </p>
      )}
      {error && <p className="warn-box">{error}</p>}
    </section>
  );
}

type SkillProps = { added: string[]; onAdd: (skill: string) => void };

function MatchResult({ m, added, onAdd }: { m: MatchOut } & SkillProps) {
  const stale = staleReason(m);
  return (
    <div className="match-result">
      {stale && <p className="warn-box">{stale}</p>}
      <div className="score-head">
        <span className={`score-badge ${m.verdict}`}>{m.score}</span>
        <div>
          <strong>{VERDICT_LABEL[m.verdict]}</strong>
          <div className="hint">
            Base {m.base_score}
            {m.penalty > 0 && ` − ${m.penalty} for preferences`}
            {m.capped && ' · capped by a deal-breaker'}
          </div>
        </div>
      </div>
      {m.rubric.summary && <p className="summary">{m.rubric.summary}</p>}

      <ul className="parts">
        {m.components.map((c) => (
          <li key={c.key}>
            <span>{c.label}</span>
            <span className="bar" aria-hidden>
              <span style={{ width: `${c.score ?? 0}%` }} />
            </span>
            <span className="hint">{c.score == null ? 'n/a' : `${c.score} · ${Math.round(c.weight * 100)}%`}</span>
          </li>
        ))}
      </ul>

      {m.rubric.strengths.length > 0 && (
        <Points title="Strengths" points={m.rubric.strengths} evidence={m.evidence} tone="ok-text" />
      )}
      {m.rubric.dropped_ungrounded > 0 && (
        <p className="hint">
          {m.rubric.dropped_ungrounded} claimed strength(s) hidden: they pointed to nothing in your profile.
        </p>
      )}
      {m.rubric.gaps.length > 0 && <Points title="Gaps" points={m.rubric.gaps} evidence={m.evidence} />}
      {m.rubric.red_flags.length > 0 && (
        <div>
          <h3>Red flags</h3>
          <ul className="points">
            {m.rubric.red_flags.map((f) => (
              <li key={f} className="bad-text">
                {f}
              </li>
            ))}
          </ul>
        </div>
      )}

      <Skills m={m} added={added} onAdd={onAdd} />

      <div>
        <h3>Your preferences</h3>
        <ul className="prefs">
          {m.preferences
            .filter((p) => p.status !== 'n/a')
            .map((p) => (
              <li key={p.key} title={p.status}>
                <span className={`pref-icon ${p.status}`}>{STATUS_ICON[p.status]}</span>
                <span>
                  <strong>{PREF_LABEL[p.key]}</strong> {p.detail}
                  {p.penalty > 0 && <span className="hint"> (−{p.penalty})</span>}
                </span>
              </li>
            ))}
        </ul>
      </div>

      <details>
        <summary>Most similar parts of your profile</summary>
        <ul className="points">
          {m.similarity.top_items.map((t) => (
            <li key={t.id}>
              {t.label} <span className="hint">cosine {t.cosine.toFixed(3)}</span>
            </li>
          ))}
        </ul>
        {m.similarity.mean_top_cosine != null && (
          <p className="hint">Mean of the top {m.similarity.top_items.length}: {m.similarity.mean_top_cosine}</p>
        )}
      </details>

      <p className="hint">
        Profile v{m.profile_version} · {m.models.chat} + {m.models.embedding} · {formatCost(m.cost_usd)}
      </p>
    </div>
  );
}

function Points({
  title,
  points,
  evidence,
  tone,
}: {
  title: string;
  points: MatchOut['rubric']['strengths'];
  evidence: Record<string, string>;
  tone?: string;
}) {
  return (
    <div>
      <h3 className={tone}>{title}</h3>
      <ul className="points">
        {points.map((p) => (
          <li key={p.text}>
            {p.text}
            {p.evidence_ids.length > 0 && <div className="hint">{evidenceLabels(p.evidence_ids, evidence)}</div>}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Skills({ m, added, onAdd }: { m: MatchOut } & SkillProps) {
  const c = m.coverage;
  const any = c.required_matched.length + c.required_missing.length + c.nice_matched.length + c.nice_missing.length;
  if (!any) return <p className="hint">The AI found no specific skills in this posting.</p>;

  /** A skill the job wants and the profile lacks, with a "+" to add it once the user confirms they have it. */
  const missing = (skill: string, required: boolean) =>
    added.includes(skill) ? (
      <span key={skill} className="chip ok" title="Added to your profile">
        ✓ {skill} (added)
      </span>
    ) : (
      <span key={skill} className={`chip ${required ? 'miss' : ''}`} title="Not found in your profile">
        {required && '✗ '}
        {skill}
        <button
          className="chip-add"
          onClick={() => onAdd(skill)}
          aria-label={`Add ${skill} to my skills`}
          title="I have this skill: add it to my profile"
        >
          +
        </button>
      </span>
    );

  return (
    <div>
      <h3>Skills the job asks for</h3>
      <div className="chips">
        {c.required_matched.map((s) => (
          <span key={s.skill} className="chip ok" title={`${s.via === 'text' ? 'Mentioned in' : 'Listed in'}: ${evidenceLabels(s.evidence_ids, m.evidence)}`}>
            ✓ {s.skill}
          </span>
        ))}
        {c.required_missing.map((s) => missing(s, true))}
      </div>
      {(c.nice_matched.length > 0 || c.nice_missing.length > 0) && (
        <>
          <div className="hint">Nice to have</div>
          <div className="chips">
            {c.nice_matched.map((s) => (
              <span key={s.skill} className="chip ok">
                ✓ {s.skill}
              </span>
            ))}
            {c.nice_missing.map((s) => missing(s, false))}
          </div>
        </>
      )}
      {added.length > 0 && (
        <p className="hint">
          Added to “Added from job matches” in your profile (move them in Edit profile). Score again to include them.
        </p>
      )}
      {c.required_missing.length + c.nice_missing.length > added.length && (
        <p className="hint">Use + only for skills you really have: they go into your profile and your CVs.</p>
      )}
    </div>
  );
}
