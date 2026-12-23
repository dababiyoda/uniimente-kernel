"""Ordinary words, rewritten by a model into sentences GREG already reads, then read by GREG's own parser.

Alfonso writes "the magazine won't take anything over 1200 words, does ~/essay.txt fit?". GREG can do that job, but its
planner reads only a small controlled language. A model he selected (a free local one is enough) rewrites the request;
it plans nothing. Three things then stand between its rewriting and a proposal:

* GREG's own parser has to read every sentence of it (``greg.templates``, ``greg.planner``), as if he had typed it;
* ``problems`` compares it with what he wrote, with no model. ``Said`` reads his words into a table: every number with the
  thing it belongs to, its unit, whether it is a most or a least, a cost or a gain; who must come before whom; which way
  each link goes. Every number in the rewriting has to be one of his, used once, for the same thing in the same sense, and
  none of his may be left over; nor may a clause about those things that the sentences do not say. ``outside`` names what
  no such sentence can say (either/or, a deadline, two machines, "2 more than", "and email it"). A slip the model can put
  right is sent back to it once. What only he can settle (an ``Ask``) goes to him, never to the model: told that a right
  rewriting is wrong, a model obliges;
* the proposal shows the sentences, and nothing runs until he signs it.

The prompt fits the 4,096-token context Ollama uses by default; the whole-mission prompt of ``planner.model_route`` does
not. A request that is none of these jobs is left to the routes after this one.
"""
from __future__ import annotations

import difflib
import re
import subprocess
from pathlib import Path

KINDS = {      # what the model may answer -> the planner route that has to read it
    "check_file": "template:verify-download", "word_limit": "template:word-limit", "file_search": "template:file-search",
    "network": "template:network-in-words", "plan": "template:plan-in-words", "portfolio": "template:portfolio-in-words",
    "schedule": "template:schedule-in-words", "repositories": "template:engineering-brief"}
# Where the parser did not understand, a rewriting may help; so too where one word ("pins", "note") chose the route. Where it
# understood and asked (which phrase is the "not" about? which repository?), its own question stands.
HERE = re.compile(r"does not exist on this body|may only read under")          # his words were read; what is missing is a file, not a meaning
RETRY = {KINDS[k] for k in ("check_file", "word_limit", "network", "plan", "portfolio", "schedule")} | {
    "template:repo-guardian", "template:workspace-note"}
MAX_REQUEST = 2000          # characters: longer requests do not fit beside the examples in a small local context
LIKELY = re.compile(r"\d|/|[\"\u201c]|\b(?:repo|repos|repository|repositories|codebase|code|route|words?|hours?)\b", re.I)

SYSTEM = '''You rewrite one request into fixed sentences. You never answer it, solve it or add advice.
Reply with one JSON object and nothing else: {"kind": "...", "sentences": ["...", "..."]}
or, when it is one of the kinds but a number, name, direction or goal is missing or stated two ways:
{"kind": "unclear", "question": "one short question"}
or, when the person wants something else (writing, research, advice, a change), even if words like "check", "brief", "limit" or "schedule" appear:
{"kind": "none", "question": "what they want, in a few words"}

Kinds and their exact sentences (N is a number in digits; keep every number, name, path and quoted phrase as written):
check_file (does a file match its published SHA-256): "Verify PATH against SHA-256 DIGEST."
word_limit (is a file short enough): "Is PATH at most N words?" for "N or less", "no longer than N", "max N", "nothing over N". "Is PATH under N words?" only for "under N", "fewer than N", "less than N", "below N".
file_search (does a file say a phrase, or never say it): "Confirm PATH mentions \\"phrase\\"." or "Confirm PATH never mentions \\"phrase\\"." Several phrases: "Confirm PATH mentions \\"a\\", \\"b\\"."
network (the shortest way, or the most that can be moved, between two places): one sentence per link, "A to B: N." when it goes one way only, "A and B: N." when it goes both ways. Then one question: "Shortest route from A to C." or "Maximum flow from A to C."
plan (how many of each thing to make): "Maximize N x + N y." with the profit of one of each, or "Minimize N x + N y." with the cost of one of each. Then one sentence per limit: "N x + N y <= N." Use ">=" for at least and "=" for exactly. A total counts every thing: "x + y <= N." A limit on one thing names only that thing: "x >= N."
portfolio (which projects or offers to take): "X earns N." or "X costs N." for every item, "X needs Y." for every item that needs another, An item with a price and a return gets both: "X costs N." and "X earns N." "Spend at most N." only if a spending limit is stated. Then "Which should I do?"
schedule (what order to run jobs in): "Shift: N hours." "X takes N hours." for every job, "X before Y." when X must be finished before Y starts. Then "One machine; one job at a time." "Minimize total completion time."
repositories (how code repositories are doing or what happened in them lately, without changing them): "Give me an engineering brief on NAME and NAME." NAME is the last part of the path.

Names are one word: write "online store" as online_store. Use the same spelling every time. Leave out units, dollar signs and commas inside numbers. If amounts mix units (minutes and hours, a price and a cost), answer unclear. A file path with a limit or a phrase is clear.'''

EXAMPLES = (
    ("is ~/w/bio.txt short enough? they cap it at 80 words",
     '{"kind": "word_limit", "sentences": ["Is ~/w/bio.txt at most 80 words?"]}'),
    ("Does /d/offer.txt say \"net thirty\" anywhere? it had better not",
     '{"kind": "file_search", "sentences": ["Confirm /d/offer.txt never mentions \\"net thirty\\"."]}'),
    ("quickest way from the farm to town: farm to mill is 7 km, mill to town 2 and you can go either way on both. there's "
     "also a one way track from the farm to town, 11 km",
     '{"kind": "network", "sentences": ["farm and mill: 7.", "mill and town: 2.", "farm to town: 11.", "Shortest route from farm to town."]}'),
    ("the most crates an hour from dock to shop, belts only run one way: dock to lift 12, lift to shop 9, dock to ramp 6, ramp to shop 8",
     '{"kind": "network", "sentences": ["dock to lift: 12.", "lift to shop: 9.", "dock to ramp: 6.", "ramp to shop: 8.", "Maximum flow from dock to shop."]}'),
    ("I make $15 on a lamp, $9 on a clock and $7 on a frame. Lamps take 3 hours and 2 screws, clocks 1 hour and 5 screws, frames 2 "
     "hours and 4 screws. I have 90 hours and 200 screws and won't sell over 25 frames. best profit?",
     '{"kind": "plan", "sentences": ["Maximize 15 lamps + 9 clocks + 7 frames.", "3 lamps + 1 clocks + 2 frames <= 90.", '
     '"2 lamps + 5 clocks + 4 frames <= 200.", "frames <= 25."]}'),
    ("cheapest way to make exactly 80 bags, small or large? small ones cost me 2 bucks, large 3, and I need at least 20 large",
     '{"kind": "plan", "sentences": ["Minimize 2 small + 3 large.", "small + large = 80.", "large >= 20."]}'),
    ("a new truck costs 9,000. the delivery contract pays 14,000 but we'd need the truck and the loading dock, and the dock is "
     "2,500. what's worth doing?",
     '{"kind": "portfolio", "sentences": ["truck costs 9000.", "delivery_contract earns 14000.", "dock costs 2500.", '
     '"delivery_contract needs truck and dock.", "Which should I do?"]}'),
    ("one lathe, 9 hour day. gears 4h, shafts 2h, pins 1h, and the pins wait until the gears are finished. get everything done as "
     "early as possible on average",
     '{"kind": "schedule", "sentences": ["Shift: 9 hours.", "gears takes 4 hours.", "shafts takes 2 hours.", "pins takes 1 hours.", '
     '"gears before pins.", "One machine; one job at a time.", "Minimize total completion time."]}'),
    ("hows it going in /w/atlas and /w/hermes, anything new? hands off, just look",
     '{"kind": "repositories", "sentences": ["Give me an engineering brief on atlas and hermes."]}'),
    ("check my cover letter for typos and make it warmer", '{"kind": "none", "question": "edit a cover letter"}'),
    ("fastest route from the depot to the port? depot to yard is 5 miles and yard to port is a bit more",
     '{"kind": "unclear", "question": "How far is it from the yard to the port?"}'),
)

UNITS = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                                    "sixteen seventeen eighteen nineteen".split())}
UNITS |= {w: 10 * n for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)} | {"dozen": 12, "couple": 2}
NUMBER_WORDS = set(UNITS)
SCALES = {"hundred": 100, "thousand": 1000, "grand": 1000, "k": 1000, "million": 10 ** 6}
URL = re.compile(r"\b[a-z][a-z+.-]*://\S+|\bwww\.\S+", re.I)
PATH = re.compile(r"(?<![\w:/.~<])~?/[^\s'\"`\u201c\u201d\u2018\u2019\u2014,;?!()]+")
DIGEST = re.compile(r"\b[0-9a-fA-F]{64}\b")
SHA = re.compile(r"\bsha-?\s?256(?:sum)?\b", re.I)
DIGITS = re.compile(r"(?<![\w.])[$\u00a3\u20ac]?(?P<n>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?P<over>\s?/\s?\d+)?"
                    r"(?:\s*(?P<scale>k|thousand|grand|million|hundred)\b)?(?P<th>st|nd|rd|th)?(?P<pct>\s?%|\s+percent\b)?")
TIME = {"h": "hour", "hr": "hour", "hour": "hour", "m": "minute", "min": "minute", "minute": "minute", "sec": "second", "second": "second",
        "s": "second", "day": "day", "week": "week", "month": "month", "year": "year", "night": "day"}
MONEY = {"dollar", "buck", "usd", "euro", "pound", "cent"}
NOT_UNITS = set("a an the and or but of to from for per on in at is are if by with as each every than then so when more less fewer apiece it "
                "we i you they that this which was were would will can could should do does total max maximum min minimum tops before after "
                "until only plus also not no both all long".split())
NEG = r"(?:\b(?:not|no|never|none|nothing|nobody|cannot|without|neither|nor|isnt|dont|doesnt|cant|wont|shouldnt|arent|didnt|couldnt)\b|n['\u2019]t\b)"
MOST = r"(?:at most|up to|(?:no|not) (?:more|longer|bigger|greater|higher) th[ae]n|max(?:imum)?|limit(?:ed|['\u2019]?s)?|cap(?:s|ped)?(?: (?:it|them|us|me|you))?|within|only|" \
       r"not exceed|fits? (?:in|into|inside)|tops|ceiling|room for|cut-?off|(?:chops?|cuts?|lops?|slices?|trims?) (?:\w+ )?off (?:anything|everything|whatever(?:['\u2019]?s| is)?) (?:past|over|after|beyond|above)|cuts? (?:(?:it|them|us|me|you) )?off|allow(?:s|ed)?(?: (?:us|me|you))?|only get|" \
       r"gave (?:us|me)|gives? (?:us|me)|keep (?:it|this|that)|at or (?:under|below)|<=?)"
LEAST = r"(?:at least|min(?:imum)?|(?:no|not) (?:fewer|less|shorter) th[ae]n|at or (?:over|above)|>=?)"
BAD = r"\b(?:reject\w*|toss\w*|bin|bins|binned|fail\w*|cuts? (?:\w+ )?off|refus\w+|disqualif\w+|too (?:short|long)|in trouble|thrown out|throw \w+ out|shouldn['\u2019]?t be|" \
      r"not supposed to|doesn['\u2019]?t count|won['\u2019]?t (?:take|read|accept)|sent back|returned)\b"
UNDER, OVER = r"(?:under|below|(?:less|fewer|shorter|lower) th[ae]n)", r"(?:over|above|past|beyond|exceeds?|(?:more|longer|greater|higher) th[ae]n)"
LEAD = r"(?:\s|\$|:|\b(?:the|a|an|of|is|are|to|at|be|about|around|just|another|total|only|word|count|limit)\b)*$"
COST = re.compile(r"\bcosts?\b|\bgoing out\b|\bexpenses?\b|\bcosting\b|\bspend\w*\b|\bpric(?:e|ed|ing)\b|\bset\w* (?:\w+ )?back\b|\b(?:i|we|you)\b[^,.;]{0,24}\bpay\b|\bpay(?:ing)? for\b|"
                  r"\bto pay\b|\bfees?\b|\brun(?:s|ning)? (?:us|me|you)\b|\bbuy(?:ing)?\b", re.I)
GAIN = re.compile(r"\bearn\w*\b|\bcoming in\b|\bincome\b|\bpulls? in\b|\btakes? in\b|\bpays?\b|\bpaying\b|\bmak(?:e|es|ing)\b|\bmade\b|\bbring\w*\b|\breturns?\b|\bnets?\b|\bclears?\b|\bprofits?\b|\bgross\w*\b|"
                  r"\bworth\b|\bmargin\b|\bsells?\b|\bgoes? for\b", re.I)
