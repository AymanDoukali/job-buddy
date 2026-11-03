import type { ReactNode } from 'react';
import type { CvDraft } from '../../src/api/protocol';
import { Icon, type IconName } from '../../src/ui/Icon';
import { Alert, Badge, Collapsible, Progress } from '../../src/ui/kit';
import {
  IMPORTANCE_LABEL,
  LEVEL_LABEL,
  USE_LABEL,
  atsLine,
  atsState,
  sectionUses,
  skillsLines,
  summaryText,
  wordDiff,
} from './cv-format';

type Use = CvDraft['entries'][number]['bullets'][number]['use'];
type Summary = NonNullable<CvDraft['summary']>;
type Skills = NonNullable<CvDraft['skills']>;

/** What the AI understood of the posting, the angle it chose, and what your profile cannot answer. */
export function Understanding({ draft }: { draft: CvDraft }) {
  const { brief, strategy } = draft;
  if (!brief && !strategy) return null;
  return (
    <Collapsible title="How the AI read this posting" defaultOpen plain>
      <div className="stack-sm">
        {strategy?.source === 'master' && (
          <Alert tone="warn">The AI could not plan this CV, so your master&apos;s selection was kept.</Alert>
        )}
        {strategy?.angle && (
          <p>
            <strong>Angle.</strong> {strategy.angle}
          </p>
        )}
        {strategy && strategy.themes.length > 0 && (
          <ul className="points">
            {strategy.themes.map((t) => (
              <li key={t.name}>{t.name}</li>
            ))}
          </ul>
        )}
        {brief && (
          <>
            <p className="hint">
              {[brief.role_title, brief.seniority !== 'unknown' ? brief.seniority : '', brief.tone]
                .filter(Boolean)
                .join(' · ')}
            </p>
            <div className="chips">
              {brief.requirements.map((r) => (
                <span
                  key={r.id}
                  className={`chip${r.level === 'none' ? ' miss' : r.level === 'unmapped' ? '' : ' ok'}`}
                  title={`${LEVEL_LABEL[r.level] ?? r.level}${r.quote ? ` · “${r.quote}”` : ''}`}
                >
                  {r.term}
                  <small className="hint">{IMPORTANCE_LABEL[r.importance] ?? r.importance}</small>
                </span>
              ))}
            </div>
          </>
        )}
        {strategy && strategy.gaps.length > 0 && (
          <Alert tone="warn">
            <strong>Your profile cannot answer:</strong>
            <ul className="points">
              {strategy.gaps.map((g) => (
                <li key={g.requirement_id}>
                  {g.term} ({IMPORTANCE_LABEL[g.importance] ?? g.importance}): {g.note}
                </li>
              ))}
            </ul>
          </Alert>
        )}
      </div>
    </Collapsible>
  );
}

/** Which keywords of the posting the CV words, against your master. */
export function AtsCard({ ats }: { ats: NonNullable<CvDraft['ats']> }) {
  const pct = ats.must_total ? Math.round((100 * ats.must_in_cv) / ats.must_total) : 100;
  const tone = pct === 100 ? 'ok' : pct >= 60 ? 'warn' : 'bad';
  return (
    <Collapsible title="Keywords the posting looks for" defaultOpen plain>
      <div className="stack-sm">
        <p className="hint">{atsLine(ats)}</p>
        <Progress value={pct} tone={tone} />
        <div className="chips">
          {ats.items.map((i) => {
            const state = atsState(i);
            return (
              <span
                key={i.id}
                className={`chip${state === 'covered' ? ' ok' : ' miss'}`}
                title={
                  state === 'covered'
                    ? `Worded in: ${i.where.join(', ')}${i.in_master ? '' : ' (new compared with your master)'}`
                    : state === 'missing'
                      ? 'Your profile can back it, but this CV does not word it.'
                      : 'Not in your profile: it cannot be added.'
                }
              >
                {i.term}
                {state === 'covered' && !i.in_master && <small>new</small>}
              </span>
            );
          })}
        </div>
      </div>
    </Collapsible>
  );
}

