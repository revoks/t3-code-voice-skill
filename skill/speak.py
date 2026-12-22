#!/usr/bin/env python3
"""Voice an agent reply in T3 Code.

Reads the reply text from stdin (or, with --last, the previous reply from this
Claude Code session's transcript), reads it aloud and prints a small HTML player
to stdout for the html_render tool.

Voices, tried in the order named by T3_VOICE_ENGINES or ~/.config/t3-voice/engines
(default: "local"), then Google as the last resort:
- local: models on this machine behind an OpenAI-compatible /v1/audio/speech
  endpoint, by default Kokoro for English and Qwen3-TTS for other languages
  through the mlx-audio server on Apple Silicon. No account, no network.
- chatgpt (optional): a ChatGPT Read Aloud voice from the arbor-tts service
  (github.com/iliyasone/arbor-chatgpt-voice). When it fails, the script asks a
  T3 webhook (URL in ~/.config/t3-voice/repair-webhook) to start a thread that
  repairs it, at most once per REPAIR_COOLDOWN.
- The free Google Translate voice.

With --on-click no speech is made here: the player asks the local server when
Listen is pressed.

The audio is stored as an MP3 behind an 8-byte PNG signature with a .png name:
html_render only inlines local files that look like images, and the player
strips the signature again before playback.
"""

import argparse
import concurrent.futures
import glob
import html
import http.client
import json
import math
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

REPAIR_WEBHOOK_FILE = os.path.expanduser("~/.config/t3-voice/repair-webhook")
REPAIR_COOLDOWN = 3 * 3600  # one repair thread at a time is enough; it may take a while
OUT_DIR = os.path.expanduser("~/.cache/t3-voice")
STATS_URL_FILE = os.path.expanduser("~/.config/t3-voice/stats-url")
STATS_FILE = os.path.expanduser("~/.local/share/t3-voice/events.jsonl")
NOTES = []  # status lines for the agent, printed as an HTML comment after the player
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
ARBOR_URL = os.environ.get("ARBOR_TTS_URL", "http://127.0.0.1:8811/v1/audio/speech")
ENGINES_FILE = os.path.expanduser("~/.config/t3-voice/engines")
LOCAL_URL = os.environ.get("LOCAL_TTS_URL", "http://127.0.0.1:8813/v1/audio/speech")
# The local voice: Kokoro (82M): about half a second for a note, an even
# delivery and no stray laughs or hums. Kokoro speaks only English (American and British), so other text goes to
# Qwen3-TTS, asked for the language, a calm delivery and an end (without one it can hum on after a short line).
# LOCAL_TTS_MODEL sends everything to one model instead.
LOCAL_MODEL = os.environ.get("LOCAL_TTS_MODEL", "")
KOKORO_MODEL = "mlx-community/Kokoro-82M-bf16"
QWEN_MODEL = "mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-4bit"
LOCAL_SPEED = 0.88  # Kokoro at 1.0 is quick for talk
# Agents pick ChatGPT voices; each model gets the closest of its own speakers. Other names pass through,
# so --voice am_michael or --voice Vivian work as well.
KOKORO_VOICES = {"cove": "af_heart", "sol": "af_heart", "ember": "bf_emma", "arbor": "am_michael"}
QWEN_VOICES = {"cove": "Ryan", "sol": "Ryan", "ember": "Serena", "arbor": "Aiden"}
QWEN_LANGUAGES = {"ru": "russian", "zh": "chinese", "ja": "japanese", "ko": "korean"}
QWEN_DIRECTION = ("Speak in a calm, even, friendly tone at a natural pace, with neutral emotion. "
                  "Say only the words given. No laughing, no sighing, no humming, no filler sounds.")