SELL = re.compile(r"\bsells?\b|\bselling\b|\bcharg\w+\b|\bgo(?:es)? for\b|\bpriced?\b|\brevenue\b", re.I)
HAVE = re.compile(r"\b(?:have|has|got|having|available|left|budget|free|there(?:'s| is| are)|i've|we've|on hand|to spend|to work with)\b", re.I)
WANT = re.compile(r"\b(?:want|wants|need|needs|order(?:ed|s)?|cover|fill|deliver|ship|require[sd]?|promis\w+|commit\w+|owe|booked|have to (?:make|ship|deliver)|must)\b", re.I)
PERSON = re.compile(r"\b(?:i|we|you|they|customers?|people)(?:['\u2019](?:d|ll|re|ve))?(?:\s+(?:would|will|do|also|really|only|still|just|can|could|have to|had to))*\s*$", re.I)
VERB = re.compile(r"\s*(?:['\u2019]\w+\s*)?(?:would|will|can|could|does|do|is|are|was|has|have|costs?|earns?|pays?|makes?|brings?|takes?|needs?|requires?|returns?|gets?|won|don|doesn|isn)\b", re.I)
GOALS = {      # each fixed goal -> what the person has to have said for it
    "maximize": r"\b(?:most|max\w*|best|biggest|highest|largest|greatest|top|as (?:much|many) \w+ as|make more)\b",
    "minimize": r"\b(?:least|min(?:imum|imi[sz]e\w*|imal)?|cheap\w*|lowest|smallest|low|less|fewest|save)\b",
    "shortest route": r"\b(?:short\w*|quick\w*|fast\w*|cheap\w*|closest|least|best (?:way|route)|minim\w*)\b",
    "maximum flow": r"\b(?:most|max\w*|as (?:much|many)|how (?:much|many)|highest|biggest)\b",
    "total completion time": r"\b(?:earl\w+|soon\w*|quick\w*|wait\w*|total|sum|add\w*|average|as small|minim\w*|lowest|least)\b"}
LINK = re.compile(r"\b(?:(?P<for>(?:needed|required|used|necessary|essential) (?:for|by|to do))|"
                  r"(?P<needs>(?:needs? to|have to|has to|had to|must|got to|gotta|got ta) (?:first )?(?:buy|get|hire|rent|lease|build|own|have|take on)|calls? for|means (?:buying|getting|hiring|renting|building)|"
                  r"needs?|requires?|depends? on|waits? (?:for|on)|relies on|rely on|without|unless|(?:only )?(?:after|once)|as soon as|only (?:\w+ ){0,2}(?:if|when|after|once)|"
                  r"until|till|follows?|(?:if|when) (?:we|i|you) (?:buy|get|hire|rent|have|do|own))|(?P<then>before|ahead of|prior to|then))\b", re.I)
ONE_WAY = re.compile(r"\bone[- ]?way\b|\b(?:one|single|same|that) direction\b|\bonly (?:flows?|goes?|runs?|pumps?|moves?)\b|\bcan['\u2019]?t (?:go|come|drive|run) back\b|\bonly\b[^.;]{0,24}\bin the (?:direction|order|way)s? (?:i |we )?(?:list|said|say|g[ai]v|wrote|show|name|describ)\w*|\bempty\b[^.;]{0,12}\bback\b|\bback empty\b|\bno way back\b", re.I)
BOTH_WAYS = re.compile(r"\btwo[- ]?way\b|\b(?:both|either|each) (?:ways?|directions?)\b|\bback and forth\b|\bthere and back\b|\beach other\b", re.I)
FORMS = {      # the only sentences a rewriting may hold; N, X and the rest are read from them below
    "check_file": [r"Verify (?P<path>\S+) against SHA-256 (?P<digest>[0-9a-fA-F]{64})\."],
    "word_limit": [r"Is (?P<path>\S+) (?P<bound>at most|under) (?P<n>[\d,]+) words\?"],
    "file_search": [r"Confirm (?P<path>\S+) (?P<never>never )?mentions (?P<phrases>\"[^\"]+\"(?:, \"[^\"]+\")*)\."],
    "network": [r"(?P<a>\S+) (?P<how>to|and) (?P<b>\S+): (?P<n>\d+(?:\.\d+)?)\.", r"(?P<ask>Shortest route|Maximum flow) from (?P<s>\S+) to (?P<t>\S+?)[.?]"],
    "plan": [r"(?P<sense>Maximize|Minimize) (?P<goal>[^<>=]+?)\.", r"(?P<left>[^<>=]+?) (?P<op><=|>=|=) (?P<n>\d+(?:\.\d+)?)\."],
    "portfolio": [r"(?P<x>\S+) (?P<verb>earns|costs) (?P<n>\d+(?:\.\d+)?)\.", r"(?P<who>\S+) needs (?P<what>[^.]+)\.", r"Spend at most (?P<limit>\d+(?:\.\d+)?)\.",
                  r"(?P<end>Which should I do\?)"],
    "schedule": [r"Shift: (?P<shift>\d+) hours?\.", r"(?P<x>\S+) takes (?P<n>\d+) hours?\.", r"(?P<first>\S+) before (?P<second>\S+?)\.",
                 r"(?P<end>One machine; one job at a time\.|Minimize total completion time\.)"],
    "repositories": [r"Give me an engineering brief on (?P<names>.+?)\."]}
MEASURES = {"mile": "miles", "mi": "miles", "km": "km", "kilometer": "km", "kilometre": "km", "meter": "metres", "metre": "metres", "yard": "yards",
            "foot": "feet", "feet": "feet", "ft": "feet", "block": "blocks"} | {v: v + "s" for v in set(TIME.values())}
RELATIVE = re.compile(r"[\s-]*(?:(?!or\b|and\b|no\b|not\b)[a-z]+\s+){0,2}(?:more|less|fewer|longer|shorter|extra|further|cheaper|higher|lower|on top)\b(?! (?:hours?|days?)\b)", re.I)
NEEDING = re.compile(r"need|require|depend|wait|rel(?:y|ies)|buy|get|hire|rent|have to|must|calls?\b|means|build|follow", re.I)
PART = r"(?:abstract|intro(?:duction)?|summary|body|sections?|chapters?|pages?|title|headings?|paragraphs?|references|bibliography|footnotes?|appendix|appendices|conclusion|clause|captions?|quotes?)"
GROUP = r"(?:both(?: of (?:them|these|those))?|either(?: one)?|(?:each|all|either|neither) of (?:them|these|those)|(?:all )?(?:two|three|four)(?: of (?:them|these|those))?|neither|all of (?:them|these|those))"
CHANGES_IT = re.compile(NEG + r"|\b(?:only|unless|if|except|instead|same|too|already|own|owns|owned|cancell?ed|promised|committed|given|must|have to|has to|had to|needs? to|every|"
                        r"more|less|fewer|most of|than|twice|double|triple|half|first|last|next|priorit\w+|urgent\w*|rush|closed|shut|blocked|avoid\w*|skip\w*|stop\w*|pick up|via|through|"
                        r"so (?:do|does|did|is|are|would|will|has|have)|as well|likewise|while|until|till|once|before|after|then|follow\w*|depend\w*|require\w*|without|rel(?:y|ies)|wait\w*)\b", re.I)
HOLE = re.compile(r"\b(?:await\w*|(?:not|isn['\u2019]?t|hasn['\u2019]?t been) (?:yet )?(?:known|decided|settled|confirmed|sure|certain)|(?:don|doesn|didn)['\u2019]?t (?:know|remember|recall)|no idea|unknown|tbd|tbc|to be (?:confirmed|decided)|"
                  r"haven['\u2019]?t (?:got|heard|decided|measured|worked out)|can['\u2019]?t (?:remember|recall)|forg[eo]t(?:ten)?|escapes me|waiting (?:on|for) (?:a |the )?(?:quote|price|number|figure)s?)\b"
                  r"(?!\s+(?:which|what|how|where|who|about|to\b))", re.I)
ACT = r"(?:^|[.!?;,]\s*|\b(?:and|then|please|pls|can you|could you|would you|just|also|go)\s+)(?:%s)\b(?!\s+(?:limit|count|sure))"
SENDS = r"e-?mail|send|forward|post|publish|submit|notify"
CHANGES = SENDS + r"|print|book|buy|text|upload|deploy|merge|delete|remove|rename|move|replace|rewrite|trim|shorten|cut|fix|edit|change|update(?! (?:me|us)\b)|translate|get rid of|summari[sz]e|proof-?read|sign|back up|roll back|clean up"
WRITES = CHANGES + r"|write|draft|save|create|compose|add|insert|put|make"


def _forms(word: str) -> set:
    """A word and what it may be the plural of: cookies -> cookie, cooky; capes -> cape, never cap."""
    w = word.lower()
    if len(w) > 4 and w.endswith("ies"):
        return {w, w[:-1], w[:-3] + "y"}
    if len(w) > 4 and w.endswith("ves"):
        return {w, w[:-1], w[:-3] + "f", w[:-3] + "fe"}
    if re.search(r"(?:s|x|z|ch|sh|o)es$", w):
        return {w, w[:-1], w[:-2]}
    return {w, w[:-1]} if len(w) > 2 and w.endswith("s") and not w.endswith("ss") else {w}


def _singular(word: str) -> str:
    w = word.lower()
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if re.search(r"(?:ss|x|z|ch|sh)es$", w):
        return w[:-2]
    return w[:-1] if len(w) > 2 and w.endswith("s") and not w.endswith("ss") else w


SHORT = [(re.compile(rf"(?<![\w/~.\-]){a}(?![\w/\-])", re.I), b) for a, b in (      # how people type -> what it stands for; only where the letters stand alone
    (r"w/o", "without"), (r"w/", "with "), (r"b4", "before"), (r"'?till?", "until"), (r"n", "and"), (r"r", "are"), (r"u", "you"), (r"ur", "your"), (r"shd", "should"),
    (r"wld", "would"), (r"cld", "could"), (r"wr?ds", "words"), (r"abt", "about"), (r"cuz|coz|bc", "because"), (r"btwn?", "between"), (r"1[- ]?way", "one way"),
    (r"2[- ]?way", "two way"), (r"thru", "through"), (r"poss", "possible"), (r"em", "them"), (r"gotta", "have to"), (r"mins", "minutes"), (r"hrs", "hours"))]


def _spelled(text: str) -> str:
    """Typed shorthand written out, outside quotes, for reading only: "hats b4 jackets", "cant have it w/o a hood"."""
    from greg.planner import PHRASE
    if len(re.findall(r"(?<![\w'\u2019])[nru](?![\w'\u2019])", text)) == 1 and re.search(r"\b[a-m]\b(?!['\u2019])", re.sub(r"\ba\b", "", text)):
        text = re.sub(r"(?<![\w'\u2019])([nru])(?![\w'\u2019])", "\\1\u200b", text)      # n beside k and m is a name
    def out(piece):
        for pattern, plain in SHORT:
            piece = pattern.sub(plain, piece)
        return re.sub(r"(?<=[A-Za-z)])\s*\+\s*(?=[A-Za-z(])", " and ", re.sub(r"(?<=[\w)])\s+[/|]\s+(?=[\w(])", "; ", piece))
    at, done = 0, ""
    for m in PHRASE.finditer(text):
        done, at = done + out(text[at:m.start()]) + m[0], m.end()
    return (done + out(text[at:])).replace("\u200b", "")


def _layout(text: str) -> str:
    """A line of a list is a sentence and its bullet or number is layout; a line that only wrapped goes on."""
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if len(lines) < 2:
        return text
    out = ""
    for before, line in zip([None, *lines], lines):
        marked = re.sub(r"^(?:\d{1,2}[.)]|[-*\u2022\u2013])\s+", "", line)
        wrapped = before and marked == line and (re.search(r"(?:,|&|\b(?:and|or|the|a|of|to))$", before, re.I) or len(before) > 60 and line[0].islower())
        out += "" if before is None else " " if wrapped or re.search(r"[.;?!:]$", before) else ". "
        out += marked
    return out


def _same(a: str, b: str) -> bool:
    return bool(_forms(a) & _forms(b))


class Ask(str):
    """A doubt only he can settle: it goes to him at once, and the model is not told which way to change its answer."""


class Number:
    """One number he wrote: where, how much, of what, whose."""

    def __init__(self, start, end, value, *, word=False, odd=""):
        self.start, self.end, self.value, self.word, self.odd = start, end, value, word, odd
        self.unit = self.soft = self.period = None                # its own unit; the one before it, when it has none
        self.owners, self.direct, self.bound, self.money = [], False, None, None
        self.stock, self.group = "", []                           # "of flour"; the things it covers together ("25 benches and stools")
        self.each = self.count = self.rate = False


