import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { send, type MatchOut } from '../../src/api/protocol';
import { Icon } from '../../src/ui/Icon';
import { Alert, Badge, Button, Collapsible, Progress, Spinner } from '../../src/ui/kit';
import { ScoreRing } from '../../src/ui/ScoreRing';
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

  if (!loaded) {
    return (
      <p className="row hint">
        <Spinner /> Loading…
      </p>
    );
  }

  const needsScoring = !match || match.stale;
  return (
    <section className="stack" aria-live="polite">
      {match ? (
        <MatchResult m={match} added={added} onAdd={addSkill} onRescore={() => score(true)} busy={busy} />
      ) : (
        <div className="empty">
          <span className="icon-wrap">
            <Icon name="target" size={22} />
          </span>
          <strong>Not scored yet</strong>
          <p className="hint">
            Compares this posting with your profile: skills, experience, relevance and your preferences, with the
            reasons.
          </p>
        </div>
      )}
      {needsScoring && (
        <Button variant="primary" block icon="sparkles" busy={busy} onClick={() => score(!needsScoring)}>
          {busy ? 'Scoring…' : match ? 'Score again' : 'Score this job'}
        </Button>
      )}
      {busy && (
        <p className="hint">
          Calls the AI (embeddings and two chat requests): usually 10–30 seconds. Your job text and profile (without
          name, email or phone) are sent to Eden AI.
        </p>
      )}
      {error && <Alert tone="error">{error}</Alert>}
    </section>
  );
}

type SkillProps = { added: string[]; onAdd: (skill: string) => void };

function Block({ title, tone, icon, children }: { title: ReactNode; tone?: 'ok' | 'bad' | 'warn'; icon?: 'check' | 'alert' | 'x'; children: ReactNode }) {
  return (
    <section className={`block${tone ? ` block-${tone}` : ''}`}>
      <h3 className="block-title">
        {icon && <Icon name={icon} size={14} />}
        {title}
      </h3>
      {children}
    </section>
  );
}

function MatchResult({
  m,
  added,
  onAdd,
  onRescore,
  busy,
}: { m: MatchOut; onRescore: () => void; busy: boolean } & SkillProps) {
  const stale = staleReason(m);
  return (
    <div className="stack">
      {stale && <Alert tone="warn">{stale}</Alert>}

      <div className="match-hero">
        <ScoreRing score={m.score} verdict={m.verdict} label={`${VERDICT_LABEL[m.verdict]}, ${m.score} out of 100`} />
        <div className="grow">
          <strong className={`verdict ${m.verdict}`}>{VERDICT_LABEL[m.verdict]}</strong>
          <div className="hint">
            Base {m.base_score}
            {m.penalty > 0 && ` − ${m.penalty} for confirmed mismatches`}
            {m.capped && ` · capped at ${m.cap} by a confirmed deal-breaker (would be ${m.score_before_cap})`}
          </div>
        </div>
        {!m.stale && (
          <Button variant="ghost" size="sm" iconOnly icon="refresh" label="Score again" busy={busy} onClick={onRescore} />
        )}
      </div>

      {m.notes.map((n) => (
        <Alert key={n} tone="warn">
          {n}
        </Alert>
      ))}
      {m.rubric.summary && <p className="summary">{m.rubric.summary}</p>}

      <Components m={m} />
      <p className="hint">{experienceText(m.experience)} · internships and work-study included.</p>

      {m.rubric.strengths.length > 0 && (
        <Block title="Strengths" tone="ok" icon="check">
          <ul className="points">
            {m.rubric.strengths.map((s) => (
              <li key={s.text}>
                {s.text}
                {s.quote && <div className="quote">“{s.quote}”</div>}
                <div className="hint">{evidenceLabels(s.evidence_ids, m.evidence)}</div>
              </li>
            ))}
          </ul>
        </Block>
      )}
      {m.rubric.dropped_ungrounded > 0 && (
        <p className="hint">
          {m.rubric.dropped_ungrounded} claimed strength(s) hidden: they cited nothing real in your profile, or a quote
          that is not in it.
        </p>
      )}
      {m.rubric.gaps.length > 0 && (
        <Block title="Gaps" tone="warn" icon="alert">
          <ul className="points">
            {m.rubric.gaps.map((g) => (
              <li key={g.requirement + g.text}>
                <strong>{g.requirement}</strong> <Badge tone={g.status === 'confirmed' ? 'bad' : 'neutral'}>{g.severity}</Badge>
                <div>{g.text}</div>
                <div className={g.status === 'confirmed' ? 'bad-text hint' : 'hint'}>
                  {GAP_STATUS_LABEL[g.status]}
                  {g.evidence_ids.length > 0 && ` — ${evidenceLabels(g.evidence_ids, m.evidence)}`}
                </div>
              </li>
            ))}
          </ul>
        </Block>
      )}
      {m.rubric.red_flags.length > 0 && (
        <Block title="Red flags" tone="bad" icon="x">
          <ul className="points">
            {m.rubric.red_flags.map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
        </Block>
      )}

      <Skills m={m} added={added} onAdd={onAdd} />
      <Preferences m={m} />

      <Collapsible title="How this score was built">
        <Dimensions m={m} />
        <h3>Most similar parts of your profile</h3>
        <ul className="points">
          {m.similarity.top_items.map((t) => (
            <li key={t.id}>
              {t.label} <span className="hint">cosine {t.cosine.toFixed(3)}</span>
            </li>
          ))}
        </ul>
        <p className="hint">Your skills list is not compared here: skill coverage already counts it.</p>
        <p className="hint">
          Profile v{m.profile_version} · {m.models.chat} + {m.models.embedding} · {formatCost(m.cost_usd)}
        </p>
      </Collapsible>
    </div>
  );
}

function Components({ m }: { m: MatchOut }) {
  return (
    <div className="stack-sm">
      <h3>Score breakdown</h3>
      <ul className="parts">
        {m.components.map((c) => (
          <li key={c.key} title={c.description}>
            <div className="parts-head">
              <span>{c.label}</span>
              <span className="hint">
                <strong className="num">{c.score == null ? 'n/a' : c.score}</strong> · {weightText(c)}
              </span>
            </div>
            <Progress value={c.score ?? 0} tone={c.score == null ? undefined : c.score >= 70 ? 'ok' : c.score >= 40 ? 'warn' : 'bad'} />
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
    <>
      <h3>AI assessment ({m.rubric.fit})</h3>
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
    </>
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
    <Block title="Skills the job asks for">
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
    </Block>
  );
}

function Preferences({ m }: { m: MatchOut }) {
  const shown = m.preferences.filter((p) => p.status !== 'n/a');
  if (!shown.length) return null;
  return (
    <Block title="Your preferences">
      <ul className="prefs">
        {shown.map((p) => (
          <li key={p.key} title={STATUS_HELP[p.status]}>
            <span className={`pref-icon ${p.status}`}>{STATUS_ICON[p.status]}</span>
            <span className="grow">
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
    </Block>
  );
}
