"""Which stories get the voice. The ElevenLabs plan covers growth.shorts_voice_per_day voiced videos a day (2); every other video is the same
newsshort look silent, with captions. Instead of first come first served, each story is scored for "needs a voice" and the day's voices go to
the top of the day's candidates.

Score (explained part by part in the record every video carries as `voice_plan`):
  importance   the desk's own score (6 is middling, 10 is the top of a day), 0..3
  breaking     the headline or dek says something happened just now or is severe, +1.5
  people       a story told through a named person, +1; through quotes, +1
  complexity   enough published copy and enough figures that captions alone read thin, up to +1.5
  audience     politics, economy, markets and big-company news over niche topics, 0.3..2
  pictures     a story with one picture held long (autoshort.gather found 1) -2.5, with two -1
Decision: the story takes a voice when it is not already voiced via a shared video, a voice is left today, its score reaches the threshold
(BASE + RISE for every voice already used today, so the second voice needs a bigger story than the first) and it ranks within the
voices left among today's candidates. After END_OF_DAY (UTC) with voices left, the threshold drops to FLOOR: the next good story takes one.
The Short and the trial Reel of a story share one video, so one voice covers both: the decision is made when the video is built and is kept with it.
"""
import re
from datetime import timedelta

from . import desk

BASE, RISE, FLOOR = 5.5, 2.0, 3.5
END_OF_DAY = 18  # UTC hour
AUDIENCE = {"Politics": 2.0, "Economy": 2.0, "Markets": 1.6, "Business": 1.6, "World": 1.6, "Tech": 1.3, "AI": 1.3, "Science": 0.8, "Health": 0.8}
BREAKING = re.compile(r"\b(breaking|urgent|dies|dead|killed|attack|attacks|war|strike|strikes|resigns|arrested|collapse|crash|shuts|shut down|explosion|quake|"
                      r"sues|cyberattack|breach|bans|blocks)\b", re.I)
QUOTE = re.compile(r"[\"“][^\"”]{12,}[\"”]|\b(?:said|says|told|warned|added)\b", re.I)
FIGURE = re.compile(r"[$€£]\s?\d|\d+(?:[.,]\d+)?\s?(?:%|percent|million|billion|trillion)|\b(?:19|20)\d\d\b")


def cap():
    return int(desk.CONFIG.get("growth", {}).get("shorts_voice_per_day", 2))


def score(post, n_pics=None):
    """(total, parts): parts is {name: points}, each part a plain number the record can show."""
    text = " ".join([post.get("headlines", [""])[0], post.get("dek") or ""])
    copy = " ".join([post.get("dek") or "", post.get("body") or ""])
    parts = {}
    parts["importance"] = round(max(0.0, min(3.0, (float(post.get("score") or 0) - 6.0) * 0.75)), 2)
    if BREAKING.search(text):
        parts["breaking"] = 1.5
    if post.get("person"):
        parts["people"] = 1.0
    if QUOTE.search(copy):
        parts["quotes"] = 1.0
    thin = min(1.0, len(copy) / 500) + (0.5 if len(FIGURE.findall(copy)) >= 2 else 0.0)
    if thin >= 0.5:
        parts["complexity"] = round(thin, 2)
    parts["audience"] = AUDIENCE.get(post.get("topic") or "", 0.3) + (0.4 if post.get("company") else 0.0)
    if n_pics is not None and n_pics <= 2:
        parts["pictures"] = -2.5 if n_pics <= 1 else -1.0
    return round(sum(parts.values()), 2), parts


def pool(now):
    """Today's candidates: stories published within the day that a video can be made of (the trial lane's and the Shorts lane's own rules)."""
    out = []
    for p, _ in desk.posts():
        if p.get("status") not in ("published", "web") or p.get("kind") in desk.NO_CROSSPOST or p.get("topic") == "Sport" or not p.get("headlines"):
            continue
        pub = p.get("published") or p.get("created") or ""
        if pub[:10] == f"{now:%Y-%m-%d}" or (pub and now - desk._stamp(pub) < timedelta(hours=18)):
            out.append(p)
    return out


def decide(post, n_pics, used, now=None, candidates=None):
    """The record: {voiced, score, parts, threshold, rank, left, why}. `used` is the voiced videos made today (distinct stories)."""
    now = now or desk.now()
    total, parts = score(post, n_pics)
    left = cap() - used
    late = now.hour >= END_OF_DAY
    threshold = FLOOR if late else BASE + RISE * used
    rec = {"score": total, "parts": parts, "threshold": threshold, "left": left, "late": late}
    if left <= 0:
        return dict(rec, voiced=False, rank=None, why="the day's voices are used")
    # owner, 11 Dec 2026: the paid voice is not rationed; every Short takes it until the month's credits run out, then the free narration
    if desk.CONFIG.get("growth", {}).get("shorts_voice_spend"):
        return dict(rec, voiced=True, rank=None, why="every Short is voiced while the credits last")
    others = sorted((score(p)[0] for p in (candidates if candidates is not None else pool(now)) if p.get("id") != post.get("id")), reverse=True)
    rank = sum(1 for s in others if s > total)
    rec["rank"] = rank
    if total < threshold:
        return dict(rec, voiced=False, why=f"score {total} is under the threshold {threshold}")
    if not late and rank >= left:
        return dict(rec, voiced=False, why=f"{rank} bigger stories today for the {left} voice(s) left")
    return dict(rec, voiced=True, why="late in the day, the next good story" if late and total < BASE + RISE * used else "top of the day's candidates")
