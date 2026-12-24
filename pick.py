"""Reads the day's script: splits it into welcome + stories and finds the stories the welcome promises."""
import math, re

class Skip(Exception):
    """Today's briefing can't be turned into a good episode. Publish nothing."""

STOP = set("""a an the and or of in on at for to from with by as is are was were be been it its this that these those
today we you your our us new more about after before over into out up his her their he she they will has have had
look cover news story stories update latest major big says say said who what how why than not no all two three""".split())
SAME = {"american": "us", "america": "us", "states": "us", "bans": "ban", "banned": "ban", "chips": "chip", "drones": "drone",
        "wedding": "marry", "married": "marry", "marriage": "marry", "died": "death", "dies": "death", "dead": "death", "killed": "death",
        "deadly": "death", "deaths": "death", "space": "spacex", "rocket": "spacex", "fined": "fine", "fines": "fine", "weapons": "arms",
        "arms": "arms", "sentenced": "sentenc", "sentencing": "sentenc", "soldiers": "troop", "troops": "troop", "sick": "health",
        "hikes": "raise", "raised": "raise", "raises": "raise", "voted": "vote", "votes": "vote", "talks": "meeting", "met": "meeting"}

def stem(w):
    w = SAME.get(w, w)
    for end in ("ings", "ing", "ies", "ed", "es", "s"):
        if w.endswith(end) and len(w) - len(end) >= 4: w = w[:-len(end)]; break
    return w[:6]
def words(t): return {stem(w) for w in re.findall(r"[a-z]+", t.lower().replace("'s", "").replace("’s", "")) if w not in STOP and len(w) > 1}

def split_script(script):
    paras = [p.strip() for p in script.split("\n") if p.strip()]
    for size in (80, 50):               # some days every story is short
        first = next((i for i, p in enumerate(paras) if len(p.split()) >= size), None)
        if not first or first > 6: continue
        stories = []
        for p in paras[first:]:
            if len(p.split()) < size: break
            stories.append(p)
        if len(stories) >= 3:
            return " ".join(paras[:first]), stories, " ".join(paras[first + len(stories):first + len(stories) + 1])
    raise Skip("could not find three full stories")

LEAD = re.compile(r"(?i)^.*?\b(?:look(?:ing)? (?:at|into)|cover(?:ing)?|explor(?:e|ing)|discuss(?:ing)?|bring(?:ing)? you|follow(?:ing)?|(?:start|begin)(?:ing)? with|"
                  r"hear about|learn about|talk(?:ing)? about|examin(?:e|ing)|have|includ(?:e|es|ing)|focus(?:ing)? on|track(?:ing)?|break(?:ing)? down|report(?:ing)? on|(?:are|is)(?! \w+ing\b))\b:?\s+")
def topics(welcome):
    for s in reversed(re.split(r"(?<=[.!?])\s+", welcome)):
        if s.count(",") >= 1 and re.search(r"(?i)today|, and more|this (?:episode|briefing)|coming up|we ", s):
            if re.search(r"(?i)\b(?:version|summary|guide|plain|clear)\b", s) and not re.search(r"(?i)\bwe\b", s): continue
            s = re.sub(r"(?i)^today,?\s+(?!we\b)", "", s)
            if re.match(r"(?i)today|in this|coming|this |on this|we", s) or "we " in s.lower()[:40]: s = LEAD.sub("", s, count=1)
            elif re.search(r"(?i)\b(?:version|summary|guide|news)\b", s.split(",")[1] if "," in s else ""): continue
            s = s.rstrip(".! ")
            s = re.sub(r"(?i),?\s*(?:and|plus)?\s*(?:much )?more(?: \w+){0,3}$", "", s)
            t = [re.sub(r"(?i)^(?:and|plus|as well as)\s+", "", x.strip()) for x in re.split(r"[,;]", s)]
            t = [x for x in t if x]
            if len(t) == 2 and " and " in t[1]: t = [t[0], *t[1].split(" and ", 1)]
            if 2 <= len(t) <= 5: return t[:4]
    return []      # no promise made: the first three stories are used

def meaning(tops, stories):
    """How close each topic is in meaning to each story (small free language model)."""
    try:
        from fastembed import TextEmbedding
        import numpy as np
    except ImportError: return None
    m = TextEmbedding("BAAI/bge-small-en-v1.5")
    v = np.array(list(m.embed([f"Represent this sentence for searching relevant passages: {t}" for t in tops] + [" ".join(s.split()[:60]) for s in stories])))
    v /= np.linalg.norm(v, axis=1, keepdims=True); c = v[:len(tops)] @ v[len(tops):].T
    return ((c - c.mean(1, keepdims=True)) / 0.15).clip(-0.5, 1)     # 0 = like any other story, 1 = clearly this one

def choose(tops, stories):
    """One story per topic. Returns (picks in spoken order, details). A vague topic gets the best guess, two vague topics = skip."""
    if not tops: return [0, 1, 2], []
    bags = [words(s) for s in stories]; n = len(stories)
    idf = lambda w: math.log((n + 1) / (1 + sum(w in b for b in bags))) + 0.15
    head = [words(" ".join(s.split()[:28])) for s in stories]; mean = meaning(tops, stories); score = []
    for k, t in enumerate(tops):
        w = words(t); tot = sum(idf(x) for x in w) or 1
        lex = [sum(idf(x) * (1 if x in head[i] else 0.8) for x in w & bags[i]) / tot for i in range(n)]
        score.append(lex if mean is None else [0.45 * lex[i] + 0.55 * float(mean[k][i]) for i in range(n)])
    best = None
    def go(k, used, total):           # best total match, small bonus for following the order of the briefing
        nonlocal best
        if k == len(tops):
            if best is None or total > best[0]: best = (total, list(used))
            return
        for i in range(n):
            if i not in used: go(k + 1, used + [i], total + score[k][i] - 0.012 * i + (0.05 if not used or i > used[-1] else 0))
    go(0, [], 0.0)
    det = [(t, i + 1, round(score[k][i], 2)) for k, (t, i) in enumerate(zip(tops, best[1]))]
    if sum(d[2] < 0.25 for d in det) >= 2: raise Skip(f"stories do not match the promised topics: {det}")
    for k, d in enumerate(det):         # unclear promise: use the most prominent story that is still free
        if d[2] < 0.25:
            best[1][k] = -1; i = next(i for i in range(n) if i not in best[1]); best[1][k] = i; det[k] = (d[0], i + 1, d[2])
    return sorted(best[1]), det