# --on-click: the player asks the local TTS server for speech only when Listen is pressed. The request comes
# from the viewer's browser, so it needs an address that browser can reach: on the machine running T3 the
# local server itself; elsewhere a public address of it (this file). The server must allow the frame's origin.
BROWSER_URL_FILE = os.path.expanduser("~/.config/t3-voice/browser-url")
GOOGLE_TTS_URL = "https://translate.google.com/translate_tts"
GOOGLE_MAX_CHARS = 190  # translate_tts rejects requests over ~200 characters
GOOGLE_TEMPO = 1.25  # the Google voice is slow, so it is sped up; ffmpeg applies it (translate_tts ignores ttsspeed)
def last_reply():
    """Final text of the previous completed turn in this Claude Code session."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session:
        sys.exit("--last needs CLAUDE_CODE_SESSION_ID (Claude Code only); pipe the text instead")
    paths = glob.glob(os.path.expanduser(f"~/.claude/projects/*/{session}.jsonl"))
    if not paths:
        sys.exit(f"transcript for session {session} not found")
    turns, current = [], []
    for line in open(paths[0]):
        entry = json.loads(line)
        if entry.get("isSidechain"):
            continue
        content = (entry.get("message") or {}).get("content")
        if entry.get("type") == "user":
            is_prompt = isinstance(content, str) or (
                isinstance(content, list) and any(b.get("type") == "text" for b in content)
            )
            if is_prompt and not entry.get("isMeta"):
                turns.append(current)
                current = []
        elif entry.get("type") == "assistant" and isinstance(content, list):
            for block in content:
                if block.get("type") == "tool_use":
                    current = []  # only text after the last tool call is the final reply
                elif block.get("type") == "text" and block["text"].strip():
                    current.append(block["text"])
    turns.append(current)
    # The last turn is the one asking to speak; the reply before it is the target.
    for texts in reversed(turns[:-1]):
        if texts:
            return "\n\n".join(texts)
    sys.exit("no previous reply found in the transcript")


PATH = re.compile(r"(?<![\w/])[~.]{0,2}/?(?:[\w.@+-]+/)+[\w.@+-]*(?::\d+(?:-\d+)?)?")


def is_path(token):
    """File paths are noise when heard: /abs, ~/x, ./x, a/b/c, or dir/file.ext."""
    return bool(
        re.match(r"[~./]", token)
        or token.count("/") >= 2
        or re.search(r"\.\w{1,5}(?::\d+(?:-\d+)?)?$", token)
    )


def drop_path(match):
    token = match.group(0)
    core = token.rstrip(".")  # a path can end a sentence; keep the full stop
    return " " + token[len(core):] if is_path(core) else token


def speakable(md):
    """Strip Markdown markup, code blocks, URLs and file paths; other words stay untouched."""
    text = re.sub(r"```.*?```", " ", md, flags=re.S)
    text = re.sub(r"<[^>\n]+>", " ", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = PATH.sub(drop_path, text)
    lines = []
    for line in text.splitlines():
        if re.fullmatch(r"\s*\|?[\s:|-]+\|?\s*", line) and "-" in line:
            continue  # table separator row
        line = re.sub(r"^\s*(#{1,6}|>+|[-*+])\s+", "", line)
        line = re.sub(r"\s*\|\s*", ", ", line.strip().strip("|").strip())
        line = re.sub(r"(\*\*|__|\*|`|~~)", "", line)
        # Tidy punctuation left behind by removed paths: "файл: , скрипт: ." -> "файл, скрипт."
        line = re.sub(r"\((?:\s*(?:см|see)\.?)?\s*\)", " ", line)
        line = re.sub(r"\s+([,.;:!?])", r"\1", line)
        line = re.sub(r"([,;:])(?:\s*[,;:])+", r"\1", line)
        line = re.sub(r"[,;:]+(?=\s*[.!?]|$)", "", line)
        line = re.sub(r"^[\s,.;:—–-]+", "", line).strip()
        if re.search(r"\w", line):
            lines.append(line if re.search(r"[.!?…:;,]$", line) else line + ".")
    return re.sub(r"\s+", " ", " ".join(lines)).strip()


def chatgpt(text, voice):
    """ChatGPT Read Aloud voice from the local arbor-tts service; it writes numbers out as words first."""
    body = {"input": text, "voice": voice, "spell_numbers": True}
    request = urllib.request.Request(ARBOR_URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(request, timeout=600) as response:
                audio = response.read()
            break
        except http.client.IncompleteRead as error:  # ChatGPT reset the audio stream midway; usually one-off
            if attempt:
                raise SystemExit(f"arbor-tts failed: {error}")
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError) as error:
            raise SystemExit(f"arbor-tts failed: {error}")
    if not audio:
        raise SystemExit("arbor-tts returned no audio")
    return audio


def engines():
    """Voices to try before Google: T3_VOICE_ENGINES or the engines file, e.g. "local chatgpt"."""
    names = os.environ.get("T3_VOICE_ENGINES")
    if names is None:
        try:
            with open(ENGINES_FILE) as f:
                names = f.read()
        except OSError:
            names = "local"
    return [n for n in re.split(r"[\s,]+", names.lower()) if n in ("chatgpt", "local")]


def language(text):
    """The language of the text, as far as the voice needs it: en, ru, zh, ja or ko."""
    for code, letters in (("ru", r"[а-яё]"), ("ja", r"[\u3040-\u30ff]"), ("ko", r"[\uac00-\ud7af]"), ("zh", r"[\u4e00-\u9fff]")):
        if re.search(letters, text, re.I):
            return code
    return "en"


def speech_body(text, voice):
    """The OpenAI-style speech request for the local server, in the terms of the model that gets the text."""
    kokoro_voice = KOKORO_VOICES.get(voice, voice)
    if LOCAL_MODEL:
        model = LOCAL_MODEL
    elif language(text) == "en" and re.fullmatch(r"[abefhijpz][fm]_\w+", kokoro_voice):
        model = KOKORO_MODEL
    else:
        model = QWEN_MODEL
    body = {"model": model, "input": text, "response_format": "mp3"}
    name = model.lower()
    if "kokoro" in name:
        # The first letter of a Kokoro voice is its accent, and the model has to be told it as well.
        body.update(voice=kokoro_voice, speed=LOCAL_SPEED, lang_code="b" if kokoro_voice.startswith("b") else "a")
    elif "qwen3-tts" in name:
        words = len(text.split())
        body.update(voice=QWEN_VOICES.get(voice, voice), lang_code=QWEN_LANGUAGES.get(language(text), "english"),
                    instruct=QWEN_DIRECTION, max_tokens=math.ceil(12.5 * (words * 0.6 + 1.5)))
    else:
        body["voice"] = voice
    return body


def local(text, voice):
    """A TTS model on this machine behind an OpenAI-compatible endpoint (mlx-audio, Kokoro-FastAPI, ...)."""
    body = speech_body(text, voice)
    request = urllib.request.Request(LOCAL_URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:  # the first request after the server starts also loads the model
        with urllib.request.urlopen(request, timeout=600) as response:
            audio = response.read()
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError) as error:
        raise SystemExit(f"local TTS failed: {error}")
    if not audio:
        raise SystemExit("local TTS returned no audio")
    return audio, body["voice"]


def on_click_request(text, voice):
    """The request the player sends on the first press; exits when no TTS server is reachable for it."""
    try:
        with open(BROWSER_URL_FILE) as f:
            url = f.read().strip()
    except OSError:
        url = LOCAL_URL if "local" in engines() else ""
    if not url:  # making speech for every reply here is what --on-click avoids, so make none
        sys.exit("t3-voice: --on-click needs the local engine or ~/.config/t3-voice/browser-url; no player")
    return {"url": url, "body": speech_body(text, voice)}


def google_pieces(text):
    """Split at sentence ends, then at commas and spaces, into pieces Google Translate accepts."""
    pieces, current = [], ""
    for part in re.split(r"(?<=[.!?…,;:])\s+", text):
        while len(part) > GOOGLE_MAX_CHARS:
            cut = part.rfind(" ", 0, GOOGLE_MAX_CHARS)
            cut = cut if cut > 0 else GOOGLE_MAX_CHARS
            if current:
                pieces.append(current)
                current = ""
            pieces.append(part[:cut])
            part = part[cut:].strip()
        if current and len(current) + len(part) + 1 > GOOGLE_MAX_CHARS:
            pieces.append(current)
            current = ""
        current = f"{current} {part}".strip()
    return pieces + [current] if current else pieces


def google(text):
    """Free Google Translate voice: the fallback when the ChatGPT voice fails."""
    def fetch(piece):
        lang = "ru" if re.search(r"[а-яё]", piece, re.I) else "en"
        query = urllib.parse.urlencode({"ie": "UTF-8", "client": "tw-ob", "tl": lang, "q": piece})
        request = urllib.request.Request(f"{GOOGLE_TTS_URL}?{query}", headers={"User-Agent": "Mozilla/5.0"})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    return response.read()
            except (urllib.error.URLError, TimeoutError) as error:
                if attempt == 2:
                    raise SystemExit(f"Google Translate TTS failed: {error}")
                time.sleep(0.5)

    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        audio = b"".join(pool.map(fetch, google_pieces(text)))
    try:
        slowed = subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-filter:a", f"atempo={GOOGLE_TEMPO}", "-f", "mp3", "pipe:1"],
            input=audio, capture_output=True, check=True, timeout=120,
        ).stdout
        return slowed or audio
    except (OSError, subprocess.SubprocessError):
        return audio


def request_repair(error, fallback):
    """Start a T3 thread that repairs the ChatGPT voice, unless one was started recently."""
    stamp = f"{OUT_DIR}/repair-requested"
    if os.path.exists(stamp) and time.time() - os.path.getmtime(stamp) < REPAIR_COOLDOWN:
        return
    try:
        with open(REPAIR_WEBHOOK_FILE) as f:
            url = f.read().strip()
        body = {"error": error, "fallback": fallback, "time": time.strftime("%Y-%m-%d %H:%M:%S %Z")}
        # The relay sits behind Cloudflare, which answers 403 (error 1010) to the Python-urllib User-Agent.
        headers = {"Content-Type": "application/json", "User-Agent": "t3-voice/1"}
        request = urllib.request.Request(url, json.dumps(body).encode(), headers)
        urllib.request.urlopen(request, timeout=15).close()
    except (OSError, urllib.error.URLError, http.client.HTTPException) as e:
        NOTES.append(f"could not request a repair: {e}")
        return
    os.makedirs(OUT_DIR, exist_ok=True)
    open(stamp, "w").close()
    NOTES.append("started a repair thread")


def stats_url():
    """Public address of the listening-stats collector (stats/collector.py), or "" to send nothing."""
    try:
        with open(STATS_URL_FILE) as f:
            return f.read().strip()
    except OSError:
        return ""


def log_reply(reply_id, args, engine, text):
    """One line per voiced reply; the player's events join it by id in stats/report.py."""
    record = {
        "id": reply_id, "e": "made", "time": time.time(), "autoplay": args.autoplay, "voice": args.voice,
        "engine": engine, "text": text, "agent": "claude" if os.environ.get("CLAUDECODE") else "codex",
        "thread": os.environ.get("T3CODE_THREAD_ID"), "karaoke": args.karaoke,
    }
    try:
        os.makedirs(os.path.dirname(STATS_FILE), exist_ok=True)
        with open(STATS_FILE, "a") as f:
            f.write(json.dumps(record) + "\n")
    except OSError as error:
        NOTES.append(f"could not log the reply: {error}")


