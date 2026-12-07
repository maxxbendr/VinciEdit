// DaVinci Resolve's round reset arrow, next to a setting. Dimmed while the setting is untouched.
export default function Reset({ on, what, to }: { on: boolean; what: string; to: () => void }) {
  return (
    <button type="button" className="adv-reset" disabled={!on} title={`Reset ${what}`} aria-label={`Reset ${what}`}
      onClick={(e) => { e.preventDefault(); e.stopPropagation(); to(); }} onDoubleClick={(e) => e.stopPropagation()}>
      <svg viewBox="0 0 16 16"><path d="M3.200 2.800v3.600h3.600M3.500 6.200A5.200 5.200 0 1 1 2.900 9.200" /></svg>
    </button>
  );
}
