---
name: t3-voice
description: always enabled — put a Listen button on every reply (speech is made only when pressed), and read replies aloud when asked ("read it", "voice it", "🔊") or when the user is away from the screen. Stop when the user says "voice off".
---

# t3-voice

Every reply gets a Listen button. With `--on-click` no speech is made until
the user presses it, so replies that are only read cost no GPU time.

- **Every reply:** run the script with `--on-click`.
- **Read the last reply:** the user asks to hear the previous reply ("read
  it", "voice that", "🔊"). In Claude Code run `speak.py --last --autoplay`;
  elsewhere pipe the previous reply's text in with `--autoplay`. Then answer
  with one short line, not the reply again.
- **Voice this answer now:** the request asks for a spoken answer, or the user
  says they are busy or away from the screen. Use `--autoplay` instead of
  `--on-click`.
- **Voice off:** after "voice off", add no player until "voice on".

Paths, URLs and code blocks are not read aloud, so write files as named links:
`[SKILL.md](/abs/path/SKILL.md)`.

1. Write the reply as usual.
2. Pipe the exact text into the script:

   ```bash
   ~/.agents/skills/t3-voice/speak.py --voice <voice> --on-click <<'EOF'
   <the reply, verbatim>
   EOF
   ```

3. Call `html_render` with `html` = the script's stdout, `title` = `🔊`,
   `height` = `80`. Skip `html_preview`.
4. Send the same text as your final reply. The player sits above it.

If the script exits with an error (with `--on-click`: no TTS server the
viewer's browser can reach on this machine), send the reply as text without a
player and without mentioning it. For an explicit voice request, say in one
line that the voice failed.

Voices: Claude Opus `--voice cove`, Claude Fable `--voice ember`, Codex
`--voice arbor`. With `local` in `~/.config/t3-voice/engines`, speech comes
from the TTS server on 127.0.0.1:8813 (see the README); Qwen3-TTS maps these
voices to its speakers Ryan, Serena and Aiden.