class Said:
    """His words as a table. No model. ``names`` are the things the rewriting names, looked up in what he wrote."""

    def __init__(self, text: str, names=()):
        from greg.planner import PHRASE
        def blank(m):
            return " " * len(m[0])
        text = _spelled(URL.sub(blank, _layout(text)))
        quoted = [(m, next(g for g in m.groups() if g is not None)) for m in PHRASE.finditer(text)]
        for m, inside in quoted:                                   # a path in quotes is a path, not a phrase to look for
            if PATH.fullmatch(inside):
                text = text[:m.start()] + " " + inside + " " + text[m.end():]
        self.whole, self.names = text, list(names)
        self.paths = [m[0].rstrip(".:") for m in PATH.finditer(PHRASE.sub(blank, text))]
        self.phrases = [next(g for g in m.groups() if g is not None) for m in PHRASE.finditer(text)]
        self.about = " ".join(PATH.sub(lambda m: " PATH" + ("." if m[0][-1] in ".:" else ""), PHRASE.sub(" PHRASE ", text)).split())      # for reading what is said about a phrase or a file
        self.digests = [d.lower() for d in DIGEST.findall(text)]
        for pattern in (DIGEST, PHRASE, PATH, SHA):
            text = pattern.sub(lambda m: " " * len(m[0]), text)
        self.text = text
        self.words = {w.lower() for w in re.findall(r"[A-Za-z]+|\d+", text)}
        self.numbers = self._read_numbers()
        if len(self.numbers) > 150:
            raise ValueError("more numbers than one request can hold")
        inside = [(n.start, n.end) for n in self.numbers]

        def split(pattern):
            cuts = [m.span() for m in re.finditer(pattern, text, re.I) if not any(a <= m.start() < b for a, b in inside)]
            edges = [0, *[x for c in cuts for x in c], len(text)]
            return [(a, b) for a, b in zip(edges[::2], edges[1::2])]
        self.sentences = split(r"[.;?!](?=\s|$)")
        self.clauses = split(r"[.;?!](?=\s|$)|,(?!\d{3}\b)|[()]|\s[-\u2013\u2014]+\s")
        self.pieces = split(r"[.;?!](?=\s|$)|,(?!\d{3}\b)|[():]|\s[-\u2013\u2014]+\s|\b(?:and|but|while|plus|or|so|then)\b")
        self.items = self._find_items()
        self.numbers = [n for n in self.numbers if not any(a <= n.start and n.end <= b and re.search(r"\d", name) for a, b, name in self.items)]       # "Exit 9"
        self._describe()

    def _read_numbers(self) -> list:
        text, out = self.text, []
        for m in DIGITS.finditer(text):
            if m["th"]:
                continue                                           # "the 14th" is a date or a rank, not an amount
            value = float(m["n"].replace(",", "")) * SCALES.get((m["scale"] or "").lower(), 1)
            out.append(Number(m.start(), m.end(), value, odd="a percentage" if m["pct"] else "a fraction" if m["over"] else ""))
        taken = [(n.start, n.end) for n in out]
        total, group, start, end = 0, 0, None, 0
        for m in [*re.finditer(r"[A-Za-z]+|[^A-Za-z\s-]", text), None]:
            w = m[0].lower() if m else "."
            if m and any(a <= m.start() < b for a, b in taken):
                w = "."
            if w in UNITS or (w in SCALES and w != "k" and (start is not None or w in ("hundred", "thousand", "million"))):
                start = m.start() if start is None else start
                end = m.end()
                if w in UNITS:
                    group = group * UNITS[w] if w == "dozen" and group else group + UNITS[w]
                else:
                    group = max(group, 1) * SCALES[w]
                    total, group = (total + group, 0) if SCALES[w] >= 1000 else (total, group)
            elif start is not None and not (w == "and" and (total or group >= 100)):
                out.append(Number(start, end, float(total + group), word=True))
                total, group, start = 0, 0, None
        for m in re.finditer(r"\bhalf\b(?! (?:the time|of the time))|\b(?:a|one|two|three)[- ](?:quarter|third)s?\b|\b(?:quarter|third) of\b", text, re.I):
            out.append(Number(m.start(), m.end(), .5, word=True, odd="a fraction"))
        for m in re.finditer(r"\b(?:takes?|is|are|needs?|lasts?|about|just|only|for)\s+(an?)\s+(?:hour|minute|day)\b(?! and)", text, re.I):
            out.append(Number(m.start(1), m.end(1), 1.0, word=True))
        out = [n for n in out if not re.match(r"[- ]?ways?\b", text[n.end:], re.I) and not (              # "two-way" says how, not how many
            n.word and n.value == 1 and re.search(r"\b(?:either|which|any|no|every|each|this|that|other|another|right|wrong|best|next|last)\s+$", text[:n.start], re.I))]       # "either one"
        return sorted(out, key=lambda n: n.start)

    def _find_items(self) -> list:
        tokens = [(m.start(), m.end(), m[0]) for m in re.finditer(r"[A-Za-z]+\d*|\d+", self.text)]
        parts, found, used = {n: n.replace("-", "_").split("_") for n in self.names}, [], set()
        shouted = any(len(t[2]) == 1 and t[2].isupper() and t[2] not in "AI" for t in tokens)
        for name in sorted(self.names, key=lambda n: -len(parts[n])):              # the longest name first: "hotel job" is not "job"
            words = parts[name]
            for i in range(len(tokens) - len(words) + 1):
                run = tokens[i:i + len(words)]
                if used & set(range(i, i + len(words))) or not all(_same(t[2], w) for t, w in zip(run, words)):
                    continue
                if len(name) == 1 and shouted and not run[0][2].isupper():
                    continue                                       # "a" the article beside A, B and C the things
                used |= set(range(i, i + len(words)))
                found.append((run[0][0], run[-1][1], name))
        for i, (a, b, word) in enumerate(tokens):                                  # "the salsa" for red_salsa, when only one name has the word
            holders = [n for n in self.names if len(parts[n]) > 1 and any(_same(word, w) for w in parts[n])]
            if i not in used and len(holders) == 1 and (len(word) > 2 or word.isupper() or word.isdigit()):
                found.append((a, b, holders[0]))
        return sorted(found)

    def _span(self, spans, at) -> tuple:
        return next(((a, b) for a, b in spans if a <= at <= b), (0, len(self.text)))

    def _between(self, a, b) -> list:
        return [i for i in self.items if a <= i[0] and i[1] <= b]

    def _describe(self) -> None:
        text, last = self.text, None
        for i, n in enumerate(self.numbers):
            sentence, piece = (self._span(s, n.start) for s in (self.sentences, self.pieces))
            before = text[max(sentence[0], self.numbers[i - 1].end if i else 0):n.start]
            after = text[n.end:min(sentence[1], self.numbers[i + 1].start if i + 1 < len(self.numbers) else len(text))]
            unit = re.match(r"[\s-]*([A-Za-z]+)", after)
            word = _singular(unit[1]) if unit else ""
            if text[n.start] in "$\u00a3\u20ac" or word in MONEY:
                n.unit = "money"
            elif unit and not re.match(r"[\s-]*[,.;:]", after):
                item = next((x for x in self.items if x[0] == n.end + unit.start(1)), None)
                if word in TIME and (len(word) > 1 or unit.start(1) == 0):
                    n.unit = TIME[word]
                elif not item and unit[1].lower() not in NOT_UNITS and not VERB.match(unit[1]):
                    n.unit = word
            if m := re.match(r"\s*(?:[A-Za-z]+\s+)?(?:a|an|per|each|every|/)\s*(day|week|month|quarter|year|hour|minute)\b|\s*(?:hours? )?(month|week|year|dai)ly\b", after, re.I):
                n.period = (m[1] or m[2]).lower()
            n.rate = n.period in ("hour", "minute", "day", "week") and n.unit != "money" and n.unit not in TIME.values()
            if m := re.match(r"[\s-]*[A-Za-z]+\.? (?:of |for |on )?(?:the |my )?([A-Za-z]{3,})", after):
                known = m[1].lower() in NOT_UNITS or any(x[0] <= n.end + m.start(1) < x[1] for x in self.items) or VERB.match(m[1])
                n.stock = "" if known or not n.unit or n.unit == "money" else _singular(m[1])
            if not n.stock and n.unit in TIME.values() and (m := re.match(r"\s*(?:and\s+)?([A-Za-z]{3,}ing)\s+(?:takes?|needs?|is)\b", text[piece[0]:n.start], re.I)):
                n.stock = m[1].lower()                             # "cutting takes 2 hours for a coat"
            same = last is not None and self._span(self.sentences, last.start) == sentence
            n.soft = None if n.unit else (last.soft if last.unit == "money" else last.unit or last.soft) if same else None
            if same and not n.stock and n.unit in (None, last.unit) and last.stock:
                n.stock = last.stock                               # "cutting takes 2 hours for a coat and 1 for a dress"
            here = self._between(*piece)
            if here:
                follows = [x for x in here if re.fullmatch(r"\s*(?:more |of |(?:for|on|per|from) )?(?:a |an |the |each |my |our )?", text[n.end:x[0]] or "") and x[0] >= n.end]
                nearest = follows[:1] or [x for x in here if x[1] <= n.start][-1:] or here[:1]
                n.owners, n.direct = [nearest[0][2]], True
                while follows and (more := re.match(r"\s*(?:,|and|&|or|plus)+\s+(?:the )?", text[follows[-1][1]:], re.I)):
                    second = [x for x in self.items if x[0] == follows[-1][1] + more.end()]
                    if not second or re.match(r"\s*(?::|at |max|min|\$|\d)", text[second[0][1]:], re.I) or VERB.match(text[second[0][1]:]):
                        break
                    follows.append(second[0])
                n.group = list(dict.fromkeys(x[2] for x in follows)) if len(follows) > 1 else []        # "25 benches and stools": all of them together
            elif not re.search(r"\b(?:i|we)(?:['\u2019]ve|\s+(?:only |just )?(?:have|got|can))\b|\bthere(?:['\u2019]s| is| are)\b", text[piece[0]:n.start], re.I):
                earlier = [x for x in self.items if sentence[0] <= x[0] < piece[0]]
                opening = text[sentence[0]:n.start].lstrip()
                if not earlier and re.match(r"(?:it|its|it['\u2019]s|that|this|which|these|those)\b|they (?:cost|take|earn|make|bring|sell|need|use|pay|return|are|go)\b", opening, re.I):
                    earlier = [x for x in self.items if x[1] <= sentence[0]]
                n.owners = [earlier[-1][2]] if earlier else []
            n.bound = self._bound(before, after)
            lead = text[piece[0]:n.start]
            if n.bound is None:
                want = WANT.search(lead)
                product = want and any(x[1] <= piece[0] + want.start() for x in here)          # "each mug needs 2 hours": what it takes, no demand
                scarce = here and HAVE.search(lead) and re.match(r"\s*(?:[\w-]+\s+){1,4}(?:left|available|in stock|on hand|to spare)\b", after, re.I)       # "only has 12 spots left"
                n.bound = "have" if HAVE.search(lead) and not here or scarce else "want" if want and not product or re.search(
                    r"\b(?:way|cost|costs|how|cheaply|order) to \w+ (?:up )?(?:the |my |our )?$", lead, re.I) or re.search(
                    r"\badds? up to\s*$", lead, re.I) or re.match(r"\s*(?:\w+\s+)?(?:in all|in total|total|altogether)\b", after, re.I) and not n.unit in TIME.values() else None
                if n.bound is None and same and last.bound in ("have", "want") and not here:
                    n.bound = last.bound
            n.each = bool(re.match(r"\s*(?:[A-Za-z]+\s+)?(?:of )?each\b", after, re.I)) and not here and n.bound is not None and n.unit != "money"
            n.money = self._money(n, piece, sentence) if n.unit in ("money", None) else None
            counted = re.match(r"\s*(?:of (?:them|these|those)|(?:\w+ )?(?:jobs?|orders?|items?|things?|parts?|pieces?|projects?|offers?|options?|products?|kinds?|types?|batches|ones|ideas?|choices|ways|gigs?|deals?|plans?))\b", after, re.I)
            n.count = n.bound in (None, "have", "want") and (bool(counted) or bool(re.search(r"\b(?:all|these|those|the)\s+$", before, re.I)) and not n.unit)
            last = n
        for m in re.finditer(r"\brespectively\b|\bin that order\b", text, re.I):          # "candles and soaps, at $8 and $5 in that order"
            a, b = self._span(self.sentences, m.start())
            mine, names = [n for n in self.numbers if a <= n.start < m.start()], list(dict.fromkeys(x[2] for x in self._between(a, m.start())))
            if not names and a:                                    # "they use 6, 12 and 20 stems in that order": the order just used
                names = list(dict.fromkeys(x[2] for x in self._between(self._span(self.sentences, a - 2)[0], a)))
            for n, name in zip(mine, names) if len(mine) == len(names) else ():
                n.owners, n.direct = [name], True

    @staticmethod
    def _bound(before: str, after: str) -> str | None:
        """le, lt, ge, gt or eq, from the words on either side; "won't take anything over" turns over into at most."""
        def close(words):
            return re.search(r"(?<![\w])" + words + LEAD, before, re.I)
        nearby = re.split(r"[.;]", after)[0]
        if close(LEAST) or re.match(r"[\s-]*(?:\w+\s+)?(?:or (?:more|over|above|longer)|minimum|at least|and up)", after, re.I) or after.startswith("+"):
            return "ge"
        if re.search(r"\b(?:the )?most (?:i|we|they|you)\b[^.;]{0,30}\b(?:is|are|was)\s*[$]?$", before, re.I):
            return "le"
        if close(MOST) or re.match(r"[\s-]*(?:\w+\s+)?(?:or (?:less|fewer|under|below|shorter|lower)|max\b|maximum|tops|at (?:the )?(?:very )?most|limit|cap\b)|"
                                         r"[\s-]*(?:\w+\s*)?,?\s*(?:(?:and )?(?:no|not) more\b|is (?:all|(?:the|my|our|their) (?:max|limit|cap|most|cut-?off|ceiling|maximum)))", after, re.I):
            return "le"
        for words, plain, turned in ((UNDER, "lt", "ge"), (OVER, "gt", "le")):
            if m := close(words):
                return turned if re.search(NEG, before[:m.start()], re.I) or re.search(BAD, nearby + " " + before[:m.start()], re.I) else plain
        return "eq" if re.search(r"\bexactly\s*\$?$", before, re.I) else None

    def _money(self, n: Number, piece: tuple, sentence: tuple) -> str | None:
        """cost or gain, from the verb of the number's own piece, or of the pieces before it when it has none."""
        spans = [p for p in self.pieces if sentence[0] <= p[0] <= piece[0]][::-1]
        holder = next((x for x in reversed(self.items) if x[1] <= n.start), None)
        if holder and re.fullmatch(r"(?:[^.;,]{0,24}(?=,))?\s*(?:\(|,|-|:)\s*(?:(?:which|that|it)(?:['\u2019]?s| is)|at|for|another|about|it)?\s*", self.text[holder[1]:n.start], re.I) or \
                holder and re.fullmatch(r"\s+at\s+", self.text[holder[1]:n.start], re.I):
            lead = self.text[sentence[0]:holder[0]]                # "needs the lift (22,000) and the training (6,000)": what is needed costs
            link = [m for m in re.finditer(r"\b(?:needs?|requires?|buy|get|hire|rent|calls for)\b", lead, re.I)][-1:]
            if link and not VERB.search(lead[link[0].end():]) and not GAIN.search(lead[link[0].end():]):
                return "cost"
        for k, (a, b) in enumerate(spans):
            words = self.text[a:b]
            if COST.search(words):
                return "cost"
            if GAIN.search(words):
                return "gain"
            if not k and re.search(r"\b(?:is|are|was)\s*(?:about |around )?\$?$|\bfor\s+(?:the|a|an)?\s*$", self.text[a:n.start], re.I) or \
                    not k and re.match(r"\s*(?:\w+\s+)?for (?:the|a|an)\b", self.text[n.end:b], re.I):
                return "cost"                                      # "the oven is 6,000": what it costs, whatever comes next
        return None

    def order(self) -> tuple[set, set, bool]:
        """Who must come before whom: (first, second) pairs the words support, those they state, and whether one is unclear."""
        text, could, stated, unclear = self.text, set(), set(), False
        links = list(LINK.finditer(text))
        previous = []
        self.denied, self.linked = set(), set()                    # pairs he said do not depend on each other; the names every pair came from

        def run(mentions, backwards=False):
            """The list of names that stand together: "posters and flyers", "the tent, the barn and the van"."""
            out, listed = [], False
            for x in (reversed(mentions) if backwards else mentions):
                if out:
                    a, b = sorted((out[-1], x))
                    gap = re.sub(r"\([^()]*\d[^()]*\)|,?\s*(?:which|that) (?:costs?|is|are|runs?|would (?:cost|be)) [$\u00a3\u20ac]?[\d,.]*\d\b", " ", text[a[1]:b[0]])
                    if not re.fullmatch(r"(?:\s|,|&|\b(?:and|or|the|a|an|both|also|done|first|my|our|then|either|plus|that|those|this|these|same|too|as well(?: as)?|some|new)\b)+(?:(?<=the )\w+\s)?", gap, re.I):
                        break
                    joint = bool(re.search(r"\b(?:and|or|plus|as well as)\b|&", gap, re.I))
                    if backwards and not listed and not joint:
                        break                                      # "needs the permit, restaurant earns": a new subject
                    if not backwards and VERB.match(text[x[1]:]) and not re.search(r"\b(?:is|are|has|have|been|both)\s+(?:all |both )?(?:done|ready|finished|up|out|there|in|paid|bought|installed|open|dry|complete\w*|over|off|sorted)\b", text[x[1]:x[1] + 24], re.I):
                        break
                    listed |= joint
                out.append(x)
            return out if listed else out[:1]
        for i, link in enumerate(links):
            sentence = self._span(self.sentences, link.start())
            stop = links[i + 1].start() if i + 1 < len(links) and links[i + 1].start() < sentence[1] else sentence[1]
            right = [x for x in self.items if link.end() <= x[0] < stop]
            left = [x for x in self.items if sentence[0] <= x[0] and x[1] <= link.start()]
            if any(link.end() <= n.start < (right[0][0] if right else stop) and not (n.word and n.value == 1) for n in self.numbers):
                continue                                           # "signs need 3 hours, brackets 1" says how long, not in what order
            lead = text[sentence[0]:link.start()]
            fronted = not re.search(r"[A-Za-z]{2}", re.sub(r"\b(?:and|but|so|also|only)\b", "", lead, flags=re.I))
            waits = bool(link["needs"] or link["for"])
            again = i and links[i - 1].end() <= link.start() and right and any(re.fullmatch(
                r"\s*(?:\([^()]*\))?\s*(?:,|and|or|&|also)+\s*(?:also\s*)?", text[x[1]:link.start()], re.I) for x in left[-1:]) and links[i - 1][0].lower() == link[0].lower()
            if fronted and right:                                  # "after the panels, do the brackets"
                first = run(right)
                rest = run(right[len(first):]) or ([right[1]] if len(right) > 1 else [])
                first = first if right[len(first):] else first[:1]
                subject, needed = (rest, first) if not link["then"] else (first, rest)
            else:
                phrase = text[max(sentence[0], text.rfind(",", 0, link.start()) + 1):link.start()]
                if link["then"] and link[0].lower() != "then":
                    waits = bool(re.search(NEG, phrase, re.I))
                goal = re.search(r"\s+(?:it |them |one )?(?:for|to do)\s", text[link.end():stop], re.I)
                if PERSON.search(lead) and "need" in link[0].lower() and goal and [x for x in right if x[0] >= link.end() + goal.end() - 1]:
                    subject = run([x for x in right if x[0] >= link.end() + goal.end() - 1])       # "I need it for deliveries"
                    needed = [x for x in right if x[1] <= link.end() + goal.start()][:1] or [x for x in self.items if x[1] <= link.start()][-1:]
                else:
                    group = re.search(rf"\b{GROUP}\s*(?:of them |jobs |projects )?(?:would |will |do |also |really |can happen |can be done |work )*$", lead, re.I)
                    before = left or ([x for x in self.items if x[1] <= sentence[0]][-1:] if re.match(
                        r"\s*(?:it|they|that|this)\b", lead, re.I) else [])
                    subject = run(before, backwards=True)
                    needed = run(right)
                    after = re.search(rf"\bfor {GROUP}\b", text[link.end():stop], re.I)
                    if group or (after and not re.search("for", link[0], re.I)):                 # "they both need the truck", "you need it for both"
                        size = next((k for w, k in (("three", 3), ("four", 4)) if w in (group or after)[0].lower()), 2)
                        named = [x for x in self.items if x[1] <= link.start() and x[2] not in {y[2] for y in needed}]
                        names = list(dict.fromkeys(x[2] for x in reversed(named)))
                        names = names if re.search(r"\ball of\b", (group or after)[0], re.I) else names[:size]
                        subject = [x for x in named if x[2] in names]
                    if not needed and re.match(r"\s*(?:it|them|that|one)\b", text[link.end():stop], re.I) and subject:
                        needed = [x for x in self.items if x[1] <= link.start() and x[2] != subject[0][2]][-1:]
                    if link["for"]:
                        subject, needed = needed, subject
            lone = re.search(r"(?:^|[,;(]|\b(?:and|but|so|because)\b)\s*(?:and |but |also |so )*(?:it|they|this|that)(?:['\u2019]s|['\u2019]ll|['\u2019]d)?(?:\s+\w+){0,3}\s*$", lead, re.I)
            if lone and left and not any(x[0] >= sentence[0] + lone.start() for x in left):           # "camp needs the room, and it only works if ..."
                subject = previous if i and links[i - 1].start() >= sentence[0] and previous else left[:1]
            if again and previous:                                 # "before the plates (6 hours) and before the mugs": one subject
                subject = previous
            previous = subject
            a, b = {x[2] for x in subject}, {x[2] for x in needed}
            if not a or not b:
                unclear |= bool(a or b) and bool(re.search("need|require|depend|without", link[0], re.I)) and not re.match(
                    r"\s*(?:anything|nothing|any\b|to\b)", text[link.end():stop], re.I) and not PERSON.search(lead)
                continue
            found = {(y, x) if waits or link["for"] or (fronted and not link["then"]) else (x, y) for x in a for y in b if x != y}
            if fronted and link["then"]:
                found = {(y, x) for x in a for y in b if x != y}
            self.linked |= {x[0] for x in [*subject, *needed]}
            phrase = text[max(sentence[0], left[-1][0] if left else 0):link.start()]
            near = re.search(NEG + r"(?:\s+(?:really|even|actually|have|has|to|happen|be|done|go|run|ahead|work|start|do|\w+ing))*\s*$", phrase, re.I) or re.search(
                r"\bneither\b", lead, re.I)
            if "without" in link[0].lower() and not re.search(NEG, phrase, re.I) and not re.search(r"\bneither\b", lead, re.I) or \
                    near and "without" not in link[0].lower() and NEEDING.search(link[0]):
                self.denied |= found                               # "doesn't need the van", "can go ahead without the booth"
                continue
            could |= found
            stated |= found if re.search(r"before|until|till|without|unless|after|used|necessary|essential", link[0], re.I) or NEEDING.search(link[0]) else set()
        return could - self.denied, stated - self.denied, unclear

    def pairs(self) -> list:
        """Places said as a link, with the way that was said: (from, to, sure of the way, start, end, sure of the start).
        "4 miles from the yard" is sure of the two places and says nothing of the way: "apart"."""
        out, head, amount = [], None, r"(?:\(?\s*(?:(?:is|in|at|up|to|about|around|only|for|takes?|does|can|carr(?:y|ies)|handles?|lets?|does|holds?|gets?|=|:)\s+){0,4}[$]?\d[\d.,]*(?:\s*[A-Za-z]{1,10}\b(?<!\bto)(?<!\bfrom)){0,3}\s*\)?)"
        for p, q in zip(self.items, self.items[1:]):
            gap, after = self.text[p[1]:q[0]], self.text[q[1]:]
            if p[2] == q[2] or re.search(r"[.;?!](?:\s|$)", gap) or len(gap) > 60:
                head = None
                continue
            opened = re.search(r"\bfrom\s+(?:the )?$", self.text[max(0, p[0] - 12):p[0]], re.I) and not re.match(r"\s*,?\s*(?:to|and|or|but|->)\b", gap, re.I)
            listed = re.fullmatch(rf"\s*{amount}?\s*(?:,|and|or|&)+\s*(?:the )?", gap, re.I) and re.match(r"\s*(?:\(|in |at |:|,)?\s*(?:up to |about |around )?[$]?\d", after)
            more = re.fullmatch(rf"\s*(?:in )?{amount}?\s*(?:,|and|or|&)*\s*(?:it['\u2019]?s )?(?:{amount}\s*)?(?:to|from)\s+(?:the )?", gap, re.I) and re.search(r"\d", gap) \
                or re.fullmatch(rf"\s*(?:is |in |:)?\s*{amount}?\s*(?:,|and|or|&)+\s*(?:to|from)\s+(?:the )?", gap, re.I)
            if head and (listed or more) and p[2] == head[1]:      # "the kitchen connects to the hall (3) and the porch (6)"
                sure = bool(head[2]) or bool(re.search(r"\bor\b", gap, re.I)) or bool(listed)
                out.append((head[0], q[2], head[2] if head[2] == "apart" else True,
                            p[1] + (m.end() if (m := re.match(rf"\s*(?:is |in |:)?\s*{amount}", gap)) else 0), q[1], sure))
                head = (head[0], q[2], head[2])
                continue
            apart = re.fullmatch(r"\s*(?:is|are|lies|sits|['\u2019]s)?\s*(?:about |around |only |just )?\d[\d.,]*\s*(?:[A-Za-z]{1,10}\s+){0,2}?(?:away )?from\s+(?:the )?", gap, re.I)
            if apart:                                              # "the depot is 4 miles from the yard and 9 from the mill"
                out.append((p[2], q[2], "apart", p[0], q[1], True))
                head = (p[2], q[2], "apart")
                continue
            if re.search(r"\bfrom\b", gap, re.I) and not re.search(r"\bfrom\b.*\bto\b", gap, re.I):
                out.append((q[2], p[2], True, p[0], q[1], True))
                head = None
            elif re.search(r"\b(?:to|into|toward|feeds?|down to|reach\w*)\b|->|\u2192|^\s*[-\u2013]\s*$", gap, re.I):
                out.append((p[2], q[2], True, p[0], q[1], True))
                head = (p[2], q[2], bool(opened) or bool(re.search(r"[a-z]{3,}", re.sub(r"\b(?:to|the|into|down|toward)\b", " ", gap), re.I)))       # "the tank feeds A at 30 and B at 20"
            else:
                out.append((p[2], q[2], False, p[0], q[1], True))
                head = (p[2], q[2], True) if opened else None
        return out

    def unsaid(self, used: set) -> list:
        """Clauses that name one of the things, hold no number and gave no link or order, and say something that could change the answer."""
        out, goal = [], re.compile("|".join(GOALS.values()), re.I)
        for a, b in self.clauses:
            here = self._between(a, b)
            if not here or any(a <= n.start < b for n in self.numbers) or any(x[0] in used for x in here):
                continue
            rest = self.text[a:b]
            for x in reversed(here):
                rest = rest[:x[0] - a] + " " + rest[x[1] - a:]
            rest = re.sub(r"\bone[- ]at a time\b|\b(?:every|each) (?:single )?(?:one )?of (?:them|these|those)\b|\b(?:only )?(?:one|two|both|either)[- ]?(?:way|direction)s?\b(?: only)?|\b(?:what|which|how)\b.*|\b(?:if|so) (?:i|we) (?:want|wanted|need|can|could)\b|\bif (?:possible|you can|that helps)\b", " ",
                          rest, flags=re.I)
            if odd := CHANGES_IT.search(goal.sub(" ", rest)):
                out.append((" ".join(self.text[a:b].split()), odd[0]))
        return out

    def ways(self, start: int, end: int) -> set:
        """What a stretch of his words says about links: {"to"} one way, {"and"} both ways."""
        out = set()
        for pattern, plain, turned in ((ONE_WAY, "to", "and"), (BOTH_WAYS, "and", "to")):
            for m in pattern.finditer(self.text, start, end):
                piece = self._span(self.clauses, m.start())
                out.add(turned if re.search(NEG, self.text[max(start, piece[0]):m.start()], re.I) and "back" not in m[0].lower() else plain)
        return out


