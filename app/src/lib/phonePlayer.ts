// What the phone's dashboard and lock screen need from whatever is playing: the live set on the
// PC, or a deck saved on this phone.

import type { DeckPlan, Timeline, TransitionPlan } from "./engine";
import type { VizSource } from "./viz/signal";

export type PlayerDeck = Omit<DeckPlan, "path">;
export type PlayerTimeline = { duration: number; decks: PlayerDeck[]; transitions: TransitionPlan[]; queue?: Timeline["queue"] };

export interface PhonePlayer {
  readonly timeline: PlayerTimeline | null;
  /** The set time being heard. */
  readonly t: number;
  readonly playing: boolean;
  readonly speed: number;
  toggle(): void;
  skip(dir: 1 | -1): void;
  seek(t: number): void;
  source: VizSource;
}

/** The song leading the mix at t. */
export function deckAt(tl: PlayerTimeline | null, t: number): PlayerDeck | null {
  if (!tl?.decks.length) return null;
  let cur = tl.decks[0];
  for (const d of tl.decks) if (d.start <= t) cur = d;
  return cur;
}
