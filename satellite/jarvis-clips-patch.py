"""Jarvis: wake clips, recognised text log and the silent reply for Linux Voice Assistant.

Run after jarvis-verify-patch.py (it extends that patch's helper block in detection.py):
  * every accepted «Джарвис» saves ~/wake-clips/<time>.wav (3 s before + 2 s after) and <time>.json
    with both scores; the Jarvis app lists them and marks «это был не я»;
  * ~/wake-clips/notes.log gets what Home Assistant recognised (stt) and answered (tts), one line each,
    so the app can show the phrase next to each clip;
  * when Jarvis answers with only «…» (the phrase was not for him), the speaker plays nothing.
"""
import pathlib

LVA = pathlib.Path.home() / "linux-voice-assistant/linux_voice_assistant"
MARK = "JARVIS_CLIPS"


def patch(path, edits):
    s = path.read_text()
    if MARK in s:
        print(f"{path.name}: already patched")
        return
    for old, new in edits:
        assert s.count(old) == 1, f"{path.name}: anchor not found once: {old[:60]!r}"
        s = s.replace(old, new)
    path.write_text(s)
    print(f"{path.name}: patched")


# ---- detection.py: the clip recorder, fed with audio by __main__ and marked on every ACCEPT ----------
CLIP_HELPER = '''

# --- JARVIS_CLIPS: a short recording of every accepted wake word ------------------------------------
import json as _json
import threading as _threading
import wave as _wave

_JC_DIR = _os.path.expanduser(_os.environ.get("JARVIS_CLIPS_DIR", "~/wake-clips"))
_JC_PRE = float(_os.environ.get("JARVIS_CLIPS_PRE", "3.0"))
_JC_POST = float(_os.environ.get("JARVIS_CLIPS_POST", "2.0"))
_JC_KEEP = int(_os.environ.get("JARVIS_CLIPS_KEEP", "300"))
_JC_BPS = 16000 * 2  # 16 kHz, 16-bit mono: what LVA feeds the wake word models
_JC = {"buf": _deque(), "len": 0, "pending": None}


def _jc_write(meta, data):
    try:
        _os.makedirs(_JC_DIR, exist_ok=True)
        stamp = _time.strftime("%Y%m%d-%H%M%S", _time.localtime(meta["t"]))
        base = _os.path.join(_JC_DIR, stamp)
        with _wave.open(base + ".wav.tmp", "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            wav.writeframes(data)
        _os.replace(base + ".wav.tmp", base + ".wav")
        meta = {k: v for k, v in meta.items() if k != "post"}
        meta["seconds"] = round(len(data) / _JC_BPS, 2)
        with open(base + ".json", "w", encoding="utf-8") as fh:
            _json.dump(meta, fh, ensure_ascii=False)
        wavs = sorted(n for n in _os.listdir(_JC_DIR) if n.endswith(".wav"))
        for old in wavs[:-_JC_KEEP] if len(wavs) > _JC_KEEP else []:
            for ext in (".wav", ".json"):
                try:
                    _os.remove(_os.path.join(_JC_DIR, old[:-4] + ext))
                except OSError:
                    pass
        _JLOG.info("clip saved: %s.wav", stamp)
    except Exception:  # pylint: disable=broad-except
        _JLOG.exception("clip not saved")


def _jarvis_clip_feed(chunk):
    try:
        buf = _JC["buf"]
        buf.append(chunk)
        _JC["len"] += len(chunk)
        limit = int((_JC_PRE + _JC_POST + 1.0) * _JC_BPS)
        while _JC["len"] > limit and len(buf) > 1:
            _JC["len"] -= len(buf.popleft())
        pend = _JC["pending"]
        if pend is not None:
            pend["post"] += len(chunk)
            if pend["post"] >= int(_JC_POST * _JC_BPS):
                _JC["pending"] = None
                data = b"".join(buf)[-int((_JC_PRE + _JC_POST) * _JC_BPS):]
                _threading.Thread(target=_jc_write, args=(pend, data), daemon=True).start()
    except Exception:  # pylint: disable=broad-except
        _JLOG.exception("clip feed")


def _jarvis_clip_mark(word_id, score, verifier):
    if _JC["pending"] is None:
        _JC["pending"] = {"t": _time.time(), "word": word_id, "score": round(float(score), 3),
                          "verifier": round(float(verifier), 3), "post": 0}
'''