def outside(text: str, kind: str) -> str:
    """What the request holds that the fixed sentences of this kind cannot say; empty when nothing was found. No model."""
    said = Said(text)
    bare = said.text
    if m := re.search(ACT % (CHANGES if kind == "repositories" else SENDS if kind in ("network", "plan", "portfolio", "schedule") else WRITES), re.sub(r"[\w-]+\.[A-Za-z]\w{1,4}\b", "FILE", bare), re.I):
        return f"it can check or compute this, and that is all: \"{m[0].strip(' .,;!?')}\" would be a separate job"
    files = kind in ("check_file", "word_limit", "file_search")
    if files and len(set(said.paths)) > 1:
        return "it checks one file at a time; ask about each file by itself"
    if files and (m := re.search(rf"\b{PART}\b[^.;?!,]{{0,20}}\b(?:in|of|from|on|inside)\s+(?:\w+\s+){{0,3}}PATH|\b(?:excluding|without|except|apart from|not counting|not including|"
                                 rf"(?:don['\u2019]?t|not) (?:count|include)|minus|leaving out)\s+(?:\w+\s+){{0,2}}{PART}\b|"
                                 r"\b(?:per|each|every|any|no) (?:paragraph|section|slide|page|sentence|answer)\b", said.about, re.I)):
        return f"it checks a whole file, not \"{m[0].replace(' PATH', '').strip()}\""
    if kind == "check_file" and (m := re.search(r"\b(?:work out|calculate|compute|generate|create|make)\s+(?:\w+\s+){0,3}(?:hash|checksum|digest|fingerprint|value|one)\b|\bbe (?:worked out|calculated|computed|generated)\b", bare, re.I)):
        return f"it compares a file with a SHA-256 you give; \"{m[0]}\" asks for a new one"
    if files or kind == "repositories":
        if m := re.search(r"\b(?:every|each) (?:single )?(?:morning|day|night|evening|week|month|hour|time|monday|friday)\b|\b(?:daily|nightly|weekly|hourly)\b", bare, re.I):
            return f"it would look once, not \"{m[0]}\"" + ("; for a standing brief write \"every morning give me an engineering brief on\" and the names" if kind == "repositories" else "")
        if m := re.search(r"\b(?:let me know|tell me|ping me|alert me|warn me|shout) (?:when|once|as soon as|the moment)\b|\bkeep (?:an eye|watch\w*|check\w*)\b|\bwatch\b", bare, re.I):
            return f"it would look once, now, and cannot \"{m[0]}\""
    if kind == "file_search" and (m := re.search(r"\bhow (?:many times|often|many)\b|\btwice\b|\bcount\b|\bwhere\b(?! it)|\b(?:starts?|begins?|ends?) with\b|"
                                              r"\bany of\b|\bat least one\b", said.about, re.I)):
        return f"it can say whether every phrase is there, or none is, and cannot take \"{m[0].replace('PHRASE', '...')}\" into account"
    if kind in ("portfolio", "plan") or kind == "schedule":
        if m := re.search(r"\beither\b[^.;?!]{0,40}\bor\b|\b(?:do|pick|choose|take|only) (?:either|one)(?: or the other)?\b(?! (?:thing|job|at|way)\b)|\bnot both\b|(?<!which )\b(?:only|just) one\b(?! (?:thing|job|at)\b)|(?<!which )\bone of (?:them|these|those|the two)\b|\binstead of\b|"
                          r"\bpick (?:one|two|\d)\b|\bat most (?:one|two|three|\d+) of\b|\b(?:can(?:no|['\u2019]?)t|can not|won['\u2019]?t|couldn['\u2019]?t) (?:\w+ ){0,3}(?:both|all (?:of (?:them|these)|three|four))\b(?! without)|"
                          r"\bonly (?:\w+ ){0,4}(?:one|two|three|\d+) (?:of (?:them|these|those)|(?:\w+ )?(?:jobs?|projects?|offers?|gigs?|deals?))\b|\b(?:the )?same (?:day|weekend|week|time|night|date|slot)\b",
                          bare, re.I) if kind != "schedule" else re.search(r"\b(?:until|before|after|once|needs?) (?:either|one of)\b", bare, re.I):
            return f"it cannot weigh an either-or (\"{m[0]}\"); ask about each choice by itself"
    if kind in ("network", "plan", "portfolio", "schedule"):
        if m := HOLE.search(bare):
            return f"a fact is still open (\"{m[0]}\"); say it, or leave that part out"
        if odd := next((n.odd for n in said.numbers if n.odd), ""):
            return f"it needs plain amounts, and there is {odd} here; say it as a number in the same unit as the rest"
        for i, n in enumerate(said.numbers):
            ahead = bare[n.end:said.numbers[i + 1].start if i + 1 < len(said.numbers) else len(bare)]
            if RELATIVE.match(ahead) or re.search(r"\b(?:an extra|extra)\s+[$]?$", bare[:n.start], re.I):
                return f"\"{bare[n.start:n.end].strip()}\" is said as a difference from something else; say the full amount for each thing"
        if m := re.search(r"\b(?:twice|double|triple|half) (?:as|the|that|what)\b|\b(?:two|three|four|\d+) times (?:as|the|more)\b|"
                          r"\bas (?:much|many) (?:\w+ )?as\b(?! (?:possible|(?:we|i|you|they) (?:can|could)|\d))", bare, re.I):
            return f"\"{m[0]}\" compares one thing with another; say the full amount for each"
        times = {n.unit for n in said.numbers if n.unit in TIME.values()}
        if len(times) > 1 or (kind == "schedule" and times - {"hour"}):
            return f"the times are in {' and '.join(sorted(t + 's' for t in times))}; say them all in hours"
        periods = {n.period for n in said.numbers if n.unit == "money" or kind == "portfolio" or n.period}
        if len(periods - {None}) > 1 or (kind == "portfolio" and len(periods) > 1):
            return "some amounts are for different periods; say them all for the same one"
    if kind == "network" and (m := re.search(r"\b(?:except|apart from|other than|but not|aside from|besides)\b|(?<!there )(?<!way )\band back\b(?! and)|\bround trip\b|\bvia\b|\bby way of\b|"
                                              r"\bavoid\w*|\bclosed\b|\bblocked\b|\bstop(?:ping)? (?:at|by|off)\b", bare, re.I)):
        return f"it takes every link as given and finds one trip or one flow; \"{m[0]}\" has to be said link by link"
    if kind == "plan" and any(n.rate and n.unit is None for n in Said(text, _things(bare)).numbers):
        return "it needs how long one of each takes, not how many are made in an hour"
    if kind == "schedule" and (m := _unless_denied(
            r"\bdue\b|\bdeadlines?\b|\bno later than\b|\bby (?:hour|noon|midnight|\d|(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b|lunch|then|the end)|"
            r"\bo['\u2019]?clock\b|\bnoon\b|\bpick(?:ed|s|ing)?[- ]?up\b|\blate(?:ness|r|st)?\b|\btard\w+|\bon time\b|\b(?:go|goes|be|run|in|done|come|comes|do) (?:first|last|next)\b|\bdo (?:the )?\w+ (?:first|last|next)\b|\bpriorit\w+|\burgent\w*|\brush\b|"
            r"\barriv\w+|\bchange-?overs?\b|\bset-?up\b|\bswitch\w*\b|\b\d{1,2}(?::\d\d)?\s*(?:am|pm)\b|\b(?:both|another|second|each|several|multiple|two|three|four|five|[2-9]) (?:machines?|ovens?|presses|kilns?|"
            r"printers?|people|lathes?|stations?|bays?)\b", bare, re.I)):
        return f"it orders jobs on one machine for the earliest finishes on average, and cannot take \"{m[0]}\" into account"
    return ""


