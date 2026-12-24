# Music mastering agent

A Claude Code agent plus a Python toolkit (`mst`) that masters unmastered mixes for release:
analysis, a JSON-described processing chain, loudness-matched blind A/B packs, release QC
and deliverables.

## Setup

On a new machine (macOS or Debian/Ubuntu), one line installs everything, including `uv` and
Claude Code, into `~/music-mastering-agent`:

```
curl -fsSL https://raw.githubusercontent.com/DanielMS93/music-mastering-agent/main/bootstrap.sh | bash
```

Then open Claude Code in this folder and run `/master path/to/mix.wav`.

See `CLAUDE.md` for the toolkit commands and `knowledge/` for the mastering playbook and
delivery specs. The AAC codec check needs macOS (`afconvert`); `ffmpeg` is optional.
