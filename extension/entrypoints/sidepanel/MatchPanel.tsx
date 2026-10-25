import { useCallback, useEffect, useState } from 'react';
import { send, type MatchOut } from '../../src/api/protocol';
import {
  BASIS_LABEL,
  GAP_STATUS_LABEL,
  LEVEL_LABEL,
  LEVEL_MARK,
  PREF_LABEL,
  STATUS_HELP,
  STATUS_ICON,
  VERDICT_LABEL,
  evidenceLabels,
  experienceText,
  formatCost,
  similarityNote,
  staleReason,
  weightText,
} from './match-format';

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
            {m.penalty > 0 && ` − ${m.penalty} for confirmed mismatches`}
            {m.capped && ` · capped at ${m.cap} by a confirmed deal-breaker (would be ${m.score_before_cap})`}
          </div>
        </div>
      </div>
      {m.notes.map((n) => (
        <p key={n} className="warn-box">
          {n}
        </p>
      ))}
      {m.rubric.summary && <p className="summary">{m.rubric.summary}</p>}

      <Components m={m} />
      <Dimensions m={m} />
      <p className="hint">{experienceText(m.experience)} · internships and work-study included.</p>

      {m.rubric.strengths.length > 0 && (
        <div>
          <h3 className="ok-text">Strengths</h3>
          <ul className="points">
            {m.rubric.strengths.map((s) => (
              <li key={s.text}>
                {s.text}
                {s.quote && <div className="quote">“{s.quote}”</div>}
                <div className="hint">{evidenceLabels(s.evidence_ids, m.evidence)}</div>
              </li>
            ))}
          </ul>
        </div>
      )}
      {m.rubric.dropped_ungrounded > 0 && (
        <p className="hint">
          {m.rubric.dropped_ungrounded} claimed strength(s) hidden: they cited nothing real in your profile, or a
          quote that is not in it.
        </p>
      )}
      {m.rubric.gaps.length > 0 && (
        <div>
          <h3>Gaps</h3>
          <ul className="points">
            {m.rubric.gaps.map((g) => (
              <li key={g.requirement + g.text}>
                <strong>{g.requirement}</strong> · {g.severity}
                <div>{g.text}</div>
                <div className={g.status === 'confirmed' ? 'bad-text hint' : 'hint'}>
                  {GAP_STATUS_LABEL[g.status]}
                  {g.evidence_ids.length > 0 && ` — ${evidenceLabels(g.evidence_ids, m.evidence)}`}
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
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
      <Preferences m={m} />

      <details>
        <summary>Most similar parts of your profile</summary>
        <ul className="points">
          {m.similarity.top_items.map((t) => (
            <li key={t.id}>
              {t.label} <span className="hint">cosine {t.cosine.toFixed(3)}</span>
            </li>
          ))}
        </ul>
        <p className="hint">Your skills list is not compared here: skill coverage already counts it.</p>
      </details>

      <p className="hint">
        Profile v{m.profile_version} · {m.models.chat} + {m.models.embedding} · {formatCost(m.cost_usd)}
      </p>
    </div>
  );
}

function Components({ m }: { m: MatchOut }) {
  return (
    <div>
      <ul className="parts">
        {m.components.map((c) => (
          <li key={c.key} title={c.description}>
            <span>{c.label}</span>
            <span className="bar" aria-hidden>
              <span style={{ width: `${c.score ?? 0}%` }} />
            </span>
            <span className="hint">{c.score == null ? 'n/a' : `${c.score}`}</span>
            <span className="hint weight">{weightText(c)}</span>
          </li>
        ))}
      </ul>
      <p className="hint">
        Semantic relevance only says how close the posting is to your CV&apos;s wording: it is not a match percentage.{' '}
        {similarityNote(m.similarity)}
      </p>
    </div>
  );
}

function Dimensions({ m }: { m: MatchOut }) {
  return (
    <details>
      <summary>How the AI assessment ({m.rubric.fit}) was scored</summary>
      <ul className="points">
        {m.rubric.dimensions.map((d) => (
          <li key={d.key}>
            <strong>{d.label}</strong> {d.score} <span className="hint">· weight {Math.round(d.weight * 100)}%</span>
            <div>{d.reason}</div>
            <div className="hint">
              {d.grounded ? evidenceLabels(d.evidence_ids, m.evidence) : 'Cites nothing in your profile: score capped'}
            </div>
          </li>
        ))}
      </ul>
    </details>
  );
}

function Skills({ m, added, onAdd }: { m: MatchOut } & SkillProps) {
  const c = m.coverage;
  const any = c.required_matched.length + c.required_undocumented.length + c.nice_matched.length + c.nice_undocumented.length;
  if (!any) return <p className="hint">The AI found no specific skills in this posting.</p>;

  const matched = (s: MatchOut['coverage']['required_matched'][number]) => (
    <span
      key={s.skill}
      className={`chip ok level-${s.level}`}
      title={[LEVEL_LABEL[s.level], s.snippet ? `“${s.snippet}”` : '', evidenceLabels(s.evidence_ids, m.evidence)]
        .filter(Boolean)
        .join(' — ')}
    >
      {LEVEL_MARK[s.level]} {s.skill}
    </span>
  );

  /** Not documented: the profile does not say. "+" lets the user document a skill they really have. */
  const undocumented = (skill: string, required: boolean) => {
    if (added.includes(skill))
      return (
        <span key={skill} className="chip ok" title="Added to your profile">
          ✓ {skill} (added)
        </span>
      );
    if (c.contradicted.includes(skill))
      return (
        <span key={skill} className="chip miss" title="Your profile says you lack this skill">
          ✗ {skill} (your profile says no)
        </span>
      );
    return (
      <span key={skill} className={`chip ${required ? 'miss' : ''}`} title="Not documented in your profile">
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
  };

  const open = c.required_undocumented.length + c.nice_undocumented.length;
  return (
    <div>
      <h3>Skills the job asks for</h3>
      <div className="chips">
        {c.required_matched.map(matched)}
        {c.required_undocumented.map((s) => undocumented(s, true))}
      </div>
      {(c.nice_matched.length > 0 || c.nice_undocumented.length > 0) && (
        <>
          <div className="hint">Nice to have</div>
          <div className="chips">
            {c.nice_matched.map(matched)}
            {c.nice_undocumented.map((s) => undocumented(s, false))}
          </div>
        </>
      )}
      <p className="hint">● used in an experience or project · ◐ only in a skills list · ○ only in summary/education</p>
      {open > 0 && (
        <p className="hint">
          Undocumented means your profile does not say, not that you lack the skill. Use + only for skills you really
          have: they go into your profile and your CVs.
        </p>
      )}
      {added.length > 0 && (
        <p className="hint">
          Added to “Added from job matches” in your profile (move them in Edit profile). Score again to include them.
        </p>
      )}
    </div>
  );
}

function Preferences({ m }: { m: MatchOut }) {
  const shown = m.preferences.filter((p) => p.status !== 'n/a');
  if (!shown.length) return null;
  return (
    <div>
      <h3>Your preferences</h3>
      <ul className="prefs">
        {shown.map((p) => (
          <li key={p.key} title={STATUS_HELP[p.status]}>
            <span className={`pref-icon ${p.status}`}>{STATUS_ICON[p.status]}</span>
            <span>
              <strong>{PREF_LABEL[p.key]}</strong> {p.detail}
              {p.penalty > 0 && <span className="hint"> (−{p.penalty})</span>}
              {p.caps_score && p.status === 'mismatch' && <span className="hint"> (caps the score)</span>}
              {BASIS_LABEL[p.basis] && p.status !== 'ok' && (
                <span className="hint"> · decided by {BASIS_LABEL[p.basis]}</span>
              )}
              {p.evidence && <div className="quote">“{p.evidence}”</div>}
            </span>
          </li>
        ))}
      </ul>
      <p className="hint">✓ compatible · ✗ confirmed, counted · ≈ possible, not counted · ? job does not say</p>
    </div>
  );
}