def _unless_denied(pattern: str, bare: str, flags) -> re.Match | None:
    """The first match that is not itself ruled out: "no rules about what goes first", "there is no deadline"."""
    return next((m for m in re.finditer(pattern, bare, flags) if not re.search(
        r"\b(?:no|without|what|which|whatever|whichever|whenever|nothing(?:['\u2019]?s| is)?|(?:does|do|did)(?:n['\u2019]?t| not) (?:matter|care|mind)|any)\b(?:\s+\w+){0,4}\s*$", bare[:m.start()], re.I)), None)


def _circle(pairs: set) -> list:
    """Names that wait for each other in a circle; empty when there is none."""
    after = {}
    for a, b in pairs:
        after.setdefault(a, set()).add(b)

    def walk(at, path):
        if at in path:
            return path[path.index(at):]
        return next((c for b in sorted(after.get(at, ())) if (c := walk(b, [*path, at]))), [])
    return next((c for a in sorted(after) if (c := walk(a, []))), [])


def _things(bare: str) -> list:
    """Nouns that follow a number, for spotting "5 mugs an hour" before any rewriting names the mugs."""
    return list(dict.fromkeys(m[1].lower() for m in re.finditer(r"\d\s+([a-z]{3,})\s+(?:an|per|every|each|a)\s+(?:hour|minute|day)\b", bare, re.I)
                              if m[1].lower() not in TIME and _singular(m[1]) not in TIME))


def _parse(sentences: list[str], kind: str) -> tuple[list, list]:
    read, bad = [], []
    for s in sentences:
        m = next((m for form in FORMS[kind] if (m := re.fullmatch(form, s.strip(), re.I if kind == "network" else 0))), None)
        read.append(m.groupdict()) if m else bad.append(f"{s!r} is not one of the fixed sentences")
    return read, bad


def _terms(text: str) -> list | None:
    """"2 lamps + clocks" as [(2.0, "lamps", True), (1.0, "clocks", False)]: how many, of what, whether the number was written."""
    out = []
    for term in text.split(" + "):
        m = re.fullmatch(r"(?:(\d+(?:\.\d+)?) )?([A-Za-z_][\w-]*)", term.strip())
        if not m:
            return None
        out.append((float(m[1] or 1), m[2], m[1] is not None and float(m[1]) != 1))
    return out


def _match(uses: list, numbers: list) -> tuple[dict, int]:
    """Each use to a number of its own; the first use that finds none when that cannot be done. A use is (value, test)."""
    furthest, given, steps = [0], {}, [0]

    def place(i):
        steps[0] += 1
        if steps[0] > 20000:
            raise ValueError("too many numbers alike to tell apart")
        furthest[0] = max(furthest[0], i)
        if i == len(uses):
            return True
        value, test = uses[i]
        for n in numbers:
            if n.value == value and (n.each or n not in given.values()) and test(n, given):
                given[i] = n
                if place(i + 1):
                    return True
                del given[i]
        return False
    return (given, -1) if place(0) else ({}, furthest[0])


def problems(text: str, sentences: list[str], kind: str) -> list[str]:
    """Where the rewriting and his own words disagree. No model; empty when nothing was found."""
    read, bad = _parse(sentences, kind)
    if bad:
        return bad
    if kind in ("check_file", "word_limit", "file_search", "repositories"):
        return _about_files(Said(text), read, kind)
    names = []
    for r in read:
        for key in ("a", "b", "s", "t", "x", "who", "first", "second"):
            names += [r[key]] if r.get(key) else []
        names += re.split(r",? and |, ", r["what"]) if r.get("what") else []
        for side in ("goal", "left"):
            if r.get(side):
                terms = _terms(r[side])
                if terms is None:
                    return [f"{r[side]!r} is not a sum of things"]
                r[side] = terms
                names += [x for _, x, _ in terms]
    said = Said(text, dict.fromkeys(names))
    out = [f"{w!r} is not in your words" for n in dict.fromkeys(names) for w in re.split(r"[_-]", n)
           if not any(_same(w, k) for k in said.words) and not re.search(rf"\b{re.escape(w)}\b", said.text, re.I)]
    seen = {x[2] for x in said.items}
    out += [f"{n} is not in your words" for n in dict.fromkeys(names) if n not in seen and not out]
    if out:
        return out
    wish = re.sub(r"\bat (?:least|most)\b", " ", said.text, flags=re.I)                 # a limit is not a goal
    for goal, evidence in GOALS.items():
        if (goal.endswith("ize") and kind != "plan") or not re.search(rf"\b{goal}\b", " ".join(sentences), re.I) or re.search(evidence, wish, re.I):
            continue
        out.append(f"you did not say the goal is to {goal}" if goal.endswith("ize") else f"you did not ask for the {goal}")
    return out + {"network": _about_links, "plan": _about_plan, "portfolio": _about_items, "schedule": _about_items}[kind](said, read, kind)


