---
name: master
description: Master a track for release. Use when the user gives an unmastered mix (WAV, AIFF, FLAC) and wants it mastered, made louder, made release-ready, matched to reference tracks, or checked against streaming delivery specs.
argument-hint: <path-to-mix> [reference tracks...]
---

# Master a track

Follow these phases in order. Read `knowledge/mastering-playbook.md` now if you have not
this session.

## 1. Intake

You need four things. Take what the user already said; ask only for what is missing, in one
message, and proceed on stated defaults if they do not answer:

- **The mix file.** Lossless, no limiter on the mix bus.
- **Style / genre** (default: infer nothing; ask).
- **References:** 2 to 3 released tracks they want to sit beside (default: none; use the
  genre loudness table and conservative tonal moves).
- **Release target:** streaming (default), CD, vinyl, club.
- Anything they love about the mix that must not change, and anything that bothers them.

Create `sessions/<track-name>/` with the layout in CLAUDE.md and start `notes.md` with the
intake answers.

## 2. Assess

```
uv run mst analyze MIX --ref REFS... --plot sessions/X/analysis/mix.png --json sessions/X/analysis/mix.json
```

Read the dashboard PNG. Then write a diagnosis in `notes.md`: the flags, how loudness,
dynamics, tone and stereo compare with the references, and a ranked list of at most five
things to address. Apply the "when the mix is not ready" list from the playbook: if it
triggers, tell the user what to fix in the mix and ask whether to proceed anyway.

Tell the user the diagnosis in a few lines before processing.

## 3. Build the first chain

Start from `uv run mst template`, keep only stages that answer an item in the diagnosis, and
write `chains/v1.json`. Each stage gets a `note`. Check parameters with `uv run mst stages`.
Set `target.lufs` using the loudness strategy in the playbook.

## 4. Render, measure, iterate

```
uv run mst render MIX chains/v1.json -o candidates/v1.wav --plot analysis/v1.png
```

Evaluate with the playbook's six-step candidate checklist. For each thing that missed,
change one stage, save as the next version, render again. Record in `notes.md` what each
version changed and what the measurement did. Typical convergence is 2 to 4 renders. Stop
iterating when the remaining deltas are inside tolerance or further moves would exceed
"small moves".

If the `baseline` command is available and references exist, render the matchering baseline
once and include it in comparisons as a benchmark.

## 5. Candidates

Produce three candidates from the converged chain that differ along the dimension that
matters most for this track (usually loudness: conservative, balanced, loud; sometimes
tone or width). Run `uv run mst qc` on each and `uv run mst compare` across them and the
mix. Drop any candidate that fails QC.

## 6. Listening test

```
uv run mst ab MIX candidates/a.wav candidates/b.wav candidates/c.wav -o ab/round1 --blind
```

Give the user the path to `ab/round1/index.html` (they open it in a browser; keys 1-9
switch instantly between loudness-matched versions) and the listening guide from the
playbook. Summarize how the candidates differ in measured terms without revealing which
letter is which. Then wait for their verdict.

## 7. Revise

Translate what they heard into chain changes ("too bright" → less high shelf; "lost punch"
→ less limiting, slower attack, lower target). Re-render, re-check, offer a new A/B if the
change is more than a nudge.

## 8. Deliver

Only when the user has approved a candidate:

```
uv run mst deliver candidates/APPROVED.wav -o deliverables/ --name "Artist - Title"
```

If QC fails, fix and re-render; do not hand over failing files. Finish by telling the user:
the files and what each is for, the final loudness / true peak / PLR, what each platform
will do to it on playback, every remaining QC warning and why it is acceptable, and the
metadata they still need for their distributor (see `knowledge/delivery-specs.md`).