PLAYER = (
    # Own controls instead of <audio controls>: T3's full-screen button covers the native speed menu.
    # The right 44px stay empty for that button. Until the first play it is one quiet "Listen" pill;
    # seek and speed appear once it plays.
    '<style>#p{display:flex;align-items:center;gap:10px;height:44px;padding-right:44px;font:13px var(--font-sans)}'
    '#p button{flex:none;height:32px;border:1px solid var(--border);border-radius:16px;background:var(--secondary);'
    'color:var(--secondary-foreground);font:inherit;cursor:pointer;padding:0 12px}#r{min-width:52px}'
    '#s{flex:1;min-width:40px;accent-color:var(--primary)}#t{flex:none;color:var(--muted-foreground);font-variant-numeric:tabular-nums}'
    '#p.c #s,#p.c #r{display:none}</style>'
    '<div id=p class=c><button id=g>▶&#xFE0E; __LABEL__</button><input id=s type=range min=0 max=1 step=any value=0>'
    '<span id=t></span><button id=r>1×</button></div><audio id=a preload=metadata></audio><script>'
    # Audio comes inlined (S, a data URL made by html_render from the .png path) or, with --on-click, from
    # the TTS server on the first press (Q: the request to send).
    'const S="__PATH__",Q=__ONCLICK__;let ready=!Q;'
    'if(!Q){const b=atob(S.slice(S.indexOf(",")+1));'
    'a.src=URL.createObjectURL(new Blob([Uint8Array.from(b,c=>c.charCodeAt(0)).slice(8)],{type:"audio/mpeg"}))}'
    'const need=async()=>{if(ready)return;g.textContent="… __MAKING__";'
    'const x=await fetch(Q.url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(Q.body)});'
    'if(!x.ok)throw Error("HTTP "+x.status);a.src=URL.createObjectURL(await x.blob());ready=true};'
    'const start=()=>need().then(()=>a.play()).catch(e=>{g.textContent="✕ __FAILED__";g.title=String(e);L("error")});'
    'const R=[1,1.25,1.5,1.75,2],f=x=>(x/60|0)+":"+String(x%60|0).padStart(2,"0");'
    'let k=0,pos=0;const rate=()=>{a.defaultPlaybackRate=a.playbackRate=R[k];r.textContent=R[k]+"×"};rate();'
    # Listening statistics: each event goes to the collector as a beacon (no reply needed, no CORS preflight).
    'const E="__STATS__",I="__ID__",F=Date.now()-__MADE__<12e4;let U="user";'
    'const L=(e,x)=>{if(E)try{navigator.sendBeacon(E,JSON.stringify({id:I,e,at:Math.round(a.currentTime*10)/10,'
    'd:Math.round((a.duration||0)*10)/10,rate:R[k],dev:/Mobi|Android/i.test(navigator.userAgent)?"phone":"desktop",...x}))}catch(_){}};'
    'r.onclick=()=>{k=(k+1)%R.length;rate();L("rate")};'
    # The frame has an opaque origin and no storage, so the collector remembers where this reply stopped
    # and the last chosen speed; a reopened reply resumes from there.
    'const go=()=>{if(pos&&a.readyState&&a.paused&&!a.currentTime)a.currentTime=pos};'
    'E&&fetch(E+"?id="+I).then(x=>x.json()).then(x=>{k=Math.max(0,R.indexOf(x.rate));rate();'
    'if(x.at>1&&p.className){pos=x.at;g.textContent="▶\uFE0E __RESUME__ · "+f(pos);go()}}).catch(()=>{});'
    'g.onclick=()=>a.paused?start():a.pause();'
    'a.onplay=()=>{L("play",{by:U});U="user";p.className="";g.textContent="❚❚"};'
    'a.onpause=()=>{L("pause");g.textContent="▶\uFE0E"};addEventListener("pagehide",()=>a.paused||L("leave"));'
    'a.onloadedmetadata=a.ontimeupdate=()=>{go();s.max=a.duration||1;s.value=a.currentTime;'
    't.textContent=p.className?f(a.duration||0):f(a.currentTime)+" / "+f(a.duration||0)};s.oninput=()=>a.currentTime=+s.value;'
    # Media keys and a "play/pause" gesture reach the reply through the app's media session; at the end it
    # rewinds and stays paused, so the session (and the gesture) survives to play it again.
    'const M=navigator.mediaSession;if(M){M.setActionHandler("play",start);M.setActionHandler("pause",()=>a.pause());'
    'M.setActionHandler("stop",()=>{a.pause();a.currentTime=0})}a.onended=()=>{L("ended");a.currentTime=0;a.pause()};L("shown",{fresh:F});'
    # Only an --autoplay reply starts by itself, and only when freshly made, not when the thread is reopened.
    '__AUTOPLAY__&&F&&(U="auto",a.play().catch(()=>{U="user";L("blocked")}))</script>'
)