def _left_over(said: Said, used, things: int, kind: str, also=()) -> list[str]:
    return [f"your {n.value:g}{' ' + n.unit if n.unit else ''} was left out" for n in said.numbers
            if n not in used and not (n.count and n.value in (things, *also)) and not (
                n.value == 1 and n.unit not in TIME.values() and (n.bound is None or n.bound in ("have", "want") and not n.direct))]


def _unsaid(said: Said, used: set) -> list[str]:
    return [Ask(f"these sentences cannot say \"{clause[:80]}\"") for clause, _ in said.unsaid(used)]


def _about_files(said: Said, read: list, kind: str) -> list[str]:
    if len(read) != 1:
        return ["one sentence is expected"]
    r, out = read[0], []
    if kind == "repositories":
        named = [n.rstrip("/").rpartition("/")[2].lower() for n in re.split(r",? and |, ", r["names"])]
        spoken = {w.lower().strip(".-") for w in re.findall(r"[\w.-]+", said.whole)}
        aside = {w.lower().strip(".-") for w in re.findall(r"[\w.-]+", said.text)}      # "both repos under /w, shop and billing"
        out += [f"{n} is not a repository you named" for n in named if n not in spoken]
        out += [f"your {p} was left out" for p in sorted(set(said.paths))
                if p.rpartition("/")[2].lower() not in named and not (len(set(said.paths)) == 1 and set(named) <= aside)]
        out += [f"you said to leave {n} out" for n in named if re.search(
            rf"\b(?:ignor\w+|except|skip|not|besides|other than|leave out|don['\u2019]?t (?:care|worry|bother)\s+\w+)\s+(?:for |the |with )?{re.escape(n)}\b", said.whole, re.I)]
        return out
    path, asked = r["path"], set(said.paths)
    if path not in asked:                                          # "essay.txt in /docs": the folder and the name were both said
        folder, _, name = path.rpartition("/")
        if not (folder in {a.rstrip("/") for a in asked} and re.search(rf"(?<![\w.]){re.escape(name)}(?![\w])", said.text)):
            out.append(f"{path} is not a file you named")
    if kind == "check_file":
        return out + (["the SHA-256 digest differs"] if [r["digest"].lower()] != said.digests else [])
    if kind == "file_search":
        phrases = re.findall(r"\"([^\"]+)\"", r["phrases"])
        if sorted(phrases) != sorted(set(said.phrases)):
            return out + ["the quoted phrases differ"]
        there = _wanted(said.about)
        if there and re.search(r"\bPHRASE\s*(?:,\s*)?(?:and/)?or\s+(?:even |maybe )?(?:the \w+ )?PHRASE|\beither\b", said.about, re.I):      # "not X or Y" is neither; "X or Y" is a choice
            return out + [Ask("must every phrase be there, or is one of them enough; GREG can only check for all of them")]
        if there is None:
            return out + [Ask("should " + (f"\"{phrases[0]}\"" if len(phrases) == 1 else "each phrase") + " be in the file, or not")]
        if there == bool(r["never"]):
            out.append(Ask(f"should \"{phrases[0]}\" be in the file, or not: your words read as {'yes' if there else 'no'}, the model read them as {'no' if there else 'yes'}"))
        return out
    value = float(r["n"].replace(",", ""))
    mine = [n for n in said.numbers if n.value == value]
    if other := [n for n in said.numbers if n.value != value and (n.unit in ("word", "char", "character") or n.unit is None and (n.bound in ("le", "lt", "ge", "gt") or any(
            re.fullmatch(r"\s*(?:words?)?\s*(?:to|-|\u2013|and|or)\s*", said.text[min(n.end, m.end):max(n.start, m.start)], re.I) for m in mine)))]:
        return out + [Ask(f"which number is the limit, {value:g} or {other[0].value:g}; GREG checks one limit, and only a most")]
    if not re.search(r"\bwords?\b", said.text, re.I):
        return out + ["you did not say words"]
    stated = [n for n in said.numbers if n.unit == "word"] or [n for n in said.numbers if n.unit is None]
    ours = [n for n in stated if n.value == value]
    if not ours:
        return out + [f"{value:g} is not a number of words you gave"]
    bound = next((n.bound for n in ours if n.bound), None)
    wanted = {"le": "at most", "lt": "under"}.get(bound)
    if bound in ("ge", "gt", "want"):
        out.append(Ask(f"is {value:g} the most words you want, or the fewest; this check only knows the most"))
    elif wanted is None:
        out.append(Ask(f"is {value:g} words the most you want, or the fewest"))
    elif wanted != r["bound"]:
        out.append(f"your words say {wanted} {value:g} words")
    return out


def _wanted(about: str) -> bool | None:
    """Whether the phrase should be there, from the clause that holds it and what is said next about it; None when unclear.

    A "not" somewhere else ("I'm not a lawyer", "no rush") says nothing about the phrase; two of them, or a question put in
    the negative ("isn't there a ...?"), are for him to settle."""
    text = re.sub(r"\b(?:can(?:not|['\u2019]?t)|could(?: not|n['\u2019]?t)) (?:find|remember|tell|recall|see)\b|\bnot sure\b|\bor not\b|\bif not\b", " ", about, flags=re.I)
    present = r"(?:say|says|saying|spell\w*|cover\w*|talk\w* about|refer\w* to|mention\w*|appear\w*|show\w*|contain\w*|ha(?:s|ve)|includ\w+|be|been|in|there|use[sd]?|using|stat\w+|find|see|got|allow\w*|come|comes|say anything about|read)"
    no = re.compile(rf"{NEG}\s*(?:\w+\s+){{0,2}}?{present}\b|{NEG}\s*(?:\w+\s+){{0,3}}?PHRASE|\bPHRASE\s+(?:\w+\s+){{0,2}}?{NEG}|\bnowhere\b", re.I)
    gone = re.compile(r"\b(?:remov\w+|delet\w+|missing|gone|absent|avoid\w*|omit\w*|lacks?|lacking|banned|forbidden|scrub\w*|purged?|strip\w*|without|dropp?(?:ed|s)?|"
                      r"(?:free|clean|clear|rid) of|(?:take|took|taken|leave|left|cut|cuts|pull|pulled) (?:\w+ )?(?:PHRASE )?(?:out|from|off)|(?:cut|pulled) PHRASE)\b", re.I)
    several, seen = about.count("PHRASE") > 1, set()
    clauses = re.split(r"[.;?!](?=\s|$)|,(?!\s*(?:and |or )?PHRASE)|\b(?:but|because|so)\b", text)
    for i, clause in enumerate(clauses):
        holds = "PHRASE" in clause
        about_it = i and any("PHRASE" in c for c in clauses[:i]) and re.match(
            r"\s*(?:and |i hope |hopefully |ideally |can you confirm |confirm )?(?:it|that|they|those|these|there|which|neither|none|should|shouldn['\u2019]?t|must|mustn['\u2019]?t|had better|better|hope|hopefully|not)\b", clause, re.I)
        if not (holds or about_it):
            continue
        if re.search(r"\b(?:only|unless|just)\s+(?:the\s+)?PHRASE|\bPHRASE\s+only\b|\bexcept\b" + (r"|\bunless\b" if several else ""), clause, re.I) or holds and re.match(
                r"\s*(?:is|are|does|do|did|has|have|was|should|can|could|would)n['\u2019]?t\b", clause, re.I):
            return None
        found, lost = [m.start() for m in no.finditer(clause)], [m.start() for m in gone.finditer(clause)]
        if about_it and not holds and not found and re.search(NEG, clause, re.I) and not re.search(r"\bnot? (?:rush|hurry|worries|problem)\b", clause, re.I):
            found = [0]
        if len(found) + len(lost) > 1:
            return None                                            # "hasn't been removed", "must not be missing"
        if holds or found or lost:
            seen.add(bool(found or lost))
        listed = re.search(r"PHRASE(?:\s*(?:,|and|or|&|the|words?|phrases?)*\s*PHRASE)+", clause)
        if clause.count("PHRASE") > 1 and (found or lost) and min(found + lost) > clause.index("PHRASE") and not (listed and listed[0].count("PHRASE") == clause.count("PHRASE")):
            return None
    count = True in seen
    if count and False in seen and (several or not re.search(r"\?", about)):
        return None
    said_so = rf"\b{present}\s+(?:\w+\s+){{0,5}}?PHRASE|PHRASE\W+(?:\w+\s+){{0,4}}?(?:in|on|inside|from|within)\s+(?:PATH|there|it\b|(?:the |my |our |this |that )?(?:\w+ )?(?:file|lease|policy|contract|document|doc|agreement|text|copy|letter|terms|paper\w*))|" \
              rf"PHRASE\W+(?:\w+\s+){{0,3}}?(?:appear\w*|show\w*|there|anywhere|somewhere|mentioned|included|listed|written|used|made it)\b"
    if not count and not re.search(said_so, text, re.I):
        return None                                                # "make sure the ... thing is how it should be": he did not say which
    return not count


def _about_links(said: Said, read: list, kind: str) -> list[str]:
    links, asks, out = [r for r in read if r.get("a")], [r for r in read if r.get("ask")], []
    if len(asks) != 1:
        return ["one question is expected"]
    pairs, joined, spoken = said.pairs(), {}, set()
    for n in said.numbers:                                         # the two places each number belongs to
        clause = said._span(said.clauses, n.start)
        near = [p for p in pairs if clause[0] <= p[3] and p[4] <= clause[1] and p not in spoken]
        others = [m for m in said.numbers if clause[0] <= m.start <= clause[1]]
        ahead = [p for p in near if p[4] <= n.start and not any(p[4] <= m.start < n.start for m in others)]
        behind = [p for p in near if p[3] >= n.end and not any(n.end <= m.start < p[3] for m in others)]
        around = [p for p in near if p[3] < n.start < p[4]]
        lead = near and not any(p[4] <= others[0].start for p in near)        # "5 from A to B and 8 from B to C"
        order = [*behind[:1], *around[:1], *ahead[-1:]] if lead else [*ahead[-1:], *around[:1], *behind[:1]]
        pick = [p for p in [*around, *order] if p[2]][:1] or order[:1]         # a pair whose way was said, before two names that only stand together
        if not pick:
            sentence = said._span(said.sentences, n.start)
            pick = [p for p in pairs if sentence[0] <= p[3] and p[4] <= n.start and not any(p[4] <= m.start < n.start for m in said.numbers)][-1:]
        if pick:
            joined[n] = pick[0]
            spoken.add(pick[0])
    general = set()
    for a, b in said.sentences:
        general |= said.ways(a, b) if not any(a <= n.start < b for n in joined) else set()

    def way(n):
        clause, sentence = said._span(said.clauses, n.start), said._span(said.sentences, n.start)
        until = min([p[3] for p in joined.values() if p[3] >= n.end], default=sentence[1])       # what is said before the next link starts
        for a, b in (clause, (joined[n][3], min(until, sentence[1])), sentence):
            if len(found := said.ways(a, b)) == 1:
                return found
        return general
    uses = [(float(r["n"]), lambda n, _, r=r: n in joined and {joined[n][0], joined[n][1]} == {r["a"], r["b"]}) for r in links]
    given, missing = _match(uses, said.numbers)
    for n, p in joined.items():                                    # "six minutes but its one way, toward Pine Court"
        a, b = said._span(said.sentences, n.start)
        stop = min([m.start for m in said.numbers if n.end <= m.start < b], default=b)
        for m in re.finditer(r"\b(?:(toward|towards|heading to|heading for|into)|(out of|away from))\s+(?:the )?", said.text[n.end:stop], re.I):
            here = [x[2] for x in said.items if x[0] == n.end + m.end()]
            if here and here[0] in p[:2] and here[0] != (p[1] if m[1] else p[0]):
                return [Ask(f"which way does the link between {p[0]} and {p[1]} go")]
    if doubt := next((p for p in pairs if not p[5]), None):
        return [Ask(f"where the link to {doubt[1]} starts, from {doubt[0]} or from the place before it")]
    if missing >= 0:
        r = links[missing]
        return [f"you did not give {float(r['n']):g} for {r['a']} and {r['b']}"]
    seen, turned = {}, {"to": [], "and": []}
    for i, r in enumerate(links):
        n, stated = given[i], way(given[i])
        if len(stated) != 1:
            out.append(f"whether the link between {r['a']} and {r['b']} goes one way or both ways is not clear")
        elif stated != {r["how"].lower()}:
            turned[min(stated)].append(f"'{r['a']} {min(stated)} {r['b']}: {n.value:g}.'")
        elif stated == {"to"} and (joined[n][:2] != (r["a"], r["b"]) or joined[n][2] is not True):
            out.append(f"your words say {joined[n][0]} to {joined[n][1]}" if joined[n][2] is True else f"which way {r['a']} and {r['b']} go is not clear")
        for link in ((r["a"], r["b"]), (r["b"], r["a"])) if r["how"].lower() == "and" else ((r["a"], r["b"]),):
            if link in seen:
                out.append(f"{link[0]} to {link[1]} is given twice")
            seen[link] = 1
    out += [f"your words say {'every link goes' if len(turned[w]) == len(links) else 'these go'} {how}, so write {', '.join(turned[w])}"
            for w, how in (("to", "one way"), ("and", "both ways")) if turned[w]]
    s, t = asks[0]["s"], asks[0]["t"]
    trips = [p for p in pairs if p not in spoken and p[2] is True]
    asking = re.compile("|".join(GOALS[k] for k in ("shortest route", "maximum flow")), re.I)
    wish = next((w for spans in (said.pieces, said.clauses) if (w := [p for p in trips if asking.search(said.text[slice(*said._span(spans, p[3]))])])), [])
    if not trips:                                                  # "he is at the yard, there's a leak at the court: fastest way there?"
        spare = [p for p in pairs if p not in spoken and p[2] is False]
        trips = [p for p in spare if asking.search(said.text[slice(*said._span(said.sentences, p[3]))])]
    trips = {(p[0], p[1]) for p in (wish if len({p[:2] for p in trips}) > 1 and wish else trips)}
    if (s, t) not in trips:
        out.append(f"you did not ask from {s} to {t}")
    elif len(trips) > 1:
        out.append(Ask("which trip is the question about: " + ", or ".join(f"{a} to {b}" for a, b in sorted(trips))))
    if len(measures := {MEASURES[n.unit] for n in given.values() if n.unit in MEASURES}) > 1:
        out.append(Ask(f"the amounts are in {' and '.join(sorted(measures))}; say them all in one"))
    used = {i[0] for p in pairs if p in spoken or (p[0], p[1]) == (s, t) for i in said.items if p[3] <= i[0] and i[1] <= p[4]}
    return out + _unsaid(said, used) + _left_over(said, given.values(), len(links), kind)


