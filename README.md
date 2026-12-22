<img src="assets/icon.svg" width="64" height="64" alt="">

# T3 Code voice skill

Coding agents in [T3 Code](https://t3.codes) talk to you. Every reply gets a
**Listen** button with a short spoken note on top: the agent answering your
message the way it would in person, while the written reply keeps the details.
The speech comes from voice models on your own machine, and it's made only
when you press Listen, so notes you skip cost nothing.

![A voiced agent reply in T3 Code](assets/screenshot.png)

- **Local voices:** Kokoro and Qwen3-TTS on a Mac through mlx-audio, or
  Qwen3-TTS and Breeze TTS 2 in Docker on a Linux GPU box. No account, no
  cloud.
- **Speech on press:** on an M-series Mac, a short English note starts
  playing well under a second after the press.
- **A conversation, not a readout:** two to five spoken sentences about your
  message. Say "read it" or "🔊" to hear a whole reply, and "voice off" to
  drop the buttons.
- **Home Assistant:** the same voices can speak for Assist.

## Quick start on a Mac (Apple Silicon)

1. Install the skill for Claude Code and Codex:

   ```bash
   git clone https://github.com/revoks/t3-code-voice-skill ~/.agents/t3-code-voice-skill
   mkdir -p ~/.agents/skills ~/.claude/skills ~/.codex/skills
   ln -s ../t3-code-voice-skill/skill ~/.agents/skills/t3-voice
   ln -s ../../.agents/skills/t3-voice ~/.claude/skills/t3-voice
   ln -s ../../.agents/skills/t3-voice ~/.codex/skills/t3-voice
   ```

2. Install the voice server, [mlx-audio](https://github.com/Blaizzy/mlx-audio),
   with what Kokoro needs:

   ```bash
   uv venv ~/.agents/mlx-audio/.venv -p 3.12
   uv pip install -p ~/.agents/mlx-audio/.venv "mlx-audio[server]" "misaki[en]" \
     en-core-web-sm@https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl
   ```

3. Keep it running with launchd, on `127.0.0.1:8813`:

   ```bash
   mkdir -p ~/Library/Logs/mlx-audio
   cat > ~/Library/LaunchAgents/com.t3voice.mlx-audio.plist <<EOF
   <?xml version="1.0" encoding="UTF-8"?>
   <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
   <plist version="1.0"><dict>
     <key>Label</key><string>com.t3voice.mlx-audio</string>
     <key>ProgramArguments</key><array>
       <string>$HOME/.agents/mlx-audio/.venv/bin/mlx_audio.server</string>
       <string>--host</string><string>127.0.0.1</string><string>--port</string><string>8813</string>
       <string>--allowed-origins</string><string>null</string><string>http://t3-page.localhost</string>
     </array>
     <key>RunAtLoad</key><true/>
     <key>KeepAlive</key><true/>
     <key>StandardErrorPath</key><string>$HOME/Library/Logs/mlx-audio/server.log</string>
   </dict></plist>
   EOF
   launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.t3voice.mlx-audio.plist
   ```

   `--allowed-origins` lets the Listen button in T3's frame call the server.

4. Start a new chat in T3 Code. The first press of Listen downloads Kokoro
   (about 340 MB), and the first note in another language downloads the
   4-bit Qwen3-TTS (about 2.3 GB). Once both are there, you can add
   `HF_HUB_OFFLINE=1` to the plist's `EnvironmentVariables` so the server
   never goes online.

[SKILL.md](skill/SKILL.md) tells the agent what to say and how. Adapt it to
your taste.

## How it works

The agent writes its reply, then a short spoken note, and pipes the note into
`skill/speak.py --note --on-click`. The script strips what sounds bad aloud
(Markdown, code, URLs, paths) and prints a small player, which the agent shows
with T3's `html_render` tool above its written reply.

The player holds the text, not the audio. The first press of Listen sends
the text from your browser to the voice server on `127.0.0.1:8813` and plays
the speech; play/pause, seek, playback speed and media keys work as usual.

For "read it", the script makes the speech right away (`--autoplay`) and
hides the MP3 in the page behind a PNG signature: `html_render` only inlines
local files that look like images, and the player strips the signature again.
`--karaoke` also shows the whole reply and highlights the sentence being read.

## Voices

Each agent has its own voice name, mapped to a speaker of each model:

| Agent | `--voice` | Kokoro (English) | Qwen3-TTS (other languages) |
|---|---|---|---|
| Claude Opus | `cove` | af_heart | Ryan |
| Claude Fable | `ember` | bf_emma | Serena |
| Codex | `arbor` | am_michael | Aiden |

Any other `--voice` goes to the server as is, such as `am_puck` or `Vivian`.

- **Kokoro 82M** reads English evenly, with no stray laughs or hums, at speed
  0.88.
- **Qwen3-TTS 1.7B** (4-bit) covers Russian, Chinese, Japanese, Korean and
  more. Each request names the language, asks for a calm delivery and limits
  the length, since on its own Qwen can add laughs and hums or run on after a
  short line.

`LOCAL_TTS_URL` points the script at another server, and `LOCAL_TTS_MODEL`
sends everything to one model.

## Linux with an NVIDIA GPU

Both servers below speak the same `/v1/audio/speech` protocol on port 8813
and need Docker with the NVIDIA Container Toolkit.

**Qwen3-TTS** ([`local-tts/`](local-tts)), with the official `qwen-tts`
package on CUDA:

```bash
cd local-tts && docker compose up -d --build
```

The first start downloads the model (about 4 GB) into `local-tts/hf/`. On an
RTX 3060 a short sentence takes 3–7 seconds after warm-up.

**Breeze TTS 2** ([`breeze-tts/`](breeze-tts)), 3B, English and Chinese,
ranks well above Qwen3-TTS in blind listening tests on the Artificial Analysis
leaderboard. Its weights are for research and non-commercial use only.

```bash
cd breeze-tts
hf download BreezeBlue/breeze-tts-2 --local-dir weights   # ~7 GB
docker compose -f ../local-tts/compose.yaml down          # both don't fit in 12 GB
docker compose up -d --build
```

Breeze has no preset speakers: `voices/` holds a reference clip and its exact
transcript per voice, and every request clones one. The default, `juniper`,
was designed from a text description (an open, upbeat, composed young woman).
Add a voice by dropping `<name>.wav` and `<name>.txt` into `voices/`. It
holds about 9 GB of GPU memory and, with CUDA graphs, makes 19 s of audio in
15 s on an RTX 3060. Other languages fall back to Google.

## Speech on press from another machine

The Listen button calls the voice server from the browser that shows T3, so
that browser has to reach it:

- On the machine that runs T3, `127.0.0.1:8813` works as is. The server must
  answer CORS requests from the frame's origins, `null` and
  `http://t3-page.localhost`.
- When the agent runs on a remote server and you view T3 on your Mac, the
  button calls your Mac's server, so nothing more is needed.
- For T3 on a phone, put a public address of a voice server in
  `~/.config/t3-voice/browser-url`. Protect it: anyone who has the address can
  use the GPU.

With no server the browser can reach, `--on-click` exits with an error and the
agent sends the reply without a button.

## Home Assistant

[`home-assistant/`](home-assistant) makes the Breeze voice the voice of Home
Assistant's Assist, so you can control the house by talking to the Home
Assistant app. Two small containers speak Wyoming, Home Assistant's voice
protocol: a bridge to the Breeze endpoint (port 10200), and Whisper
`small-int8` for speech-to-text on the CPU (port 10300). Run them on the same
machine as Home Assistant.

```bash
cd home-assistant && docker compose up -d
```

In Home Assistant, add the Wyoming Protocol integration twice, with host
`127.0.0.1` and ports 10200 and 10300. Then, under Settings, Voice
assistants, make a pipeline with `faster-whisper` for speech-to-text and
`openai` with voice Juniper for text-to-speech, and set it as preferred. On
an RTX 3060, a spoken reply arrives about 2 s after the command.

## Other engines

`~/.config/t3-voice/engines` (or `T3_VOICE_ENGINES`) lists the engines to
try in order; the default is `local`. Google Translate's free voice is the
last resort when every engine fails.

`chatgpt` uses ChatGPT's Read Aloud voices through
[arbor-chatgpt-voice](https://github.com/iliyasone/arbor-chatgpt-voice) on
`127.0.0.1:8811` (`ARBOR_TTS_URL`). It needs your ChatGPT session and goes
through ChatGPT's private API, which OpenAI's terms do not allow. When it
fails, `speak.py` can post the error to a T3 webhook task
(`~/.config/t3-voice/repair-webhook`, at most once every 3 hours) that opens
a thread to repair it.

## Extras

- **Same words in the voice and the text** (for "read it"):
  `hooks/voice-reply-match.py` is a Claude Code Stop hook. It compares the
  final message with the voiced text and, if the words differ, hands the
  voiced text back to send unchanged. Register it under `hooks.Stop` in
  `~/.claude/settings.json`.
- **Listening statistics:** `speak.py` logs every voiced reply to
  `~/.local/share/t3-voice/events.jsonl`. With a public address of
  `stats/collector.py` in `~/.config/t3-voice/stats-url`, the player also
  reports plays, pauses, finishes and speed changes, and a reopened reply
  resumes where it stopped. `stats/report.py` turns the log into a table per
  agent.

## Origins

This started as a fork of
[iliyasone/t3-code-voice-skill](https://github.com/iliyasone/t3-code-voice-skill),
which voiced replies with ChatGPT's Read Aloud voices. It has since been
rebuilt around local models, spoken notes and speech on press.
