<img src="assets/icon.svg" width="64" height="64" alt="">

# T3 Code voice skill

An agent skill that makes coding agents in [T3 Code](https://t3.codes) answer
out loud, as a conversation on top of the written reply. Every reply gets a
small "Listen" button with a short spoken note: the agent answering your
message the way it would in person, not the report read aloud. Speech is made
only when the button is pressed, by a local model or one of ChatGPT's Read
Aloud voices, so the GPU stays idle for notes you skip. Ask to hear a whole
reply ("read it", "🔊") and it plays right away; "voice off" removes the
buttons.

It runs on local voices first: Kokoro and Qwen3-TTS on a Mac through
mlx-audio, or Qwen3-TTS and Breeze TTS 2 in Docker on a Linux GPU box, which
also gives Home Assistant its voice.

![A voiced agent reply in T3 Code](assets/screenshot.png)

## How it works

The agent writes its reply, pipes the same text into `skill/speak.py`, and
passes the script's output to T3's `html_render` tool. The script:

1. Removes everything that sounds bad when read aloud: Markdown markup, code
   blocks, URLs and file paths.
2. Synthesizes speech. Each agent has its own voice: Claude Opus speaks with
   `cove`, Claude Fable with `ember`, Codex with `arbor`.
3. Saves the MP3 behind a PNG signature with a `.png` name. `html_render`
   inlines only local files that look like images, so this is how the audio
   gets into the page. The player strips the signature before playback.
4. Prints a player with play/pause, seek and playback speed.
   Media keys work too. It plays on its own only with `--autoplay`.

With `--karaoke` the player also shows the whole reply and highlights the
sentence being read; a click on a sentence plays from it. Sentence times are
estimated from sentence lengths and moved to the nearest pause in the audio.

## Voices and fallbacks

- **ChatGPT Read Aloud voices** come from
  [arbor-chatgpt-voice](https://github.com/iliyasone/arbor-chatgpt-voice), a
  local service that exposes them as an OpenAI-compatible `/v1/audio/speech`
  endpoint at `127.0.0.1:8811`. You can point the script at another address
  with `ARBOR_TTS_URL`.
- **Local models** run on your machine, with no account and no network. Any
  server with an OpenAI-compatible `/v1/audio/speech` endpoint works. By
  default English goes to [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M)
  82M and other languages to [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS)
  1.7B (4-bit), both through [mlx-audio](https://github.com/Blaizzy/mlx-audio)
  on Apple Silicon. Kokoro makes a short note in about half a second and reads
  it evenly, at speed 0.88; Qwen is asked for the language, a calm delivery and
  a length limit, since on its own it can add laughs and hums. Each agent's
  ChatGPT voice maps to a speaker of each model (`cove` → af_heart / Ryan,
  `arbor` → am_michael / Aiden, `ember` → bf_emma / Serena); any other
  `--voice` is passed to the server as is.
- **Google Translate's free voice** takes over when the other voices fail.

Pick the voices to try, in order, in `~/.config/t3-voice/engines` (or the
`T3_VOICE_ENGINES` variable): `chatgpt` (the default), `local`, or both, such
as `local chatgpt`. `LOCAL_TTS_URL` and `LOCAL_TTS_MODEL` point the script at
another server or send everything to one model.

### Set up the local voice on a Mac

```bash
uv venv ~/.agents/mlx-audio/.venv -p 3.12
uv pip install -p ~/.agents/mlx-audio/.venv "mlx-audio[server]" "misaki[en]" \
  en-core-web-sm@https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl
~/.agents/mlx-audio/.venv/bin/mlx_audio.server --host 127.0.0.1 --port 8813 \
  --allowed-origins null http://t3-page.localhost
echo local > ~/.config/t3-voice/engines
```

`--allowed-origins` lets the player's frame call the server (next section).
The first request for each model downloads and loads it: Kokoro is about
340 MB, the 4-bit Qwen about 2.3 GB. Run the server as a launchd agent so it
stays up, and set `HF_HUB_OFFLINE=1` in it once the models are there.
Kokoro needs `misaki` and the spaCy English model, installed above.

### Set up the local voice on Linux with an NVIDIA GPU

[`local-tts/`](local-tts) serves the same Qwen3-TTS 1.7B CustomVoice model
with the official `qwen-tts` package on CUDA, behind the same endpoint. It
needs Docker with the NVIDIA Container Toolkit:

```bash
cd local-tts
docker compose up -d --build
echo local > ~/.config/t3-voice/engines
```

The first start downloads the model (about 4 GB) into `local-tts/hf/`. Loading
needs about 4 GB of free GPU memory: if another program holds the GPU, the
server waits until there is room. The container restarts on boot. On an RTX
3060 a short sentence takes 3–7 seconds after warm-up, and requests run one at
a time.

### Higher quality on Linux: Breeze TTS 2

[`breeze-tts/`](breeze-tts) serves [Breeze TTS 2](https://huggingface.co/BreezeBlue/breeze-tts-2)
(3B, English and Chinese) behind the same endpoint. In blind listening tests
on the Artificial Analysis leaderboard it ranks well above Qwen3-TTS. Its
weights are for research and non-commercial use only.

Breeze has no preset speakers, so `voices/` holds a reference clip and its
exact transcript for each voice. The default, `juniper`, was designed from a
text description (an open, upbeat, composed young woman). Every request
clones it, so replies keep one voice whatever `--voice` the script sends. Add
a voice by dropping `<name>.wav` and `<name>.txt` into `voices/`.

```bash
cd breeze-tts
hf download BreezeBlue/breeze-tts-2 --local-dir weights   # ~7 GB
docker compose -f ../local-tts/compose.yaml down          # both don't fit in 12 GB
docker compose up -d --build
```

It uses CUDA graphs for the depth decoder and backbone decode (the full fast
path needs ~14 GB) and holds about 9 GB of GPU memory. On an RTX 3060 that
makes speech faster than real time: 19 s of audio in 15 s after warm-up,
about 1.6× faster than eager mode. Replies in other languages, such as Russian, fail and fall back
to Google.

### Juniper in Home Assistant

[`home-assistant/`](home-assistant) makes the Breeze voice the voice of Home
Assistant's Assist, so you can control the house by talking to the Home
Assistant app. Two small containers speak Wyoming, Home Assistant's voice
protocol: a bridge from Wyoming to the Breeze endpoint (port 10200), and
Whisper `small-int8` for speech-to-text on the CPU (port 10300). Home
Assistant must reach them on 127.0.0.1, so run it on the same machine.

```bash
cd home-assistant
docker compose up -d
```

In Home Assistant, add the Wyoming Protocol integration twice, with host
`127.0.0.1` and ports 10200 and 10300. Then, under Settings, Voice
assistants, make a pipeline with `faster-whisper` for speech-to-text and
`openai` with voice Juniper for text-to-speech, and set it as preferred. On
an RTX 3060, a spoken reply arrives about 2 s after the command.

## Same words in the voice and the text

Agents sometimes wrote the final message again after voicing it, and then it
drifted: other words, or another language. `hooks/voice-reply-match.py` is a
Claude Code Stop hook: it compares the final message with the voiced text,
ignoring formatting, and if the words differ, it hands the voiced text back to
send unchanged. Register it under `hooks.Stop` in `~/.claude/settings.json`.

## Listening statistics

`speak.py` logs every voiced reply to `~/.local/share/t3-voice/events.jsonl`.
When `~/.config/t3-voice/stats-url` holds a public address of
`stats/collector.py`, the player also reports what happens to it there:
shown, played (by itself or after a press), paused, finished, autoplay
blocked, speed changed. The player has no storage of its own (`html_render`
frames have an opaque origin), so it asks the collector where the reply was
stopped and which speed was chosen last, and a reopened reply resumes from
there. `stats/report.py` turns the log into a table per agent: how often
replies are played and finished, and how often the agent's choice between
autoplay and the quiet button was right.

## Self-repair

When the ChatGPT voice fails, `speak.py` posts the error to the webhook URL
in `~/.config/t3-voice/repair-webhook`, at most once every 3 hours. That URL
belongs to a T3 webhook task (`schedule_task` with `{"type":"webhook"}`), and
the task opens a new thread with a brief on how to repair the voice service.
That thread usually renews an expired ChatGPT session.

## Install

```bash
git clone https://github.com/revoks/t3-code-voice-skill
ln -s "$PWD/t3-code-voice-skill/skill" ~/.agents/skills/t3-voice
ln -s ../../.agents/skills/t3-voice ~/.claude/skills/t3-voice   # Claude Code
ln -s ../../.agents/skills/t3-voice ~/.codex/skills/t3-voice    # Codex
```

[SKILL.md](skill/SKILL.md) is written for one person's setup. Adapt it to yours.

## Speech on press

With `--on-click` the script makes no audio. It prints a player that holds
the cleaned-up text, and the first press of "Listen" sends it to the local
TTS server from the browser showing T3. That browser has to reach the server:

- On the machine that runs T3, the local server on 127.0.0.1:8813 works as
  is. It must answer CORS requests from the frame's origins, `null` and
  `http://t3-page.localhost`.
- Elsewhere (a remote server, T3 on a phone), put a public address of a TTS
  server in `~/.config/t3-voice/browser-url`. Protect it: anyone who has the
  address can use the GPU.

Without either, `--on-click` exits with an error and the agent sends the
reply without a player, rather than making speech for every reply.

## Origins

This started as a fork of
[iliyasone/t3-code-voice-skill](https://github.com/iliyasone/t3-code-voice-skill),
which voiced replies with ChatGPT's Read Aloud voices. It has since been
rebuilt around local models, spoken notes and speech on press, and is
developed on its own. The ChatGPT voice through arbor-chatgpt-voice still
works as an engine, but it uses ChatGPT's private API, which OpenAI's terms
do not allow.