def inline_html(md):
    out = html.escape(md, quote=False)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", out)
    out = re.sub(r"(?<![\w*])\*([^*]+)\*(?![\w*])", r"<i>\1</i>", out)
    return re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r'<a href="\2">\1</a>', out)


def sentence_spans(md, spoken):
    """A block's sentences as HTML; each one read aloud becomes a span and adds its words to `spoken`."""
    parts = []
    for piece in re.split(r"(?<=[.!?…:;])\s+(?=[A-ZА-ЯЁ«\[`*\d])", md.strip()):
        words = speakable(piece)
        if words:
            parts.append(f"<span class=s data-i={len(spoken)}>{inline_html(piece)}</span>")
            spoken.append(words)
        else:
            parts.append(inline_html(piece))
    return " ".join(parts)


def karaoke_body(md):
    """The reply's Markdown (paragraphs, headings, lists, code blocks) as HTML, and the sentences to read."""
    spoken, out, lines, i = [], [], md.strip().splitlines(), 0
    item = re.compile(r"\s*(?:[-*+]|\d+\.)\s+(.*)")
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            out.append("<pre>" + html.escape("\n".join(lines[i + 1:j])) + "</pre>")
            i = j + 1
        elif m := re.match(r"(#{1,6})\s+(.*)", line):
            out.append(f"<h{len(m[1]) + 1}>{sentence_spans(m[2], spoken)}</h{len(m[1]) + 1}>")
            i += 1
        elif item.match(line):
            tag = "ol" if re.match(r"\s*\d+\.", line) else "ul"
            items = []
            while i < len(lines) and (m := item.match(lines[i])):
                items.append(f"<li>{sentence_spans(m[1], spoken)}</li>")
                i += 1
            out.append(f"<{tag}>{''.join(items)}</{tag}>")
        elif line.strip():
            j = i
            while j < len(lines) and lines[j].strip() and not re.match(r"```|#{1,6}\s", lines[j]) and not item.match(lines[j]):
                j += 1
            out.append(f"<p>{sentence_spans(' '.join(lines[i:j]), spoken)}</p>")
            i = j
        else:
            i += 1
    return "".join(out), spoken