def _about_plan(said: Said, read: list, kind: str) -> list[str]:
    goals, limits, out = [r for r in read if r.get("goal")], [r for r in read if r.get("left")], []
    if len(goals) != 1 or not limits:
        return ["one goal and at least one limit are expected"]
    goal, most = goals[0]["goal"], goals[0]["sense"] == "Maximize"
    things = [x for _, x, _ in goal]
    if stray := {x for r in limits for _, x, _ in r["left"]} ^ set(things):
        return [f"{x} is in the goal or in a limit, not in both" for x in sorted(stray)]
    uses, labels = [], []
    wrong = "cost" if most else "gain"

    def add(value, test, label):
        uses.append((value, test))
        labels.append(label)
    for value, x, _ in goal:
        add(value, lambda n, g, x=x: n.owners == [x] and n.unit not in TIME.values() and n.money != wrong and not n.bound and not (
            n.unit is None and re.match(r"\s", said.text[n.end:]) and any(x0 == n.end + 1 for x0, _, _ in said.items)), f"{value:g} for one of {x} in the goal")
    for r in limits:
        plain = not any(written for _, _, written in r["left"])
        single, at = (r["left"][0][1] if plain and len(r["left"]) == 1 else None), len(uses)
        allowed = {"<=": ("le", "have"), ">=": ("ge", "want"), "=": ("eq", "want")}[r["op"]]

        def right(n, g, single=single, plain=plain, allowed=allowed, left=r["left"]):
            if n.bound in ("lt", "gt") or (n.bound is None and (plain or allowed[0] != "le")) or (n.bound and n.bound not in allowed):
                return False
            covered = {x for _, x, _ in left}
            if single:
                return n.each or n.owners == [single] and not n.group
            return not n.each and (not (plain and n.direct) or set(n.group) == covered)
        add(float(r["n"]), right, f"{r['op']} {float(r['n']):g} as a limit on {' and '.join(x for _, x, _ in r['left'])}")
        for value, x, written in r["left"]:
            if written:
                def coefficient(n, g, x=x, at=at):
                    unit, limit = n.unit or n.soft, g[at].unit or g[at].soft
                    rival = [m for m in said.numbers if m is not g[at] and m.bound in ("have", "le") and not m.direct and (m.unit or m.soft) == limit]
                    return n.owners == [x] and not n.bound and not (unit and limit and unit != limit) and not (
                        rival and not (n.stock and g[at].stock and _same(n.stock, g[at].stock)))
                add(value, coefficient, f"{value:g} for one of {x} in the limit of {float(r['n']):g}")
    given, missing = _match(uses, said.numbers)
    if missing >= 0:
        return [f"your words do not say {labels[missing]}"]
    if most and any(n.money == "cost" and n.owners and n.unit in ("money", None) and n.soft in ("money", None) for n in said.numbers) and SELL.search(said.text):
        out.append("there is a price and a cost: say the profit on one of each")
    used, at = list(given.values()), len(goal)
    for r in limits:
        rhs = given[at]
        at += 1 + sum(written for _, _, written in r["left"])
        for _, x, written in r["left"]:
            unit = rhs.unit or (rhs.soft if any(w for _, _, w in r["left"]) else None)
            if not written and unit and unit in {*TIME.values(), "money"} | {n.unit for n in said.numbers if n.owners and not n.bound and n.unit != "money"}:
                one = [n for n in said.numbers if n.value == 1 and n.owners in ([x], []) and (n.unit or n.soft) == unit]
                used += one
                if not one and not re.search(rf"\b(?:an?|one|per|each) {re.escape(unit)}\b", said.text, re.I):
                    out.append(f"you did not say how many {unit}s one of {x} takes")
    for n in (n for n in used if n.each):
        op = {"le": "<=", "have": "<=", "ge": ">=", "want": ">="}.get(n.bound)
        out += [f"{n.value:g} of each is a limit on {x} too" for x in things if not any(
            r["op"] == op and float(r["n"]) == n.value and [y for _, y, _ in r["left"]] == [x] for r in limits)]
    return out + _unsaid(said, set()) + _left_over(said, used, len(things), kind)


def _about_items(said: Said, read: list, kind: str) -> list[str]:
    items, out = [r for r in read if r.get("x")], []
    uses, labels = [], []
    for r in items:
        def fits(n, g, r=r):
            if n.owners != [r["x"]]:
                return False
            return n.money == {"costs": "cost", "earns": "gain"}[r["verb"]] if kind == "portfolio" else (n.unit or n.soft) in ("hour", None)
        uses.append((float(r["n"]), fits))
        labels.append(f"{r['x']} {r.get('verb') or 'takes'} {float(r['n']):g}")
    for r in read:
        if r.get("limit"):
            uses.append((float(r["limit"]), lambda n, g: not n.direct and n.bound in ("le", "have", "lt") and n.money != "gain"))
            labels.append(f"spend at most {float(r['limit']):g}")
        if r.get("shift"):
            uses.append((float(r["shift"]), lambda n, g: not n.direct and n.unit == "hour"))
            labels.append(f"a shift of {float(r['shift']):g} hours")
    given, missing = _match(uses, said.numbers)
    if missing >= 0:
        return [f"your words do not say {labels[missing]}"]
    names = [r["x"] for r in items]
    twice = {n for n in names if names.count(n) > 1 and (kind != "portfolio" or {r["verb"] for r in items if r["x"] == n} != {"earns", "costs"} or names.count(n) > 2)}
    out += [f"{n} is given twice" for n in sorted(twice)]
    said_so = {(r["first"], r["second"]) for r in read if r.get("first")}
    said_so |= {(need, r["who"]) for r in read if r.get("who") for need in re.split(r",? and |, ", r["what"])}
    could, stated, unclear = said.order()
    if circle := _circle(said_so | stated):
        return [Ask(f"which of {', '.join(circle)} comes first, since each waits for another in a circle")]
    out += [Ask(f"does {b} need {a} or not") for a, b in sorted(said_so & said.denied)]
    out += [f"you did not say {b} needs {a} first" for a, b in sorted(said_so - could - said.denied)]
    out += [f"your words say {b} needs {a} first" for a, b in sorted(stated - said_so)]
    out += [Ask(f"does {b} have to wait for {a}") for a, b in sorted(could - stated - said_so)]
    out += _unsaid(said, said.linked)
    if unclear and kind == "portfolio":
        out.append("something is needed that is not on the list, or it is not clear what needs what")
    if re.search(r"\b(?:%s)\s+or\s+(?:the |a |an )?(?:%s)\b" % ((r"|".join(re.escape(t) for t in {said.text[a:b].lower() for a, b, _ in said.items}),) * 2), said.text, re.I):
        out.append("one or the other is an either-or, which GREG cannot weigh")
    kinds = [sum(r.get("verb") == v for r in items) for v in ("earns", "costs")] if kind == "portfolio" else ()
    return out + _left_over(said, given.values(), len(items), kind, kinds)


def _names_in(sentence: str, kind: str, change) -> str:
    """The sentence with ``change`` applied to every name in it, and to nothing else: "one job at a time" stays as it is."""
    m = next((m for form in FORMS[kind] if (m := re.fullmatch(form, sentence, re.I if kind == "network" else 0))), None)
    slots = [m.span(k) for k in ("a", "b", "s", "t", "x", "who", "what", "first", "second", "goal", "left") if m and m.groupdict().get(k)]
    for a, b in sorted(slots, reverse=True):
        sentence = sentence[:a] + re.sub(r"[A-Za-z_][\w-]*", lambda w: w[0] if w[0] == "and" else change(w[0]), sentence[a:b]) + sentence[b:]
    return sentence


def _one_word_names(sentence: str, kind: str) -> str:
    """"designer hire costs 9." as "designer_hire costs 9.": a name of two words written with a space."""
    def joined(names):
        return re.sub(r"(?<=[A-Za-z]) (?!and\b)(?=[A-Za-z])", lambda m: " " if re.search(r"\band$", names[:m.start()]) else "_", names)
    if kind == "network":
        if m := re.fullmatch(r"(.+?) (to|and) (.+?): ([\d.]+)\.", sentence, re.I):
            return f"{joined(m[1])} {m[2]} {joined(m[3])}: {m[4]}."
        if m := re.fullmatch(r"(Shortest route|Maximum flow) from (.+?) to (.+?)([.?])", sentence, re.I):
            return f"{m[1]} from {joined(m[2])} to {joined(m[3])}{m[4]}"
    if kind in ("portfolio", "schedule"):
        if m := re.fullmatch(r"([A-Za-z][\w -]*?) (needs|before) (.+?)(?: first)?\.", sentence):
            return f"{joined(m[1])} {m[2]} {joined(m[3])}."
        if m := re.fullmatch(r"([A-Za-z][\w -]*?) (earns|costs|takes) (.+)", sentence):
            return f"{joined(m[1])} {m[2]} {m[3]}"
    return sentence


def _his_names(text: str, sentences: list[str], kind: str) -> list[str]:
    """Names in his own words: "designer_hires" is "designer" when he never said hires, unless that would name two things."""
    if kind not in ("network", "plan", "portfolio", "schedule"):
        return sentences
    words, names = Said(text).words, []
    for s in sentences:
        _names_in(s, kind, lambda n: names.append(n) or n)

    def his(name):
        kept = [w for w in re.split(r"[_-]", name) if any(_same(w, k) for k in words)]
        near = [] if kept or len(name) < 4 else difflib.get_close_matches(name.lower(), [w for w in words if len(w) > 3], n=2, cutoff=.85)
        return "_".join(kept) or (near[0] if len(near) == 1 else name)              # "tula" for his one "Tulsa"
    short = {n: his(n) for n in dict.fromkeys(names)}
    if len({v.lower() for v in short.values()}) < len(short):
        return sentences
    return [_names_in(s, kind, lambda n: short.get(n, n)) for s in sentences]


