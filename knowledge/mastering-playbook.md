# Mastering playbook

How to turn measurements into decisions. The numbers here are starting points drawn from
common mastering practice, not laws. The song and the references outrank this file.

## Principles

1. **Do no harm.** A master is the mix, finished. Every stage must fix a named problem or
   serve the stated intent. If you cannot say why a stage is there, remove it.
2. **Small moves.** Typical mastering EQ is 0.5 to 2 dB with wide Q. Typical bus compression
   is 1 to 2 dB of gain reduction. If a problem needs more than about 3 dB of EQ or
   compression, it is a mix problem: say so, and recommend the mix fix (stems or a revised
   bounce) rather than forcing it at the master.
3. **Loudness is a choice, not a goal.** Streaming services turn loud masters down. Extra
   limiting past the genre norm buys no playback loudness and costs punch.
4. **Compare at equal loudness, always.** Louder sounds better for about three seconds. Any
   judgement between versions happens on loudness-matched files (`mst ab`).
5. **You cannot hear.** You see spectra, loudness curves and meters. These catch technical
   faults reliably and tonal balance reasonably, but they cannot judge groove, emotion,
   distortion character, or whether the vocal sits right. Say what you measured, never what
   it "sounds like", and leave the final aesthetic call to the human's blind A/B.

## Reading the analysis

| Measurement | What it tells you | Typical for a healthy unmastered mix |
|---|---|---|
| Integrated LUFS | overall loudness | -24 to -14 |
| True peak | headroom left | below -1 dBTP; over 0 means clipped on export |
| PLR (true peak minus LUFS) | how dense or limited it already is | 12 to 18 dB. Under 9: already limited |
| Flat-top runs | clipped peaks | 0 |
| LRA | macro-dynamics between sections | 3 to 6 pop/EDM, 6 to 12 rock/acoustic, more for classical |
| Correlation (overall, p05) | mono compatibility | overall 0.3 to 0.9; p05 above 0 |
| Per-band correlation | where width lives | sub and bass near 1.0; highs can be wide |
| Mono fold loss | level lost in mono | 0 to -1.5 LU; worse than -3 is a problem |
| Band levels and tilt | tonal balance | only meaningful against references or between versions |
| Lead and tail | file edges | short lead-in, natural fade to silence |

Always look at the dashboard PNG (`--plot`): the spectrum shape and the short-term loudness
curve show things the summary numbers hide (a resonance spike, a section that collapses).

### When the mix is not ready

Stop and tell the user before mastering if you find any of:

- PLR under about 9 dB or flat-top runs: a limiter or clipper is already on the mix bus. Ask
  for a bounce without it, with peaks around -6 to -3 dBFS.
- True peak at or above 0 dBTP: clipped on export.
- Sample rate under 44.1 kHz, or a lossy source (MP3/AAC). You can still master it, but say
  that the result cannot exceed the source.
- Strongly negative correlation, or a mono fold loss beyond -3 LU.
- One band more than about 6 dB away from every reference.

You may proceed if the user wants to anyway; record the limitation in the session notes.

## Diagnosis to remedy

| Symptom in the data | Likely cause | First remedy |
|---|---|---|
| Energy below 25 to 30 Hz | rumble, DC | `highpass` 20 to 30 Hz, 12 dB/oct; `dc_remove` |
| Sub or bass 2+ dB over references | boomy low end | `low_shelf` or wide `bell` cut 60 to 120 Hz, 1 to 2 dB |
| Low-mid (200 to 500 Hz) bulge | mud, boxiness | `bell` 250 to 350 Hz, -1 to -2 dB, Q 0.8 to 1.2 |
| Upper-mid (2 to 5 kHz) over references | harsh | `bell` cut 1 to 2 dB, Q 1 to 1.5; if only loud parts, `multiband` on that band |
| Presence and air under references | dull | `high_shelf` 8 to 12 kHz, +0.5 to +2 dB |
| Presence peaks 6 to 9 kHz | sibilance | `multiband` band on 5 to 10 kHz, fast attack, 1 to 3 dB reduction |
| Sub/bass correlation under 0.6 | out-of-phase low end | `stereo` with `mono_below_hz` 80 to 150 |
| Side much lower than references in highs | narrow | `stereo` `width` 1.1 to 1.3 with `width_above_hz` 200+; re-check mono fold |
| Side high and mono fold worse than -2 LU | too wide | `stereo` `width` 0.8 to 0.95 |
| LRA much larger than references | sections too far apart | `compressor` ratio 1.3 to 2, slow attack, 1 to 2 dB GR |
| Bass dynamics uneven, limiter pumping | low end drives the limiter | `multiband` low band 2:1; `sidechain_hpf_hz` on the compressor |
| Crest factor high, limiter working hard for target | spiky transients | `clip` 1 to 2 dB into the peaks before the limiter |
| Thin, lacking density | needs harmonics | `saturate` drive 2 to 4 dB, mix 0.1 to 0.3 |
| L/R imbalance over 1 dB | lopsided mix | `stereo` `balance_db`, only if it is not an arrangement choice |

