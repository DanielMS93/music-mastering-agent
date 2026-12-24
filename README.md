# Music mastering agent

A Claude Code agent plus a Python toolkit (`mst`) that masters unmastered mixes for release:
analysis, a JSON-described processing chain, loudness-matched blind A/B packs, release QC
and deliverables.

## Setup

```
curl -LsSf https://astral.sh/uv/install.sh | sh
uv sync
uv run pytest
```

Then open Claude Code in this folder and run `/master path/to/mix.wav`.

See `CLAUDE.md` for the toolkit commands and `knowledge/` for the mastering playbook and
delivery specs. The AAC codec check needs macOS (`afconvert`); `ffmpeg` is optional.