def tidy(sentences: list[str], kind: str) -> list[str]:
    """Slips of form a small model makes, put right before anything is checked: the same thing spelled two ways
    (``1 muffin``, ``2 muffins``), a unit between a number and its thing, a verb without its s."""
    spelled: list = []

    def one(name):
        first = next((w for w in spelled if _same(w, name)), None)
        if first is None:
            spelled.append(name)
        return first or name
    out = []
    for sentence in (s.strip() for s in sentences):
        for fixed in ("Spend at most ", "Which should I do?", "One machine; one job at a time.", "Minimize total completion time.", "Shortest route from ", "Maximum flow from "):
            sentence = fixed + sentence[len(fixed):] if sentence.lower().startswith(fixed.lower()) else sentence
        if kind == "check_file":
            sentence = re.sub(r"\bagainst (?:(?:the )?sha-?256 )?(?:digest )?(?=[0-9a-f]{64})", "against SHA-256 ", sentence, flags=re.I)
        if kind == "word_limit":
            sentence = re.sub(r"\b(?:fewer|less|shorter) than (?=\d)", "under ", sentence)
        if kind == "file_search":
            sentence = re.sub(r"(?<=\")\s*(?:,\s*)?(?:and|or)\s+(?=\")", ", ", sentence)
        if kind in ("portfolio", "schedule"):
            sentence = re.sub(r"^(\w+?)_(earns?|costs?|needs?|takes?|before) ", r"\1 \2 ", sentence)
        if kind == "portfolio" and re.match(r"spend\b", sentence, re.I) and not re.search(r"\d", sentence):
            continue                                    # "no spending limit was stated" written as a limit without a number
        if kind == "plan":
            if sentence.endswith("?"):
                continue
            sentence = re.sub(r"(\d) [A-Za-z ]+? per ([A-Za-z_]\w*)", r"\1 \2", sentence)
            sentence = re.sub(r"((?:<=|>=|=) [$]?[\d.,]*\d)(?: [A-Za-z]+){1,3}\.$", r"\1.", sentence)         # "<= 80 hours."
        if kind != "file_search":
            sentence = re.sub(r"(?<=\d),(?=\d{3}\b)", "", sentence)
        sentence = re.sub(r"\b(earn|cost|need|take)(?= )", r"\1s", sentence) if kind in ("portfolio", "schedule") else sentence
        if kind in ("plan", "network", "portfolio", "schedule"):
            sentence = _names_in(_one_word_names(sentence, kind), kind, one)
        out.append(sentence)
    if kind == "file_search" and len(out) > 1:          # one sentence per phrase says the same as one sentence with all of them
        same = [re.fullmatch(FORMS[kind][0], s) for s in out]
        if all(same) and len({(m["path"], m["never"]) for m in same}) == 1:
            out = [out[0][:same[0].start("phrases")] + ", ".join(m["phrases"] for m in same) + "."]
    return out


def _brief_names(sentence: str) -> list[str]:
    names = re.fullmatch(FORMS["repositories"][0], sentence)["names"]
    return [n.rstrip("/").rpartition("/")[2] for n in re.split(r",? and |, ", names)]


def _also_named(text: str, sentence: str, visible) -> str:
    """A doubt about which repositories he means: one GREG can see that he named and the rewriting left out, or more than were named."""
    said, named = Said(text), {n.rpartition("/")[2].lower() for n in _brief_names(sentence)}
    if missed := [n for n in visible if n.lower() not in named and re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", said.whole, re.I)]:
        return f"do you also want {' and '.join(sorted(missed))} in the brief"
    if re.search(r"\b(?:the )?other (?:one|repo\w*|codebase)\b", said.text, re.I) and len(named) < 2 or any(
            n.value > len(named) and re.match(r"\s*(?:\w+\s+)?(?:repo\w*|codebases?)\b", said.text[n.end:], re.I) for n in said.numbers):
        return "which other repository do you mean"
    folders = {}
    for p in set(said.paths):
        folders.setdefault(p.rpartition("/")[2].lower(), set()).add(p)
    return next((f"which {n} do you mean, {' or '.join(sorted(v))}" for n, v in folders.items() if len(v) > 1), "")


def _all_his(text: str, sentences: list[str], kind: str) -> bool:
    """Whether every number, name, path, phrase and digest in the reading comes from his own words."""
    said = Said(text)
    read, bad = _parse(sentences, kind)
    words = {f for w in re.findall(r"[a-z]+|\d+", said.text.lower()) for f in _forms(w)}
    values, whole = {n.value for n in said.numbers}, said.whole.lower()
    for r in read:
        for key, value in r.items():
            if value is None or key in ("how", "op", "ask", "sense", "verb", "bound", "never", "end"):
                continue
            if key in ("n", "limit", "shift"):
                bad += [value] * (float(value.replace(",", "")) not in values)
            elif key in ("path", "digest"):
                bad += [value] * (value.lower() not in whole)
            elif key == "phrases":
                bad += [q for q in re.findall(r"\"([^\"]+)\"", value) if q not in said.phrases]
            elif key in ("goal", "left"):
                terms = _terms(value) or [(None, "", False)]
                bad += [str(n) for n, _, written in terms if n is None or written and n not in values]
                bad += [x for _, x, _ in terms if not all(_forms(w) & words for w in re.findall(r"[a-z]+|\d+", x.lower()))]
            else:                                                  # the name of a thing or a place
                bad += [w for w in re.findall(r"[a-z]+|\d+", value.lower()) if w != "and" and not _forms(w) & words and w not in whole]
    return not bad


def _his_path(text: str, sentence: str) -> str:
    """The one path he wrote, where the model wrote the same file with a slip in front of it (``~/home/me/a.txt``)."""
    paths = set(Said(text).paths)
    if len(paths) != 1:
        return sentence
    his = paths.pop()
    return PATH.sub(lambda m: his if m[0] != his and m[0].lstrip("~/") == his.lstrip("~/") else m[0], sentence)


def _message(said: str, wrong: str = "") -> str:
    shown = "\n\n".join(f"REQUEST: {q}\nREPLY: {a}" for q, a in EXAMPLES)
    return f"{shown}\n\nREQUEST: {said}\nREPLY:" + (f"\n\nYour last reply could not be used: {wrong}\nReply again with the JSON object only."
                                                    if wrong else "")


def _both_ways(sentences: list[str], kind: str) -> list[str]:
    """An offer with a price and a return, as the solver takes it: the return, a cost item of its own, and that the first needs the second."""
    if kind != "portfolio":
        return sentences
    named = {v: {m[1] for s in sentences if (m := re.fullmatch(rf"(\S+) {v} \d+(?:\.\d+)?\.", s))} for v in ("earns", "costs")}
    out = []
    for s in sentences:
        m = re.fullmatch(r"(\S+) costs (\d+(?:\.\d+)?)\.", s)
        out += [f"{m[1]}_price costs {m[2]}.", f"{m[1]} needs {m[1]}_price."] if m and m[1] in named["earns"] & named["costs"] else [s]
    return out


def _hint(text: str, kind: str, question: str = "", repositories=()) -> str:
    """Why "none of these" or "unclear" deserves one second look, from the words alone; empty when it does not."""
    said = Said(text)
    limits = [n for n in said.numbers if n.unit == "word"]
    if len(set(said.paths)) == 1 and (len(limits) == 1 and limits[0].bound in ("le", "lt") or kind == "none" and re.search(r"\bwords\b", said.text, re.I)
                                      and said.numbers):
        return "look again: it names one file and a number of words, so it may be word_limit"
    if len(set(said.paths)) == 1 and said.phrases:
        return "look again: it names one file and a quoted phrase, so it may be file_search"
    if kind == "unclear" and len(said.numbers) > 3 and re.search(r"\b(?:goal|objective|shortest|maximum|maximi[sz]e|minimi[sz]e|best)\b", question, re.I):
        return "look again: the request itself says what is wanted, such as the most, the cheapest or the quickest"
    if (any(p.rstrip("/").rpartition("/")[2].lower() in repositories for p in said.paths) or kind == "unclear" and re.search(
            r"\brepo(?:s|sitory|sitories)?\b|\bcodebases?\b", said.text, re.I)) and not outside(text, "repositories"):
        return "look again: it asks about code repositories, so it may be repositories"
    if kind == "none" and len([n for n in said.numbers if not n.word]) > 2:                 # several amounts are rarely small talk
        return "look again: it has several numbers, so it may be a network, plan, portfolio or schedule question"
    return ""


def _reply(raw: str) -> tuple:
    """(kind, sentences, question) from a model's reply, or ValueError: everything in it is untrusted, its shape first."""
    from greg.planner import _first_json_object
    answer = _first_json_object(raw)
    kind, sentences, question = answer.get("kind"), answer.get("sentences"), answer.get("question")
    if kind in ("unclear", "none") and isinstance(kind, str):
        return kind, [], question.strip()[:300] if isinstance(question, str) else ""
    if not isinstance(kind, str) or kind not in KINDS or not isinstance(sentences, list) or not 0 < len(sentences) <= 80 \
            or not all(isinstance(s, str) and len(s) <= 400 for s in sentences):
        raise ValueError("the reply is not a rewriting")
    return kind, tidy(sentences, kind), ""


def may_help(text: str, proposal: dict | None) -> bool:
    """Whether to try a rewriting after GREG's own routes: nothing matched, or a question that comes from not understanding."""
    if proposal is None:
        return True
    question = " ".join(proposal.get("questions", []))
    folder = question.endswith(" does not exist on this body.") and Path(question.removesuffix(" does not exist on this body.")).is_dir()
    return proposal["status"] == "NEEDS_INPUT" and proposal["origin"] in RETRY and (      # "essay.txt in ~/docs": it took the folder for the file
        folder or bool(URL.search(text)) or not HERE.search(question))


def route(text: str, ctx, complete, read) -> dict | None:
    """A proposal read from the rewritten request, a question for the founder, or None to try the next route.

    ``complete(system, user)`` is one model call returning (text, author, tried, identity); ``read(text, ctx)`` is the
    planner's own route from controlled words to a proposal."""
    from greg import models
    from greg.planner import MissionError
    names = {n.lower(): n for n in ctx.repos()}
    if len(text) > MAX_REQUEST or not LIKELY.search(text) and not any(re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", text, re.I) for n in names):     # nothing to verify, route, plan or read: no call spent
        return None
    wrong, tried_as, first, other, origin = "", None, None, False, ""

    def ask(question, sentences, kind):
        """The question, and the reading beside it when it is made of his own words and GREG can take it as it stands."""
        asked = {"status": "NEEDS_INPUT", "origin": origin, "questions": [question], "restated": sentences}
        try:
            plain = " ".join(_both_ways(sentences, kind))
            whole = _all_his(text, sentences, kind) and read(plain, ctx)
        except (MissionError, ValueError, TypeError, KeyError, IndexError, RecursionError):
            whole = None
        if whole and whole["status"] == "PROPOSED" and whole["origin"] == KINDS[kind]:
            asked["reading"] = plain
            asked["questions"] = [f"{question} GREG's reading: {plain} If that is what you mean, send it as it stands; if not, correct it and send that."]
        return asked
    for turn in range(2):                               # one chance to correct what GREG names
        try:
            raw, author, tried, identity = complete(SYSTEM, _message(text, wrong))
        except models.Refusal:
            raise
        except (MissionError, models.RouteError, subprocess.TimeoutExpired, OSError, ValueError):
            if tried_as is None:
                return None                             # no usable rewriting: the routes after this one still get their turn
            break
        origin = f"restated:{author}"
        try:
            kind, sentences, question = _reply(raw)
            if kind in ("none", "unclear") and turn == 0 and (hint := _hint(text, kind, question, names)):
                wrong, other = hint, kind == "none"
                continue
            if kind == "unclear" and question and tried_as is None and not other:     # after a failed try, what GREG found is the better question
                return {"status": "NEEDS_INPUT", "origin": origin, "questions": [question]}
            if kind not in KINDS:
                break
            sentences = _his_names(text, [_his_path(text, x) for x in sentences], kind)
            if cannot := outside(text, kind):           # no rewording can fix it: ask now, spend no second call
                return ask(f"GREG cannot take this as one job: {cannot}.", sentences, kind)
            found = problems(text, sentences, kind)
            if doubts := [f for f in found if isinstance(f, Ask)]:
                return ask(f"GREG is not sure it understood: {'; '.join(doubts)[:600]}?", sentences, kind)
            if kind == "repositories" and not found:
                if more := _also_named(text, sentences[0], names):
                    return ask(f"GREG is not sure it understood: {more}?", sentences, kind)
                if unseen := [n for n in _brief_names(sentences[0]) if n.lower() not in names]:
                    return {"status": "NEEDS_INPUT", "origin": origin, "restated": sentences, "questions": [
                        f"GREG cannot see a repository called {' or '.join(unseen)}. It can see: {', '.join(names.values()) or 'none'}. Which one?"]}
            proposal = None if found else read(" ".join(_both_ways(sentences, kind)), ctx)
        except (MissionError, ValueError, TypeError, KeyError, IndexError, RecursionError):
            break
        if proposal is not None and proposal["status"] == "PROPOSED" and proposal["origin"] == KINDS[kind]:
            spec = proposal["spec"]
            spec["founder_expression"] = " ".join(text.split())
            spec["provenance"].update({"model": author, "rounds": turn + 1, **({"routes_tried": tried} if tried else {}), **identity})
            return {**proposal, "origin": f"{proposal['origin']} {origin}", "restated": sentences, "notes": [
                f"GREG read your words as: {' '.join(sentences)}",
                "check that reading before you sign: a model rewrote your words into it, and GREG checked that every number in it is "
                "yours, for the same thing and in the same sense, and that none was left out", *proposal["notes"]]}
        if proposal is not None and proposal["status"] == "NEEDS_INPUT" and proposal["origin"] == KINDS[kind] and kind in (
                "check_file", "word_limit", "file_search", "repositories"):
            return proposal                             # the sentence was read; what is missing is on this computer
        wrong = "; ".join(found or (proposal or {}).get("questions", []) or ["GREG could not read those sentences"])[:600]
        tried_as = sentences
        if first is None and _all_his(text, sentences, kind):
            first = (sentences, kind, wrong)            # the reading given before GREG said a word about it
    if tried_as is None:
        return None                                     # another kind of request, or no rewriting at all
    if first:
        return ask(f"GREG could not confirm its reading of your words: {first[2]}.", *first[:2])
    return {"status": "NEEDS_INPUT", "origin": origin, "questions": [
        f"GREG is not sure it understood: {wrong}. Say it again with that made clear."], "restated": tried_as}
