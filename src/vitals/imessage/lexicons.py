"""Keyword sets for tagging messages. Kept here so the lists are easy to tune
without touching sync logic. All matching is word-boundary, case-insensitive.

Tune these to your own corpus and vocabulary — the defaults are starting
points, not canonical lexicons.
"""
from __future__ import annotations

import re

ALCOHOL = [
    # High-precision tokens only. Excluded: "bar" (protein bar, sound bar),
    # "brunch" (often non-alcohol), "shot/shots" (basketball, photography, vaccination),
    # "sour" (food), "ipa" (acronym), "sake" (phrase "for X sake"), "drink/drinks"
    # (water, "let's grab a drink" without execution), "bourbon" (street name),
    # "happy hour" (event name w/o drinking implied).
    "drunk", "wasted", "hammered", "tipsy", "buzzed", "boozy", "booze",
    "hungover", "hangover", "blackout", "blacked out",
    "beer", "beers", "wine", "vodka", "tequila", "whiskey", "whisky",
    "mezcal", "scotch", "martini",
    "cocktail", "cocktails", "margarita", "margaritas",
    "pub", "brewery", "winery",
]

CONFLICT = [
    "fuck", "shit", "hate", "fight", "fighting", "angry", "mad", "pissed",
    "annoyed", "frustrated", "argument", "arguing",
    "anxious", "anxiety", "stressed", "stress", "overwhelmed",
    "exhausted", "tired", "drained", "burned out", "burnt out",
    "fed up", "sucks", "awful", "terrible",
]

POSITIVE = [
    "lol", "lmao", "lmaoo", "haha", "hahaha", "rofl",
    "love", "loved", "amazing", "awesome", "great", "perfect",
    "yay", "wooo", "stoked", "excited", "happy", "fun", "nice",
]

INTIMACY = [
    "love you", "i love you", "miss you", "miss u", "babe", "baby",
    "❤️", "♥️", "💕", "💖", "🥰", "😘", "😍",
]

SLEEP_MENTION = [
    "can't sleep", "cant sleep", "insomnia", "going to bed", "bed time",
    "bedtime", "sleep", "sleepy", "exhausted",
]

WORK_LATE = [
    "still working", "pulling an all", "all-nighter", "stuck at",
    "deadline", "shipping", "deploying",
]


def _compile(words: list[str]) -> re.Pattern[str]:
    parts = []
    for w in words:
        if any(ord(c) > 127 for c in w):
            parts.append(re.escape(w))
        elif " " in w:
            parts.append(re.escape(w))
        else:
            parts.append(r"\b" + re.escape(w) + r"\b")
    return re.compile("|".join(parts), re.IGNORECASE)


PATTERNS: dict[str, re.Pattern[str]] = {
    "alcohol": _compile(ALCOHOL),
    "conflict": _compile(CONFLICT),
    "positive": _compile(POSITIVE),
    "intimacy": _compile(INTIMACY),
    "sleep_mention": _compile(SLEEP_MENTION),
    "work_late": _compile(WORK_LATE),
}


def tag(text: str | None) -> dict[str, int]:
    """Return a dict of category -> match-count for a message text."""
    if not text:
        return {k: 0 for k in PATTERNS}
    return {k: len(p.findall(text)) for k, p in PATTERNS.items()}
