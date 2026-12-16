# DJ notes: what the pros do, and what MyDJ does with it

Two sources fed this: the transition and set chapters of *Rock The Dancefloor* (Steps Three and
Four), and the manuals of the big DJ tools (rekordbox and CDJ, VirtualDJ, Serato, djay, dj.studio).
Each rule says whether MyDJ already follows it, follows it since 0.5.0, or still needs work.

## Transitions (the book, Step Three)

| Rule | MyDJ |
| --- | --- |
| Mix on phrases: B's first beat lands on A's phrase line | Already: phrase grid, `mid_phrase` audit |
| A beatmix lasts at least one phrase (4, 8 or 16 bars) | **0.5.0**: blends no longer drop to 2 bars unless 4 bars would run past 14 s |
| Bassline swap: B's bass stays out until its bassline arrives, then swap on a bar line | Already: `bass_swap`, low EQ swap at B's low end entry |
| Beatmix where one track is only drums, not two melodic sections | **0.5.0**: plain blends and bass swaps score down when two full choruses or drops overlap, up when one side is an intro, outro or breakdown (filter swaps may still layer full parts) |
| Avoid two kick drums together for long | Already: the low EQ swap keeps one bassline at a time |
| The fade: a quick drop, then a slow tail, done within the phrase | Already: power curves land on the bar line |
| End to end into a track that starts with a bang | Already: `cut` and `roll_drop` onto B's drop |
| Tempo beatmix within about 4% | Already: tempo fit gates the synced moves |
| Filters are the most used effect, everything else less is more | Already: filter swap and filter out are core moves, showpieces are spaced out |
| Loops sparingly; a short loop of the next track as a tease | Already: loop ration per mood, teaser move |

## Set programming (the book, Step Four)

| Rule | MyDJ |
| --- | --- |
| Warm up at or below mid energy, climb in small steps | Already: the auto order starts low (first three songs average -0.47 on the energy scale) |
| One real peak, not full intensity all night | Already: the energy peaks about 60% in |
| Ease down at the end instead of a last peak | Already: the last song sits below the peak (-0.14 against +0.37) |
| A new choice every 3 to 6 minutes | Already: play length per mood |
| Track songs that clear the floor | Already: thumbs up and down change future plans |
| When something goes wrong, never stop the music | Already: the engine falls back to a safe move, no dead air |

## Ideas from the pro tools

1. **Phrase aligned mix points** (rekordbox phrase analysis, dj.studio). Done: structure labels
   and the phrase grid decide where A leaves and B lands.
2. **Separate in and out points per song** (rekordbox Mix Point Link). Partly: the deck shows IN and
   OUT. Next: let the user drag them and keep the edit.
3. **Remember hand edits per pair** (VirtualDJ Automix Editor). Partly: ratings are kept per pair.
   Next: keep the chosen move and its bars for that pair, ranked above the planner's guess.
4. **Stem routing in the blend** (djay Neural Mix, VirtualDJ stems). Done: voices move on their own
   schedule, drums only moves exist.
5. **Echo on the outgoing vocal only** (Serato Stem FX). Done: echo outs act on A's voice.
6. **Tempo strategy from the BPM gap** (djay Automix). Done: synced moves for close tempos, bends
   and loops for medium gaps, cuts and echoes for far ones.
7. **Blend length from intro and outro length** (dj.studio). Partly: length comes from the mood
   and style, with a one phrase minimum. Next: stretch to 16 or 32 bars when both songs have long
   beat only sections.
8. **Snap every trigger to the grid** (Serato and rekordbox quantize). Done: pads, FX and the
   soundboard follow the mapped grid and the real output speed.
9. **Preview a transition before it plays** (VirtualDJ). Done: the judge renders and scores each one.
10. **Lock finished transitions** (dj.studio). Partly: judge scores of unchanged pairs are kept when
    songs are added. Next: keep their plans fixed too.

## Measured in 0.5.0

* Over 30 auto sets of 8 songs (210 transitions, seed 33), the phrase rule and the layering rule
  cut hand-overs off A's phrase line from 20.0 to 16.2 per 100 and all off-phrase transitions from
  30.0 to 26.7 per 100. Showpieces, chorus into chorus jumps and long intros stayed the same.
* A book shaped energy arc (breather before halfway, peak at two thirds, ease down) was tried and
  left out: the current order already warms up, peaks and comes down, and the new curve pushed the
  peak late and cost chorus into chorus jumps (11.4 to 9.5 per 100).

* Key confidence now compares the best key with the best key that is two or more steps away on the
  Camelot wheel, instead of with its own relative key. Over 431 analysed songs the median rose from
  0.103 to 0.143, and songs whose key counted as unknown fell from 17.4% to 12.5%.
