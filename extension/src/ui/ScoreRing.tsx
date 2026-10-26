type Verdict = 'strong' | 'good' | 'partial' | 'weak' | 'none';

/** Circular gauge for a 0-100 score; colour follows the verdict. `none` draws an empty ring with a dash. */
export function ScoreRing({
  score,
  verdict,
  size = 'lg',
  label,
  mark,
}: {
  score: number | null;
  verdict: Verdict;
  size?: 'sm' | 'lg';
  label?: string;
  /** Small suffix next to the number, e.g. "*" for an out-of-date score. */
  mark?: string;
}) {
  const px = size === 'lg' ? 64 : 38;
  const stroke = size === 'lg' ? 6 : 4;
  const r = (px - stroke) / 2;
  const c = 2 * Math.PI * r;
  const pct = score == null ? 0 : Math.max(0, Math.min(100, score));
  return (
    <span className={`ring ${verdict}`} style={{ width: px, height: px }} role="img" aria-label={label ?? `Score ${score ?? 'none'}`} title={label}>
      <svg width={px} height={px} viewBox={`0 0 ${px} ${px}`}>
        <circle className="track" cx={px / 2} cy={px / 2} r={r} fill="none" strokeWidth={stroke} />
        <circle
          className="arc"
          cx={px / 2}
          cy={px / 2}
          r={r}
          fill="none"
          strokeWidth={stroke}
          strokeDasharray={c}
          strokeDashoffset={c * (1 - pct / 100)}
        />
      </svg>
      <span className="num" style={{ fontSize: size === 'lg' ? 20 : 12 }}>
        {score == null ? '–' : score}
        {mark && <sup style={{ fontSize: 9 }}>{mark}</sup>}
      </span>
    </span>
  );
}
