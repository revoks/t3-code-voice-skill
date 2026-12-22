# Agent notes

This repository is public on GitHub: `revoks/t3-code-voice-skill`. It began
as a fork of `iliyasone/t3-code-voice-skill` and is now developed on its own;
nothing is sent back there.

## Where it runs

- **The Mac** (where T3 runs): the checkout in `~/.agents/t3-code-voice-skill`
  is the installed skill. `~/.agents/skills/t3-voice` links to its `skill/`,
  and `~/.claude/skills/t3-voice` and `~/.codex/skills/t3-voice` link to that.
  A change to `skill/` takes effect at once. The TTS server is mlx-audio on
  127.0.0.1:8813, run by the launchd agent `com.t3voice.mlx-audio`, with
  Kokoro and the 4-bit Qwen3-TTS in its Hugging Face cache.
- **The Linux GPU server**: a second checkout in
  `~/.agents/t3-code-voice-skill` runs `local-tts/`, `breeze-tts/` and
  `home-assistant/` in Docker. Fast-forward it after pushing:
  `git fetch origin && git merge --ff-only --autostash origin/main`.
  Its Listen buttons ask the Mac's server, since that is the browser's machine.

`~/.config/t3-voice/engines` holds `local` on both.

## Public repository: nothing private

Never commit secrets or personal data: tokens, credentials, webhook URLs,
transcripts, server addresses. They live outside the repo, in
`~/.config/t3-voice/` and `~/.config/chatgpt-arbor/`.

## Listening statistics and self-repair

`stats/collector.py` and the repair webhook are optional and not set up on
these machines. See the README for what they need.