def sentence_starts(spoken, audio):
    """Start second of each sentence: the time expected from its length, moved to the nearest pause in the audio."""
    log = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", "pipe:0", "-af", "silencedetect=noise=-38dB:d=0.18", "-f", "null", "-"],
        input=audio, capture_output=True,
    ).stderr.decode()
    gaps = list(zip(*([float(x) for x in re.findall(rf"silence_{k}: ([\d.]+)", log)] for k in ("start", "end"))))
    clock = re.findall(r"time=(\d+):(\d+):([\d.]+)", log)
    duration = max((int(h) * 3600 + int(m) * 60 + float(s) for h, m, s in clock), default=0)
    times, at, left = [0.0], 0.0, sum(len(s) for s in spoken)
    for sentence in spoken[:-1]:
        length = len(sentence) * (duration - at) / left
        guess = at + length
        near = [g for g in gaps if g[0] > at + 0.3 and abs(g[0] - guess) < max(1.5, length * 0.45)]
        if near:  # a longer pause is more likely a sentence end
            gap = min(near, key=lambda g: abs(g[0] - guess) - 3 * (g[1] - g[0]))
            guess = gap[1] - 0.05
            gaps = [g for g in gaps if g[0] > gap[0]]
        at, left = guess, left - len(sentence)
        times.append(round(at, 2))
    return times


