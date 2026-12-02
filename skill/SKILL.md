---
name: t3-voice
description: Read replies aloud on request. Use when the user asks to hear a reply ("read it aloud", "voice it", "listen", "🔊"), asks for voice answers ("voice on"), or says they are away from the screen. Don't voice replies otherwise.
---

# t3-voice

Voice is on demand: speech takes GPU time, and most replies are read, not
heard. Voice a reply only when one of these applies:

- **Read the last reply:** the user asks to hear the previous reply ("read it",
  "voice that", "🔊"). Voice that reply, not a new one: in Claude Code run
  `speak.py --last --autoplay`; elsewhere pipe the previous reply's text in.
  Then answer with one short line, not the reply again.
- **Voice this answer:** the request itself asks for a spoken answer, or the
  user says they are busy or away from the screen. Voice the reply with
  `--autoplay`.
- **Voice on:** the user says "voice on" (or similar). Voice every reply in
  this thread, without `--autoplay`, until they say "voice off".

Paths, URLs and code blocks are not read aloud, so write files as named links:
`[SKILL.md](/abs/path/SKILL.md)`.

1. Write the reply as usual.
2. Pipe the exact text into the script:

   ```bash
   ~/.agents/skills/t3-voice/speak.py --voice <voice> [--autoplay] <<'EOF'
   <the reply, verbatim>
   EOF
   ```

3. Call `html_render` with `html` = the script's stdout, `title` = `🔊`,
   `height` = `80`. Skip `html_preview`.
4. Send the same text as your final reply. The player sits above it.

Without `--autoplay` the player is a quiet "Listen" button; with it, playback
starts on its own.

If the script fails, send the reply as text with one line saying the voice
failed.

Voices: Claude Opus `--voice cove`, Claude Fable `--voice ember`, Codex
`--voice arbor`. With `local` in `~/.config/t3-voice/engines`, speech comes
from the TTS server on 127.0.0.1:8813 (see the README); Qwen3-TTS maps these
voices to its speakers Ryan, Serena and Aiden.
