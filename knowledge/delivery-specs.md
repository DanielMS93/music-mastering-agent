# Delivery specifications

Platform policies change. Treat the figures below as the working defaults, and check the
distributor's current upload requirements before the user submits.

## What to deliver

One master serves all streaming platforms. Do not make per-platform loudness versions.

| File | Use |
|---|---|
| 24-bit WAV at the session sample rate | primary upload wherever 24-bit is accepted; required for hi-res tiers |
| 16-bit / 44.1 kHz WAV, dithered | CD, and distributors that require 16/44.1 |
| MP3 320 kbps | previews and sharing only, never the distribution upload |

`mst deliver` writes all three plus a QC record and the mastering report.

## Hard requirements (QC fails otherwise)

- True peak at or below the ceiling (default -1.0 dBTP).
- No inter-sample overs after lossy encoding (AAC, Ogg Vorbis, MP3 round trips stay under
  0 dBTP).
- Sample rate 44.1 kHz or higher. Never upsample a lower-rate source to pass this.
- Stereo, with identical channel lengths.

## Loudness normalization on playback

| Platform | Reference level | Behaviour |
|---|---|---|
| Spotify | -14 LUFS | turns loud tracks down; turns quiet tracks up only as far as -1 dBTP headroom allows |
| Apple Music (Sound Check) | -16 LUFS | turns down and up |
| YouTube | -14 LUFS | turns down only |
| Tidal | -14 LUFS | turns down only |
| Amazon Music | -14 LUFS | turns down |
| Deezer | -15 LUFS | turns down |

Consequences: a -8 LUFS master and a -14 LUFS master play at the same loudness on Spotify,
and the -14 one keeps 6 dB more peak. A master quieter than the reference level simply
plays quieter on turn-down-only platforms. Listeners can also switch normalization off, and
radio, DJs, downloads and CDs have none, which is why genre-typical loudness still matters.

## Other formats

- **Apple Digital Masters:** 24-bit source, at the highest native sample rate, with headroom
  for encoding (true peak at or below -1 dBTP) and no clipping after AAC encoding. The
  `mst qc` AAC check uses Apple's own encoder.
- **Vinyl:** needs a separate master: little or no limiting, low end mono below about
  150 Hz, controlled sibilance, sides sequenced with gaps. Flag this to the user rather
  than sending the streaming master to a cutting engineer.
- **CD (DDP):** 16-bit / 44.1 kHz, plus track gaps, ISRC and CD-Text. This toolkit makes the
  audio files, not the DDP image.
- **Club / DJ:** WAV or AIFF; mono-compatible low end matters more than anywhere else.

## Metadata the user must supply to the distributor

Title, artist, ISRC (the distributor can assign one), songwriter and publisher credits,
explicit flag, artwork (commonly 3000 x 3000 px). WAV files do not carry these reliably;
they are entered at upload.

## File edges

- A lead-in of 10 to 50 ms of silence before the first transient, and a first sample at
  silence (no click).
- The ending fades or decays to silence; no cut-off reverb tails.
- No long silence at the head (over 0.5 s) or tail (over about 2 s).