/** The Profil or the Skills block: what is shown, the wording switch, and why a rewrite was refused. */
export function SectionView(props: {
  title: string;
  icon: IconName;
  section: Summary | Skills;
  use: Use;
  onUse: (use: Use) => void;
  children: ReactNode;
}) {
  const { section, use } = props;
  const uses = sectionUses(section);
  const refused = section.verification === 'rejected';
  return (
    <div className="cv-entry">
      <div className="cv-entry-head">
        <span className="entry-icon" aria-hidden="true">
          <Icon name={props.icon} size={14} />
        </span>
        <div className="grow">
          <strong>{props.title}</strong>
        </div>
        {uses.length > 1 && (
          <span className="mini-seg" role="group" aria-label={`${props.title} wording`}>
            {uses.map((u) => (
              <button key={u} type="button" aria-pressed={u === use} onClick={() => props.onUse(u)}>
                {USE_LABEL[u]}
              </button>
            ))}
          </span>
        )}
      </div>
      {props.children}
      {refused && (
        <Collapsible title={<span className="bad-text">Why the rewrite was refused</span>} plain>
          <ul className="points">
            {section.problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </Collapsible>
      )}
    </div>
  );
}

export function SummaryBody({ summary, use }: { summary: Summary; use: Use }) {
  const text = summaryText(summary, use);
  return (
    <>
      <p>{text}</p>
      {text !== summary.original && (
        <Collapsible title="What changed" plain>
          <p className="diff">
            {wordDiff(summary.original, text).map((part, i) => (
              <span key={i} className={`diff-${part.kind}`}>
                {part.text}{' '}
              </span>
            ))}
          </p>
        </Collapsible>
      )}
    </>
  );
}

export function SkillsBody({ skills, use }: { skills: Skills; use: Use }) {
  const lines = skillsLines(skills, use);
  const before = skillsLines(skills, 'original');
  return (
    <>
      <ul className="points">
        {lines.map((l) => (
          <li key={l}>{l}</li>
        ))}
      </ul>
      {skills.declared_only.length > 0 && use !== 'original' && (
        <p className="hint">
          <Badge tone="warn">declared only</Badge> {skills.declared_only.join(', ')}: no experience or project
          backs these yet.
        </p>
      )}
      {use !== 'original' && lines.join() !== before.join() && (
        <Collapsible title="Your master had" plain>
          <ul className="points">
            {before.map((l) => (
              <li key={l}>{l}</li>
            ))}
          </ul>
        </Collapsible>
      )}
    </>
  );
}

/** The reviewer's read of the finished CV: three scores and what it would still change. */
export function ReviewCard({ review }: { review: NonNullable<CvDraft['review']> }) {
  const tone = (n: number) => (n >= 75 ? 'ok' : n >= 55 ? 'warn' : 'bad');
  return (
    <Collapsible title="A recruiter's read of this CV" plain>
      <div className="stack-sm">
        <div className="row">
          {Object.entries(review.scores).map(([name, value]) => (
            <Badge key={name} tone={tone(value)}>
              {name} {value}
            </Badge>
          ))}
        </div>
        {review.summary && <p>{review.summary}</p>}
        {review.issues.length === 0 ? (
          <p className="hint">Nothing left to fix.</p>
        ) : (
          <ul className="points">
            {review.issues.map((i, n) => (
              <li key={`${i.target_id}-${n}`}>
                <Badge tone={i.fixed ? 'ok' : 'neutral'}>{i.fixed ? 'fixed' : i.kind.replace('_', ' ')}</Badge>{' '}
                <strong>{i.target_id}</strong> {i.instruction}
              </li>
            ))}
          </ul>
        )}
      </div>
    </Collapsible>
  );
}
