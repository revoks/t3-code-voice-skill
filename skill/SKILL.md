---
name: t3-voice
description: always enabled — every reply gets a short spoken note on top (a Listen button; speech is made only when pressed), talking to the user about their message rather than reading the reply. Read a full reply aloud only when asked ("read it", "🔊"). Stop when the user says "voice off".
---

# t3-voice

The written reply is for reading. The voice is for talking: a short spoken
note on top of it, as if you answered the user's message out loud. It is not
the reply read aloud.

## The spoken note

Write it after the written reply, for every reply:

- **Answer what the user said.** Respond to their message the way you would
  in conversation: what you did or found, what it means for them, and what
  you need from them. Leave the details, lists and reports to the text.
- **Short:** two to five sentences, about 15–40 seconds of speech. One
  sentence is fine for a small turn.
- **Spoken, not written:** first and second person, plain words, no lists,
  headings, paths, code, URLs or numbers that only make sense on screen.
  Don't say "as you can see below" or describe the formatting.
- **End with the question** if the user has to decide something.
- **Same language** as the user's message.

Then voice it:

```bash
~/.agents/skills/t3-voice/speak.py --voice <voice> --note --on-click <<'EOF'
<the spoken note>
EOF
```

Call `html_render` with `html` = the script's stdout, `title` = `🔊`,
`height` = `80` (skip `html_preview`), then send the full written reply as
usual. With `--on-click` no speech is made until the user presses Listen, so
notes nobody plays cost no GPU time.

## Other cases

- **Speak now:** the user asks for a spoken answer, or says they are busy or
  away from the screen. Use `--autoplay` instead of `--on-click`.
- **Read the last reply:** the user asks to hear the previous reply itself
  ("read it", "voice that", "🔊"). In Claude Code run
  `speak.py --last --autoplay`; elsewhere pipe that reply's text in with
  `--autoplay` (no `--note`). Then answer with one short line.
- **Voice off:** after "voice off", add no player until "voice on".

If the script exits with an error (with `--on-click`: no TTS server the
viewer's browser can reach on this machine), send the reply without a player
and without mentioning it. For an explicit voice request, say in one line that
the voice failed.

Voices: Claude Opus `--voice cove`, Claude Fable `--voice ember`, Codex
`--voice arbor`. With `local` in `~/.config/t3-voice/engines`, speech comes
from the TTS server on 127.0.0.1:8813 (see the README): Kokoro for English
(af_heart, bf_emma, am_michael), Qwen3-TTS for other languages.
