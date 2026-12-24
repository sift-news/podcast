"""Makes today's short Sift podcast episode and updates the feed.
python run.py --need        -> prints yes/no: is there a new briefing without an episode?
python run.py               -> makes the episode, checks it, updates state.json and feed.xml
python run.py --add SHA     -> the same for one older briefing (its own date is used)
python run.py --test SHA    -> makes and checks an episode from an older briefing; the feed is not touched"""
import datetime as dt, json, os, sys, tempfile, urllib.request
from email.utils import format_datetime
from html import escape
from pathlib import Path
ROOT = Path(__file__).parent; SITE = "https://sift-news.github.io/podcast/"; DATA = "roshanroytk-ui/sift-data"; KEEP = 60
NAME = "Sift: Short Daily News Briefing"
ABOUT = ("Three news stories in about three minutes, in plain and calm language. Written and voiced with AI. "
         "Hear the full daily briefing in the Sift app, free to download on the App Store and Google Play.")
ENDING = ("And that's your Sift briefing for today. For the full briefing, and the biggest stories explained in depth, listen in the Sift app, "
          "free to download on the App Store and Google Play. This episode was written and voiced with AI. Thanks for spending a few minutes with us. See you tomorrow.")
UTC = dt.timezone.utc

def get(url, tries=4):
    import time
    h = {"User-Agent": "podcast-builder"}
    if url.startswith("https://api.github.com") and os.environ.get("GH_TOKEN"): h["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60) as r: return r.read()
        except Exception:
            if k == tries - 1: raise
            time.sleep(4 * (k + 1))
def load(name): return json.loads((ROOT / name).read_text(encoding="utf-8"))
def latest():
    # script and audio are read from the same saved version, so they always belong together
    sha = json.loads(get(f"https://api.github.com/repos/{DATA}/commits?path=daily_brief.mp3&per_page=1"))[0]["sha"]
    return sha, json.loads(get(f"https://raw.githubusercontent.com/{DATA}/{sha}/daily_content.json"))
def stamp(d): return dt.datetime.fromisoformat(d["updatedAt"]).replace(tzinfo=UTC)
def needed(d, state):
    day = d["updatedAt"][:10]; age = dt.datetime.now(UTC) - stamp(d)
    return age < dt.timedelta(hours=20) and day not in state["skipped"] and all(e["day"] != day for e in state["episodes"])
def cap(t): return t[:1].upper() + t[1:]

def make(sha, d, folder):
    from pick import Skip
    import audio
    for n, (model, second) in enumerate([("base", False), ("base", True), ("small", False), ("small", True)]):
        if (model, second) == ("small", False): audio.stronger()
        try: return attempt(sha, d, folder, second)
        except Skip as e:
            print(f"try {n + 1} failed:", e)
            if n == 3: raise

def attempt(sha, d, folder, second):
    from pick import split_script, topics, choose
    import audio
    welcome, stories, after = split_script(d["audioBrief"]["script"]); tops = topics(welcome); pick, det = choose(tops, stories)
    print("promised:", det or "nothing named, using the first three"); tmp = Path(tempfile.mkdtemp()); mp3 = tmp / "brief.mp3"
    mp3.write_bytes(get(f"https://raw.githubusercontent.com/{DATA}/{sha}/daily_brief.mp3"))
    upto = pick[-1] + 1; blocks = [welcome, *stories[:upto]]; nxt = stories[upto] if upto < len(stories) else after
    words = sum(len(b.split()) for b in blocks); wave = audio.pcm(mp3, limit=int(words / 2.0) + 60)
    cuts = audio.boundaries(wave, [*blocks, " ".join(nxt.split()[:15])], second); edge = [0.0, *cuts]
    parts = [(0.0, cuts[0])] + [(edge[i + 1], edge[i + 2]) for i in pick]
    if len(pick) and pick == list(range(len(pick))): parts = [(0.0, edge[len(pick) + 1])]      # first stories in a row: one clean piece
    day = d["updatedAt"][:10]; date = dt.date.fromisoformat(day); nice = f"{date:%B} {date.day}"
    good = [cap(t) if k == 0 else t for k, (t, _, s) in enumerate(x for x in det if x[2] >= 0.25)]
    title = (", ".join(good) if good else "Today's news in three minutes") + f" | {nice}"
    out = folder / f"{day}.mp3"; audio.build(mp3, ROOT / "assets/ending.wav", parts, out, title)
    rep = audio.check(out, [welcome, *[stories[i] for i in pick]], ENDING); print("parts:", [(round(a, 2), round(b, 2)) for a, b in parts]); print("checks:", rep)
    return {"day": day, "title": title, "topics": [cap(t) for t in good], "bytes": out.stat().st_size, "seconds": round(rep["seconds"]),
            "published": format_datetime(dt.datetime.now(UTC).replace(microsecond=0))}

def feed(state):
    def item(e):
        url = f"{SITE}episodes/{e['day']}.mp3"; li = "".join(f"<li>{escape(t)}.</li> " for t in e["topics"])
        html = (f"<p>In today's short briefing:</p> <ul>{li}</ul> " if li else "<p>Three of today's biggest news stories, in about three minutes.</p>") + \
               f'<p>Hear the full daily briefing in the Sift app, free to download on the App Store and Google Play: <a href="https://sift-news.github.io/">sift-news.github.io</a></p> ' \
               "<p>This episode was written and voiced with AI.</p>"
        return f"""    <item>
      <title>{escape(e['title'])}</title>
      <description><![CDATA[{html}]]></description>
      <link>https://sift-news.github.io/</link>
      <guid isPermaLink="false">sift-short-{e['day']}</guid>
      <pubDate>{e['published']}</pubDate>
      <enclosure url="{url}" length="{e['bytes']}" type="audio/mpeg"/>
      <itunes:duration>{e['seconds']}</itunes:duration>
      <itunes:episodeType>full</itunes:episodeType>
      <itunes:explicit>false</itunes:explicit>
    </item>
"""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>{escape(NAME)}</title>
    <link>https://sift-news.github.io/</link>
    <atom:link href="{SITE}feed.xml" rel="self" type="application/rss+xml"/>
    <language>en-us</language>
    <copyright>Sift</copyright>
    <description>{escape(ABOUT)}</description>
    <itunes:author>Sift</itunes:author>
    <itunes:owner><itunes:name>Sift</itunes:name><itunes:email>sift.news.app@gmail.com</itunes:email></itunes:owner>
    <itunes:image href="{SITE}cover.jpg"/>
    <image><url>{SITE}cover.jpg</url><title>{escape(NAME)}</title><link>https://sift-news.github.io/</link></image>
    <itunes:category text="News"><itunes:category text="Daily News"/></itunes:category>
    <itunes:explicit>false</itunes:explicit>
    <itunes:type>episodic</itunes:type>
{''.join(item(e) for e in state['episodes'])}  </channel>
</rss>
"""

def main():
    from pick import Skip
    a = sys.argv[1:]
    if a[:1] == ["--test"]:
        d = json.loads(get(f"https://raw.githubusercontent.com/{DATA}/{a[1]}/daily_content.json")); out = ROOT / "test"; out.mkdir(exist_ok=True)
        try: print(json.dumps(make(a[1], d, out), indent=1)); print("RESULT", d["updatedAt"][:10], "OK")
        except Skip as e:
            print("RESULT", d["updatedAt"][:10], "SKIP:", e); import audio; f = out / "full.mp3"
            f.write_bytes(get(f"https://raw.githubusercontent.com/{DATA}/{a[1]}/daily_brief.mp3")); h = audio.hear(audio.pcm(f, limit=170)); f.unlink()
            print("HEARD", " ".join(w if k % 12 else f"[{t:.0f}s] {w}" for k, (w, t, _) in enumerate(h)))
        return
    state = load("state.json"); add = a[1] if a[:1] == ["--add"] else None
    if add:
        sha, d = add, json.loads(get(f"https://raw.githubusercontent.com/{DATA}/{add}/daily_content.json")); need = all(e["day"] != d["updatedAt"][:10] for e in state["episodes"])
    else: sha, d = latest(); need = needed(d, state)
    if a[:1] == ["--need"]: print("yes" if need else "no"); return
    if not need: print("Nothing new."); return
    try:
        e = make(sha, d, ROOT / "episodes")
        if add: e["published"] = format_datetime((stamp(d) + dt.timedelta(minutes=30)).replace(microsecond=0))
        state["episodes"] = sorted([e, *state["episodes"]], key=lambda x: x["day"], reverse=True)
        for old in state["episodes"][KEEP:]: (ROOT / "episodes" / f"{old['day']}.mp3").unlink(missing_ok=True)
        state["episodes"] = state["episodes"][:KEEP]; print("made:", e["title"])
    except Skip as e:
        day = d["updatedAt"][:10]; (ROOT / "episodes" / f"{day}.mp3").unlink(missing_ok=True); state["skipped"][day] = str(e); print(f"::warning::No episode for {day}: {e}")
    (ROOT / "state.json").write_text(json.dumps(state, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (ROOT / "feed.xml").write_text(feed(state), encoding="utf-8")
if __name__ == "__main__": main()