KARAOKE = (
    # --karaoke: the whole reply sits under the player, and the sentence being read is highlighted.
    # A click on a sentence plays from it. Links to local files do not open from a frame.
    '<style>#b{font:14px/1.65 var(--font-sans);overflow-wrap:anywhere}#b p{margin:.6em 0}'
    '#b ul,#b ol{margin:.6em 0;padding-left:1.4em}#b li{margin:.25em 0}'
    '#b code,#b pre{font:12.5px var(--font-mono);background:var(--code-background);border-radius:4px;padding:1px 4px}'
    '#b pre{padding:10px;overflow-x:auto}#b a{color:var(--primary)}'
    '.s{cursor:pointer;border-radius:3px;transition:background .15s;box-decoration-break:clone;-webkit-box-decoration-break:clone}'
    '.s.on{background:color-mix(in srgb,var(--primary) 22%,transparent)}</style>'
    '__PLAYER__<div id=b>__BODY__</div><script>const T=__TIMES__,Q=[...document.querySelectorAll(".s")];'
    'const mark=()=>{let n=-1;if(!p.className&&a.currentTime)for(let i=0;i<T.length&&T[i]<=a.currentTime+.05;i++)n=i;'
    'Q.forEach(q=>q.classList.toggle("on",+q.dataset.i===n))};'
    '["timeupdate","seeked","ended"].forEach(e=>a.addEventListener(e,mark));'
    'Q.forEach(q=>q.onclick=e=>{if(e.target.closest("a")||String(getSelection()))return;a.currentTime=T[+q.dataset.i];a.play()})</script>'
)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--last", action="store_true", help="speak the previous reply of this session")
    parser.add_argument("--note", action="store_true",
                        help="the text is a spoken note to go with the written reply, not the reply itself")
    parser.add_argument("--autoplay", action="store_true", help="start playing as soon as the reply appears")
    parser.add_argument("--karaoke", action="store_true", help="show the whole reply and highlight the sentence being read")
    parser.add_argument("--on-click", action="store_true",
                        help="make no speech now: the Listen button asks the local TTS server when pressed")
    parser.add_argument("--voice", default="sol", help="agent voice: cove, ember, arbor (mapped per model), or a model's own speaker such as af_heart (default: sol)")
    args = parser.parse_args()

    started = time.time()
    reply = last_reply() if args.last else sys.stdin.read()
    if args.karaoke:
        body, spoken = karaoke_body(reply)
        text = " ".join(spoken)
    else:
        text = speakable(reply)
    if not text:
        sys.exit("nothing to speak")
    on_click = on_click_request(text, args.voice) if args.on_click and not (args.autoplay or args.karaoke) else None
    audio, failures = None, []
    for name in [] if on_click else engines():
        try:
            if name == "local":
                audio, spoken_by = local(text, args.voice)
                engine = f"local/{spoken_by}"
            else:
                audio, engine = chatgpt(text, args.voice), f"chatgpt/{args.voice}"
            break
        except SystemExit as error:
            failures.append(str(error))
            if name == "chatgpt":
                request_repair(str(error), "Google Translate")
    if on_click:
        audio, engine = b"", f"on-click/{on_click['body']['voice']}"
    elif audio is None:
        failure = "; ".join(failures) or "no voice engine configured"
        NOTES.append(f"{failure}; using Google Translate")
        try:
            audio, engine = google(text), "google (fallback)"
        except SystemExit as google_error:
            sys.exit(f"t3-voice: {failure}; Google Translate failed too: {google_error}")

    os.makedirs(OUT_DIR, exist_ok=True)
    for old in glob.glob(f"{OUT_DIR}/*.png"):
        if time.time() - os.path.getmtime(old) > 7 * 86400:
            os.remove(old)
    reply_id = uuid.uuid4().hex[:12]
    path = "" if on_click else f"{OUT_DIR}/{reply_id}.png"
    if path:
        with open(path, "wb") as f:
            f.write(PNG_SIGNATURE + audio)

    russian = re.search(r"[а-яё]", text, re.I)
    player = PLAYER.replace("__LABEL__", "Прослушать" if russian else "Listen")
    player = player.replace("__RESUME__", "Продолжить" if russian else "Resume").replace("__AUTOPLAY__", str(int(args.autoplay)))
    player = player.replace("__ID__", reply_id).replace("__STATS__", stats_url())
    player = player.replace("__MAKING__", "Готовлю" if russian else "Making speech")
    player = player.replace("__FAILED__", "Голос недоступен" if russian else "Voice unavailable")
    player = player.replace("__ONCLICK__", json.dumps(on_click, ensure_ascii=False).replace("</", "<\\/") if on_click else "0")
    if args.karaoke:
        times = json.dumps(sentence_starts(spoken, audio))
        player = KARAOKE.replace("__BODY__", body).replace("__PLAYER__", player).replace("__TIMES__", times)
    log_reply(reply_id, args, engine, text)
    if on_click:
        NOTES.append(f"{engine}, {len(text)} chars: speech is made when Listen is pressed")
    else:
        NOTES.append(f"{engine}, {len(text)} chars, {len(audio) // 1024} KiB, synthesized in {time.time() - started:.1f}s")
    # Agents tended to write the final message anew after voicing it, sometimes in another language.
    if args.karaoke:
        NOTES.append("the reply is in the player; send one short line as the final message.")
    elif args.note:
        NOTES.append("this is the spoken note; send your full written reply as the final message, as usual.")
    elif not args.last:
        NOTES.append(f"send exactly this as the final message, same words and language:\n{reply.strip()}")
        # hooks/voice-reply-match.py compares the final message of this Claude Code session with it.
        session = os.environ.get("CLAUDE_CODE_SESSION_ID")
        if session:
            with open(f"{OUT_DIR}/pending-{session}.md", "w") as f:
                f.write(reply)
    # Codex hands stderr to the agent mixed into stdout, and the agent passes all of it to html_render,
    # so the notes go into an HTML comment: the agent reads them, the page does not show them.
    notes = "\n".join(NOTES).replace("--", "—")
    print(player.replace("__PATH__", path).replace("__MADE__", str(int(time.time() * 1000))))
    print(f"<!-- t3-voice:\n{notes}\n-->")

if __name__ == "__main__":
    main()
