"""Cuts the episode out of the daily briefing and listens to the result."""
import difflib, re, subprocess
from pathlib import Path
import numpy as np, imageio_ffmpeg
from pick import Skip
FF = imageio_ffmpeg.get_ffmpeg_exe(); SR = 16000; _model = None; SIZE = "base.en"

def ff(*a):
    r = subprocess.run([FF, "-hide_banner", *map(str, a)], capture_output=True)
    if r.returncode: raise RuntimeError(r.stderr.decode(errors="replace")[-800:])
    return r
def pcm(f, limit=None):
    a = ff("-i", f, *(["-t", limit] if limit else []), "-ac", 1, "-ar", SR, "-f", "s16le", "-").stdout
    return np.frombuffer(a, np.int16).astype(np.float32) / 32768
def loudness(f):
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", ff("-i", f, "-af", "ebur128=framelog=quiet", "-f", "null", "-").stderr.decode(errors="replace"))
    return float(m[-1])
def stronger():
    """Use the slower, more exact speech model from now on."""
    global _model, SIZE
    _model, SIZE = None, "small.en"
def hear(wave):
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        _model = WhisperModel(SIZE, device="cpu", compute_type="int8")
    seg, _ = _model.transcribe(wave, word_timestamps=True, beam_size=2, condition_on_previous_text=False)
    return [(norm(p), w.start, w.end) for s in seg for w in s.words for p in split(w.word)]

NUM = {str(i): w for i, w in enumerate("zero one two three four five six seven eight nine ten".split())}
def norm(w): return NUM.get(w, w)
def split(t): return re.findall(r"[a-z0-9]+", t.lower().replace("’", "'").replace("'", "").replace("u.s.", "us"))
def toks(t): return [norm(w) for w in split(t)]
def same(a, b): return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()

def boundaries(wave, blocks):
    """blocks = spoken texts in order. Returns the cut time after each block except the last."""
    heard = hear(wave); script = []; ends = []
    for b in blocks: script += toks(b); ends.append(len(script))
    sm = difflib.SequenceMatcher(None, script, [h[0] for h in heard], autojunk=False)
    link = {a + k: b + k for a, b, n in sm.get_matching_blocks() for k in range(n)}
    db = 20 * np.log10(np.sqrt((wave[:len(wave) // 160 * 160].reshape(-1, 160) ** 2).mean(1)) + 1e-9)
    cuts = []
    for e in ends[:-1]:
        l = next((i for i in range(e - 1, e - 7, -1) if i in link), None); r = next((i for i in range(e, e + 7) if i in link), None)
        if l is None or r is None: raise Skip(f"could not match the audio to the script at a story change: {script[e - 8:e]} / {script[e:e + 8]}")
        # the pause between the last word heard before the change and the first one after it
        a = heard[link[l]][2] + 0.22 * (e - 1 - l) - 0.35; b = heard[link[r]][1] - 0.22 * (r - e) + 0.35
        if b - a > 6 or b <= a: raise Skip(f"odd gap at a story change ({a:.1f} to {b:.1f} s)")
        for wide in (0, 0.6):          # word times can be off by up to half a second, so look a little wider if needed
            lo = max(0, a - wide); quiet = db[int(lo * 100):int((b + wide) * 100)] < -40
            runs = np.flatnonzero(np.diff(np.r_[0, quiet.astype(int), 0])).reshape(-1, 2)
            if len(runs) and max(y - x for x, y in runs) >= (22 if not wide else 40): break
        else: raise Skip(f"no clear pause at a story change near {a:.1f} to {b:.1f} s, pauses {[(round(lo + float(x) / 100, 2), round(float(y - x) / 100, 2)) for x, y in runs]}")
        x, y = max(runs, key=lambda q: q[1] - q[0]); cuts.append(float(int(lo * 100) / 100 + (x + y) / 200))
    return cuts

def build(mp3, ending, parts, out, title, cover=None):
    """parts = [(start, end)...] in seconds. Joins them and adds the ending at the same volume."""
    gain = round(max(-10, min(10, loudness(mp3) - loudness(ending))), 2); f = []; lab = ""
    for q, (s, e) in enumerate(parts):
        pad = ",apad=pad_dur=0.7" if q == len(parts) - 1 else ""
        f.append(f"[0:a]atrim={s:.3f}:{e:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.03,afade=t=out:st={e - s - .05:.3f}:d=0.05{pad}[p{q}]"); lab += f"[p{q}]"
    f.append(f"[1:a]aresample=24000,volume={gain}dB,alimiter=limit=0.89:level=disabled,afade=t=in:d=0.02,apad=pad_dur=0.6,aformat=channel_layouts=mono:sample_fmts=fltp[c]")
    f.append(f"{lab}[c]concat=n={len(parts) + 1}:v=0:a=1[o]")
    ff("-y", "-i", mp3, "-i", ending, "-filter_complex", ";".join(f), "-map", "[o]", "-ac", 1, "-ar", 24000, "-b:a", "96k",
       "-map_metadata", -1, "-metadata", f"title={title}", "-metadata", "artist=Sift", "-metadata", "album=Sift: Short Daily News Briefing", out)

def check(out, blocks, ending_text):
    """Listens to the finished episode. Raises Skip if anything is missing, extra, cut off, silent or too loud."""
    wave = pcm(out); secs = len(wave) / SR; heard = hear(wave); h = [x[0] for x in heard]; rep = {"seconds": round(secs, 1)}
    if not 90 <= secs <= 330: raise Skip(f"length is {secs:.0f} s")
    want = []
    for b in [*blocks, ending_text]: want.append(toks(b))
    flat = [w for b in want for w in b]; rep["match"] = round(same(flat, h), 3)
    if rep["match"] < 0.86: raise Skip(f"the spoken words match the script only {rep['match']:.0%}")
    sm = difflib.SequenceMatcher(None, flat, h, autojunk=False); link = {a + k: b + k for a, b, n in sm.get_matching_blocks() for k in range(n)}
    p = 0; seams = []
    for i, b in enumerate(want):
        first = sum((p + k) in link for k in range(6)); last = sum((p + len(b) - 1 - k) in link for k in range(6)); seams.append((first, last))
        if first < 3 or last < 3: raise Skip(f"part {i + 1} seems cut off at its start or end {seams}")
        cov = sum((p + k) in link for k in range(len(b))) / len(b)
        if cov < 0.8: raise Skip(f"part {i + 1} matches only {cov:.0%}, not heard: {[b[k] for k in range(len(b)) if (p + k) not in link][:30]}")
        p += len(b)
    rep["seams"] = seams
    extra = max((b2 - b1 for tag, a1, a2, b1, b2 in sm.get_opcodes() if tag == "insert"), default=0); rep["extra_words"] = extra
    if extra > 5: raise Skip(f"{extra} words that should not be there")
    db = 20 * np.log10(np.sqrt((wave[:len(wave) // 160 * 160].reshape(-1, 160) ** 2).mean(1)) + 1e-9)
    runs = np.flatnonzero(np.diff(np.r_[0, (db < -45).astype(int), 0])).reshape(-1, 2); rep["longest_pause"] = round(float(max((y - x for x, y in runs), default=0)) / 100, 2)
    if rep["longest_pause"] > 2.6: raise Skip(f"a silence of {rep['longest_pause']} s")
    rep["loudness"] = loudness(out); rep["peak"] = round(float(np.abs(wave).max()), 2)
    if not -24 <= rep["loudness"] <= -13: raise Skip(f"volume is {rep['loudness']} LUFS")
    return rep
