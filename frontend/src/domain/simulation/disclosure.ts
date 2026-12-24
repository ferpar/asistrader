import type { Reveal, RevealInstrument } from './types'

/**
 * What a revealed Simulation's Reveal discloses about what its Player saw:
 * the instrument behind each alias and the date of each session. Before the
 * Reveal (or when it failed) nothing is disclosed: every lookup is null, so
 * the review shows exactly what the Player saw.
 */
export interface Disclosure {
  /** Whether anything is disclosed. */
  revealed: boolean
  /** The instrument a label stood for: an alias's ("Instrument 17", "Benchmark A") or a Symbol's own. */
  instrument(label: string | null): RevealInstrument | null
  /** The date of a session counted from the start (0). */
  date(session: number): string | null
}

const NOTHING: Disclosure = { revealed: false, instrument: () => null, date: () => null }

export function disclosure(reveal: Reveal | null): Disclosure {
  if (!reveal || reveal.status !== 'ready') return NOTHING
  const byLabel = new Map<string, RevealInstrument>()
  for (const i of [...reveal.instruments, reveal.benchmark]) {
    byLabel.set(i.symbol, i)
    if (i.alias) byLabel.set(i.alias, i)
  }
  const dates = new Map(reveal.sessions.map((s) => [s.session, s.date]))
  return {
    revealed: true,
    instrument: (label) => (label === null ? null : byLabel.get(label) ?? null),
    date: (session) => dates.get(session) ?? null,
  }
}