LATE = '''                _JLOG.info("ACCEPT '%s' %.3f/%.3f, verifier %.3f/%.3f (late)", word_p.id, prob_p, thr_p, peak, _JV_THRESHOLD)
'''
NOW = '''                _JLOG.info("ACCEPT '%s' %.3f/%.3f, verifier %.3f/%.3f", word.id, activated, threshold, peak, _JV_THRESHOLD)
'''
patch(LVA / "wake_word/detection.py", [
    ("\n\ndef apply_sensitivities(", CLIP_HELPER + "\n\ndef apply_sensitivities("),
    (LATE, LATE + "                _jarvis_clip_mark(word_p.id, prob_p, peak)\n"),
    (NOW, NOW + "                _jarvis_clip_mark(word.id, activated, peak)\n"),
])

# ---- __main__.py: hand every processed microphone chunk to the recorder ------------------------------
patch(LVA / "__main__.py", [
    ("from .wake_word.detection import ActiveWakeWord,",
     "from .wake_word.detection import _jarvis_clip_feed  # JARVIS_CLIPS\nfrom .wake_word.detection import ActiveWakeWord,"),
    ("                # A satellite still in its __init__ has no pipeline yet and is skipped\n",
     "                _jarvis_clip_feed(audio_chunk)\n"
     "                # A satellite still in its __init__ has no pipeline yet and is skipped\n"),
])

# ---- pipeline/standard.py: log recognised text and the reply; stay silent on «…» --------------------
NOTES = '''


# --- JARVIS_CLIPS: notes for the clip list, and the silent reply ---------------------------------------
_JARVIS_SILENT = {"…", "...", "…."}


def _jarvis_note(kind, text):
    import os as _o
    import time as _t
    try:
        path = _o.path.expanduser(_o.environ.get("JARVIS_CLIPS_DIR", "~/wake-clips"))
        _o.makedirs(path, exist_ok=True)
        with open(_o.path.join(path, "notes.log"), "a", encoding="utf-8") as fh:
            fh.write("%.1f\\t%s\\t%s\\n" % (_t.time(), kind, (text or "").replace("\\n", " ")))
        logging.getLogger("jarvis.stt").info("%s: %s", kind, text or "<пусто>")
    except Exception:  # pylint: disable=broad-except
        pass
'''
std = LVA / "pipeline/standard.py"
patch(std, [
    ("            self._continue_conversation = False\n            self._pipeline_active = True\n",
     "            self._continue_conversation = False\n            self._pipeline_active = True\n"
     "            self._jarvis_silent = False\n"),
    ('                stt_text = data.get("text", "").strip()\n',
     '                stt_text = data.get("text", "").strip()\n                _jarvis_note("stt", stt_text)\n'),
    ('            tts_text = data.get("text", "").strip()\n',
     '            tts_text = data.get("text", "").strip()\n            _jarvis_note("tts", tts_text)\n'
     '            if tts_text in _JARVIS_SILENT:\n                self._jarvis_silent = True\n'),
    ("        if (not self._tts_url) or self._tts_played:\n            return\n",
     "        if (not self._tts_url) or self._tts_played:\n            return\n"
     '        if getattr(self, "_jarvis_silent", False):\n'
     '            _LOGGER.info("Jarvis: the phrase was not for him, staying silent")\n'
     "            return\n"),
])
s = std.read_text()
if "_jarvis_note(kind" not in s:
    std.write_text(s.rstrip("\n") + NOTES)