Prefer cuts to boosts. Prefer one wide band to three narrow ones. Mid/side EQ (`channel:
mid|side`) is a scalpel: for example brighten only the sides, or cut mud only in the mid.

## Chain order

A good default order, omitting what the track does not need:

1. `dc_remove`, then corrective `eq` (high-pass, cuts)
2. `match_eq` at a low amount, if references exist and the tonal gap is broad
3. `compressor` (glue) and/or `multiband`
4. tonal `eq` (shelves, gentle boosts) and `saturate`
5. `stereo`
6. `clip` (optional)
7. `limiter` (always last among processors)
8. `edges` (trim and fades)

Starting settings:

- **Glue compressor:** ratio 1.5, attack 30 ms, release 150 to 300 ms, knee 6 dB,
  `sidechain_hpf_hz` 80 to 120. Set the threshold from the measured loudness so gain reduction
  peaks at 1 to 2 dB: start near the mix's short-term max LUFS minus 3, render, read
  `max_gr_db`, adjust.
- **Fast material** (EDM, hip-hop) tolerates attack 10 to 30 ms. **Acoustic and vocal-led**
  material wants attack 30 ms or more and often no bus compression at all.
- **Limiter:** `lookahead_ms` 5, `release_ms` 80 to 150. Shorter release is louder but
  distorts bass; longer is cleaner but can pump.
- **match_eq:** `amount` 0.3 to 0.5, `max_boost_db`/`max_cut_db` 3. It corrects broad
  balance only. Where the references disagree with each other (spread over 2 to 3 dB), do
  not chase them.

## Loudness strategy

Typical integrated loudness of commercial releases (use the user's references when given):

| Style | LUFS integrated |
|---|---|
| Classical, ambient, film score | -23 to -16 |
| Jazz, folk, acoustic, singer-songwriter | -16 to -12 |
| Indie, rock, R&B, most pop | -12 to -9 |
| Modern pop, hip-hop, EDM, metal | -10 to -7 |

How to choose:

- With references: aim near their median, and never louder than the loudest reference.
- Without: pick the middle of the style range.
- Read the limiter report after every render. Peaks of 2 to 4 dB of gain reduction are
  ordinary. Over 6 dB at peaks, or over 3 dB for more than about 5% of the track, is where
  damage becomes likely: go back and control dynamics earlier (compressor, clip, low-band
  multiband) or lower the target.
- Compare PLR to the references. Landing 2+ dB under their PLR means you squeezed harder
  than the records the user admires.
- Default to offering three candidates that differ in one dimension the user cares about,
  most often loudness: conservative (about -14), balanced (genre middle), loud (genre top).

Ceiling: -1.0 dBTP by default. For masters louder than about -10 LUFS use -1.5 to -2.0,
because lossy encoding overshoots more on dense material. `mst qc` measures this directly
with real encoders: trust that over the rule of thumb.

## Working with references

- Ask for 2 to 3 commercial tracks in the same style that the user wants to sit beside.
  Lossless files if possible; lossy references roll off above 16 kHz, so ignore the top
  octave of the comparison then.
- A reference is a mastered record: compare tone, dynamics (PLR, LRA) and width, not level.
- Arrangement differences show up as spectral differences. A track with no bass guitar will
  not match one with an 808. Correct broad tilt, not every bump.

## Evaluating candidates

For each candidate check, in this order:

1. Render warnings and `mst qc` (hard failures first).
2. Limiter report (gain reduction) and PLR against references.
3. Tonal delta against references and against the mix: did each EQ move land where intended,
   and is the remaining delta inside about 2 dB across 60 Hz to 10 kHz?
4. LRA against the mix: did macro-dynamics survive (a drop of more than 2 to 3 LU needs a
   reason)?
5. Stereo: correlation, low-band correlation, mono fold.
6. The dashboard PNG, to catch anything the numbers missed.

Then build the blind, loudness-matched A/B pack and give the user a short listening guide:
low end on small speakers and in mono, vocal or lead presence, transient punch on the
loudest chorus, harshness at high volume, the quietest passage, the first and last second.

## Albums and EPs

Master tracks in one session folder. Loudness between tracks is set by feel, not equal LUFS:
a ballad should sit 1 to 3 LU under the loud songs. Keep tonal balance and ceiling
consistent, and compare every track against the same anchor track.
