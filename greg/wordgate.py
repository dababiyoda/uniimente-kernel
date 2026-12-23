"""What GREG's keyword routes did not use.

Some of GREG's routes start from a word or two of a request: "brief", "check", "under 500 words", a SHA-256 value, a quoted
phrase, "make a note". The rest of the request used to be passed over in silence: "a brief on everything except billing" covered
billing, "stop the daily brief" started one, and "if it matches, install it" lost the installing.

Lists of dangerous words cannot be completed ("avoid", "unpack", "scrap that", "not daily"), so this module works the other way
round. A mission starts by itself only when every word of the request is accounted for:

* it is what the route used: the file, the number, the value, the phrases, the repositories, "every morning";
* or it is one of the few words requests of that kind are made of (``FRAME``);
* or it stands in a sentence of its own that tells what already happened (``STORY``), which the mission then names as not part of it.

Anything else is read back to him: what GREG would leave out, and the plain sentence to send back. That costs him one tap when the
extra words did not matter, and it is the cheaper mistake. No model is used, and nothing here can start a mission: it can only let one
through or turn it into a question.
"""

from __future__ import annotations

import re
from pathlib import Path

# What a route used, marked in place, letter for letter; STRAY marks what looks used and is not (a second "every night", "my 3 repos" of two).
FILE, DIGEST, LIMIT, PHRASE, REPO, ALL, DAY, NEVER, SUMS, STRAY = MARKS = "\ue001\ue002\ue003\ue004\ue005\ue006\ue007\ue008\ue009\ue00a"
KINDS = {"template:verify-download": "check_file", "template:word-limit": "word_limit", "template:file-search": "file_search", "template:document-phrase": "file_search",
         "template:engineering-brief": "brief", "template:workspace-note": "note"}
A_LINK = re.compile(r"\b[a-z][a-z+.-]*://\S+|\bwww\.\S+", re.I)
A_PATH = re.compile(r"(?<![\w:/.~<])~?/[^\s'\"`\u201c\u201d\u2018\u2019\u2014,;?!()]+")                    # a path as a second file might be named
A_FILE = re.compile(r"(?<![:/\w])~?/[^\s'\"\u201c\u201d`]+")
SUM_FILE = re.compile(r"(?:sums?(?:\.txt)?|\.sha\d*(?:sum)?|\.asc|\.sig|\.md5)$", re.I)          # a file of checksums, not a file to check
QUOTED = re.compile(r"[\"\u201c]([^\"\u201c\u201d]{1,400})[\"\u201d]|\u2018((?:[^\u2018\u2019\n]|(?<=\w)\u2019(?=\w)){1,400})\u2019|(?<!\w)'((?:[^'\n]|(?<=\w)'(?=\w)){1,400})'(?!\w)")
A_LIMIT = re.compile(r"\b(under|at most|no more than|fewer than|below)\s+(\d{1,7})\s+words?\b", re.I)
WORD = re.compile(STRAY + r"+|[^\W_]+(?:[_'-][^\W_]+)*|!=|[<>=\u2260\u2264\u2265@#%$\u20ac\u00a3*^\\|]")
PIECES = re.compile(r"[.;?!:]+(?=\s|$|[)\"'])|,(?!\d{3}\b)|[()\n]|\s[-\u2013\u2014]+\s|\u2014")

POLITE = (r"thank you(?: (?:so|very) much)?|thanks(?: a lot)?|(?:can|could|would|will) you(?: (?:please|just|quickly))?|(?:for|to) (?:me|us)|when(?:ever)? you (?:can|get a (?:chance|minute|moment)|have (?:a )?(?:time|chance|minute|moment))|"
          r"if you (?:can|could|would|have time|don't mind)|no (?:rush|hurry)|right (?:now|away)|good (?:morning|afternoon|evening)|as soon as (?:possible|you can)")
ASKING = r"(?:let me know|tell me|tell us|show me|check|double-check|confirm|verify|see|find out|know|look)(?: for me)? (?:if|whether|that)|(?:i|we)(?: just)? (?:want|need)(?: you)? to (?:know|see|check|verify|confirm|be sure)(?: (?:if|whether|that))?|make sure(?: that)?|be sure|whether or not|or not"
COMMON = "a an the this that these it it's its my our is are be been please pls plz kindly thanks hi hey hello greg ok okay and just now currently asap so also yet".split()
OUGHT = r"(?:must|should|ought to|has to|have to|needs? to|is supposed to|supposed to) (?:be|have|match|equal|stay|say)"
OWNER = r"(?:the|their|his|her|its|our|my) (?:[\w-]+ )?(?:site|website|page|vendor|publisher|author|developer|maker|project)'s"
SAYS = r"(?:they|it|he|she|(?:the|their|his|her|its) (?:[\w-]+ )?(?:site|website|page|vendor|publisher|author|release notes|readme|email)) (?:say|says|said|list|lists|listed|gives?|gave|publish|publishes|published|post|posts|posted|shows?)(?: (?:it's|it is|it should be|that it's|that))?"
WHERE = r"(?:from|on|in) (?:the|their|his|her|its) (?:[\w-]+ )?(?:site|website|page|vendor|publisher|release notes|readme|email)"
RECORD = (r"(?:file|keep|save|leave|write|make) (?:a |the )?(?:verification )?record(?: of (?:it|that))?(?: in (?:the|my) workspace)?(?: if (?:so|it (?:does|is|matches)))?|"
          r"record (?:it|that|the result)(?: if (?:so|it (?:does|is|matches)))?")
BRIEFS = r"(?:brief(?:ing)?|report|update|summary|overview|rundown|status)"
BROKEN = r"(?:checks?|builds?|tests?|ci|prs?|pull requests?|workflows?|pipelines?|jobs?|runs?)"
UNITS = {k: re.compile(rf"(?<![\w'])(?:{v}|{ASKING}|{POLITE})(?![\w'])", re.I) for k, v in {
    "check_file": rf"{OUGHT}|{SAYS}|{WHERE}|{OWNER}|which says|sha[- ]?(?:256|2)(?:sum)?|same as|{RECORD}",
    "word_limit": rf"{OUGHT}|(?:the )?(?:word count|number of words|length) (?:of|in|for)|in (?:total|all)|(?:short|long) enough|{RECORD}",
    "file_search": rf"at all|(?:the|any) (?:words?|phrases?|text|mention)|{OUGHT}|{RECORD}",
    "note": r"(?:note )?to (?:self|myself)|write (?:this |it )?down|jot (?:this |it )?down",
    "brief": rf"and nothing else|(?:don't|do not|never) (?:forget|skip|leave out|miss|omit|ignore)(?: about)?(?: to include)?(?: the)? (?=[{REPO}{ALL}])|not (?:only|just) (?:the )?(?=[{REPO}])|besides (?=[{REPO}]+[^.;?!]*\b(?:too|also|as well)\b)|too|as well|can i (?:get|have|see)|could i (?:get|have|see)|let me know(?= (?:what|which)\b)|for (?=(?:(?:any|open|failing|broken|stale|red|the)\s+)*{BROKEN}\b)|"
             rf"(?:i|we)(?: would|'d)? (?:need|want|like)(?: to see| to know)?|(?:should|do|must) i(?: (?:need|have) to)? (?:look at|know(?: about)?|decide|see)|for me to (?:look at|see|decide|review)|that needs? (?:(?:my|a) )?(?:attention|decision|review)|(?:need|needs|waiting|pending|for) reviews?|"
             rf"waiting (?:on|for) (?:me|us|my review|a review|review|my decision)|(?:do|run|make|write|prepare|put together|get)(?: me| us)? (?:an?|the|my|one|our) (?:[\w-]+ )?(?={BRIEFS}\b)|get (?:me|us)|(?:an?|the|my|our|status|quick|short|daily|morning) update|update (?:me|us)|"
             rf"for (?=[{REPO}{ALL}])|(?:for|of) (?:today|this morning|the morning)|this morning|failed (?={BROKEN}\b)|stale work|pull requests?|state of(?: (?:my|the))?(?: (?:code|codebase|repos?))?|open (?={BROKEN}\b|(?:drafts|issues|branches)\b)|"
             r"what's up with|going on|look (?:at|into|over)|checks? (?:on|over)|need(?:s)? attention|for problems|for issues|last night|overnight|this week|since yesterday|a? ?brief (?:note|report|update) (?:on|about)|in (?:the )?(?:last|past) (?:day|week|night)|that nothing (?:is|has|was)? ?(?=(?:broken|broke|failing|failed|wrong)\b)|if (?=(?:any|a|the|my)\b[^.;?!]*\b(?:broke|broken|failed|failing)\b)|"
             rf"daily check(?:-?in)?s?|nightly checks?"}.items()}
FRAME = {k: set(COMMON) | set(v.split()) for k, v in {
    "check_file": "verify check confirm match matches matched matching against with to equal equals same identical hash digest checksum fingerprint sum value file download downloaded copy installer archive image package "
                  "good right correct intact genuine safe fine valid real original official published given listed stated expected posted one does do has have still here for from in of at as on lists listed says gives shows really actually = sha sha256 sha-256 sha256sum",
    "word_limit": "check confirm verify count counts word words long length total fit fits come comes stay stays does do has have contain contains still file document here currently",
    "file_search": "check confirm verify mention mentions mentioned contain contains contained include includes included say says word words phrase phrases text string term anywhere somewhere any in inside of there does do has have both all "
                   "with still file document should must",
    "note": "note make take write down remember add leave save keep jot new quick short that says saying which reads reading with text down me",
    "brief": "brief briefing report summary overview rundown status engineering quick short morning on of about across in with me us show give send tell what what's whats which how how's hows who's there there's doing going looking failing stale broken "
             "blocked stuck pending outstanding waiting unmerged prs pr pull requests check checks ci builds tests branches drafts workflows pipelines jobs attention need needs any anything all both each every repo repos "
             "repository repositories project projects code codebase github wrong problems health organs up look check-up standing full one open green red pass passes passed passing fail fails failed failure failures broke break breaks main running ran today decision decide decisions result results list plus "
             "summarize summarise are did had at their its new latest healthy health ok okay fine still timed work overall whether regress regressed three organ"}.items()}
CLOSED = set("of in from for to and or nor not no with without except than if when where who which whose that is are was were be under over below above at least most only just until after before by on off out up down into as but".split())
NOUNS = r"(?:[^\W\d_][\w'-]*\s+){1,4}?"
PAST = (r"(?:\w+ed|was|were|had|got|sent|said|gave|came|went|made|took|wrote|ran|left|put|found|bought|brought|built|began|broke|chose|did|drew|drove|fell|felt|grew|held|kept|knew|led|lost|met|paid|read|sold|saw|spent|spoke|stood|taught|thought|"
        r"threw|won|cut|let|hit|hurt|quit|set|shut)")
STORY = re.compile(rf"(?:(?:and|but|so|because|since|as)\s+)?(?:(?:i|we|he|she|they)|(?:my|the|our|his|her|their|an?|that|some)\s+[\w'-]+(?:\s+(?!that\b)[\w'-]+){{0,2}}?|[A-Z][\w-]+(?:'s)?)\s+(?:(?:just|already|finally|really|only just|both|all)\s+)?({PAST})\b", re.I)
ENDED = r"\b(?:stopp|cancel|scrapp|dropp|end|paus|kill|switch|turn|shut|finish|clos|remov|delet|undid|quit)\w*\s+(?:that|it|this|them|those|these|off|down|out|doing|using|reading|wanting)\b"
NOT_A_STORY = re.compile(r"\b(?:you|your|greg|want\w*|need\w*|ask\w*|meant?|told|said|hop(?:ed?|ing)|prefer\w*|requir\w*|decid\w*|agree\w*|promis\w*|chang\w*|forgot|wish\w*|expect\w*|suppos\w*|insist\w*|should|must|will|would|can|could|may|might|"
                         r"only|instead|too|also|except|unless|until|if|when|then|not|no|never|without|nothing|nobody|wrong|exclud\w*|includ\w*|skipp\w*|limited|week\w*|(?:mon|tues|wednes|thurs|fri|satur|sun)days?)\b|n't\b|\?|\d|"
                         rf"{ENDED}", re.I)
# These decide only whether a reading can be offered, never whether a mission may start: a word missing here shows him a reading he has to correct.
AGAINST = re.compile(r"\b(?:no|not|never|none|nothing|nobody|neither|nor|without|w/o|stop\w*|cancel\w*|end|pause|quit|unsubscribe|skip\w*|ignor\w*|avoid\w*|hide|hides|omit\w*|exclud\w*|drop\w*|remov\w*|exempt\w*|disabl\w*|kill\w*|mut(?:e|es|ed|ing)|silenc\w*|suspend\w*|halt\w*|delet\w*|eras\w*|scrub\w*|scrap\w*|scratch|"
                     r"undo\w*|undid|revert\w*|retract\w*|clear|strip\w*|tear|(?:turn|switch|shut|take|call|power|tak|clos)\w*\s+(?:\S+\s+){0,3}?(?:off|down)|get rid|forget|disregard|postpone\w*|lacks?|missing|absent|gone|removed|free|zero|except|besides|instead|rather|"
                     r"out|old|older|previous|former|last|differ\w*|different|wrong|already|unless|until|fails?|anything|opposite|doubt|yet)\b|n't\b|!=|\u2260", re.I)
WRITING = re.compile(r"\b(?:explain\w*|summar\w+|sum|gist|condens\w+|shorten\w*|trim|cut|reply|answer|respond|describe|translate|rewrite|write|draft|points?|tl;?dr|turn|make|get|give|gimme|boil|compress|paraphrase|edit|reduce|bring|outline|compose|"
                     r"version|abstract|retell|tell|proof\w*|rephrase|simplify|pitch|blurb|caption|email|post|tweet)\b", re.I)
APART = r"(?:except(?: for)?|exclud(?:e|es|ed|ing)|drop(?:ping)?|remov(?:e|ing)|omit(?:ting)?|exempt(?:ing)?|cut(?:ting)?|save for|never|without|w/o|not|no(?: need for)?|skip(?:ping)?|ignor(?:e|ing)|leav(?:e|ing) out|instead of|rather than|forget(?: about)?|minus|isn't(?: in)?|bar)"
APART_FROM_ALL = r"(?:but(?: not)?|besides|other than|apart from|aside from)"
ANY_ALL = re.compile(r"\b(?:every\s*thing|(?:all|each|every|any|both)(?: of)?(?: (?:my|the|our|these|those))?(?: (?:\d+|two|three|four|five|other|whole|entire|visible))? (?:repos?|repositor(?:y|ies)|codebases?|projects?)\b|"
                     r"(?:my|the|our)(?: (\d+|two|three|four|five))? (?:repos|repositories|codebases|projects)\b|the (?:rest|others?)\b|(?:all|both)(?: of (?:them|it|these|those))?(?=\s*(?:$|[.,;:?!()]| please\b| but\b| except\b)))", re.I)
NUMBERS = {"two": 2, "three": 3, "four": 4, "five": 5}
EVERY_DAY = re.compile(rf"\b(?:every|each)\s+(?:single\s+)?(?:morning|day|night)\b|\b(?:daily|nightly)\b(?=\s+(?:engineering\s+|morning\s+|standing\s+)?(?:{BRIEFS}|check)\b|\s*(?:$|[.,;:?!])|\s+(?:on|of|for|about|please)\b)", re.I)
TELL = re.compile(r"\b(?:brief|give|send|tell|show|get|let|want|need|like|start|check|report|update|write|prepare)\b", re.I)


def _mark(text: str, start: int, end: int, sign: str) -> str:
    return text[:start] + sign * (end - start) + text[end:]


def _shown(text: str, start: int, end: int, most: int = 120) -> str:
    said = " ".join(text[start:end].split()).strip(" ,;:")
    return said if len(said) <= most else said[:most].rstrip() + "..."


def _phrases(spec: dict) -> list:
    """What a text or a PDF mission searches for."""
    asked = [c["sensor"].get("params", {}) for c in spec["success_checks"]]
    return [p for a in asked for p in ([a["phrase"]] if "phrase" in a else a.get("phrases", []))]


def _names(visible: dict) -> dict:
    """What each repository GREG can see is called: by its folder and by its name on GitHub, in lower case."""
    known = {n.lower(): n for n in visible}
    return {**{other.lower(): n for n, other in visible.items() if other and other.lower() not in known}, **known}


def brief_words_only(text: str) -> bool:
    """Whether every word is one a request for a brief is made of."""
    text = ANY_ALL.sub(" ", EVERY_DAY.sub(" ", text.replace("\u2019", "'")))
    return not any(_unknown(text[a:b], "brief") for a, b in _pieces(text))


def daily(text: str) -> bool:
    """Whether "every morning" or "daily" belongs to what he asks for: not to a nightly build, a habit, a question about yesterday's brief, or a "not"."""
    text = text.replace("\u2019", "'")
    for start, end in _pieces(text):
        piece = text[start:end]
        rest = EVERY_DAY.sub(" ", piece)
        if rest != piece and not re.search(r"\b(?:not|no|never|stop\w*|cancel\w*|was|were|had)\b|n't\b|^\W*(?:is|was|did|does|has|where|why|when)\b|^\W*(?:i|we)\s+(?!want|need|would|like|really|also)\w", rest, re.I) and (
                re.match(r"\W*(?:before|when|while|after|at|by|around)\b", rest, re.I) and re.search(rf"\b(?:{BRIEFS})\b", text, re.I) or TELL.search(rest) or re.search(rf"\b(?:{BRIEFS}|check|checks)\b|\bwhat\b|\bwhich\b", rest, re.I) or not WORD.search(UNITS["brief"].sub(" ", rest))):
            return True
    return False


def _pieces(text: str) -> list[tuple[int, int]]:
    edges, start = [], 0
    for m in PIECES.finditer(text):
        edges.append((start, m.start()))
        start = m.end()
    return [(a, b) for a, b in [*edges, (start, len(text))] if text[a:b].strip()]


# Words that belong to the frame, and yet ask for something else where they stand: as an order, or about the brief or the note itself
TAKEN_DOWN = r"\btake\s+(?:(?:down|off|away|out)\s+(?:the|that|my|those)\s+notes?\b|(?:the|that|my|those)\s+notes?\b[^.;?!]*\b(?:down|off|away|out)\b)"
_LEAD = r"(?:^\W*(?:(?:please|and|then|just|also|now|can|could|would|will|you)\s+)*|\byou\s+(?:(?:please|just|also)\s+)?)"
_NEXT = rf"(?:{_LEAD}|\b(?:and|then|to|please)\s+(?:(?:then|also|please|just)\s+)?)"
ASTRAY = {"brief": r"\bopen (?:an?|one|new|another)\b|\bwhat(?:'s| is| are| does)\s+(?:an?\s+)?(?:engineering\s+)?(?:briefs?|prs?|pull requests?|checks?|ci|builds?)\b(?=\s*(?:mean\b.*)?[?.!]*\s*$)|"
                   rf"{_NEXT}(?:(?:open|pass|fail|break|block|clear)\s+(?:the|my|our|all|any|every|those|these)\b|decide\b)|\bone of\s+(?={ALL})|\b(?:if|when|whenever)\s+[^.;?!]*\b(?:fails?|breaks?)\b|"
                   r"^\W*(?:did|was|were|is|are|has|have|does|do|why|when|where)\s+(?:the|my|our|that|last|today's|yesterday's|this morning's)\s+(?:[\w']+\s+){0,2}brief\w*\b",
          "check_file": rf"{_NEXT}(?:(?:download|copy|archive|package|image|sum|sign)\b|file\b(?!\s+(?:a |the )?(?:verification )?record)|(?:correct|match)\s+(?={FILE}|it\b|the\b|my\b))",
          "file_search": rf"{_LEAD}(?:include|mention|contain|say|term|text|phrase)\b|\b(?:and|then|to)\s+(?:text|phrase)\b",
          "word_limit": rf"{_NEXT}(?:(?:document|total)\b|file\b(?!\s+(?:a |the )?(?:verification )?record)|fit\s+(?={FILE}|it\b|the\b|my\b))",
          "note": rf"{TAKEN_DOWN}|\b(?:which|what)\s+notes?\b|\btext\s+(?:me|it|this|that|us)\b"}
FOR_NOW = r"\b(?:this (?:week|month|morning)|today|tonight|(?:right )?now)\b"                                                  # beside "every morning"


def _marked(text: str, kind: str, spec: dict, visible: dict) -> tuple[str, dict]:
    """His words with everything the route used marked in place, and what else the reading needs."""
    known: dict = {"names": {}, "all": []}
    if kind == "brief":
        chosen = [r["name"] for r in spec["strategies"][0]["params"]["local"]]
        names = {**_names(visible), **{n.lower(): n for n in chosen}}
        one = "|".join(sorted(map(re.escape, names), key=len, reverse=True))
        for m in list(re.finditer(rf"(?<![\w-])(?:@|git@github\.com:|https?://)?(?:(?:[\w.~-]*/)+({one})(?:\.git)?(?:/[\w./-]*[\w-])?|({one}))(?:#\d+)?/?(?![\w/-])(?!\.\w)", text, re.I)):
            known["names"][m.start()] = names[(m[1] or m[2]).lower()]
            text = _mark(text, m.start(), m.end(), REPO)
        for i, m in enumerate(list(EVERY_DAY.finditer(text))):
            text = _mark(text, m.start(), m.end(), DAY if i == 0 and spec["closure"]["kind"] != "bounded" else STRAY)
        for m in list(ANY_ALL.finditer(text)):
            count = NUMBERS.get((m[1] or "").lower()) or (int(m[1]) if (m[1] or "").isdigit() else None)
            text = _mark(text, m.start(), m.end(), ALL if count in (None, len(chosen)) else STRAY)
            known["all"].append((m[0], bool(re.search(r"\bnot\s+(?:on\s+)?$", text[:m.start()], re.I))))
        for m in list(re.finditer(ASTRAY[kind] + (f"|{FOR_NOW}" if DAY in text else ""), text.replace("\u2019", "'"), re.I)):
            text = _mark(text, m.start(), m.end(), STRAY)
        return text, known
    if kind == "note":
        m = QUOTED.search(text)
        text = _mark(text, m.start(), m.end(), PHRASE) if m else text
        for m in list(re.finditer(ASTRAY[kind], text, re.I)):
            text = _mark(text, m.start(), m.end(), STRAY)
        return text, known
    check = spec["success_checks"][0]
    params, value = check["sensor"].get("params", {}), check["predicate"].get("value")
    name, first = Path(params.get("path", "")).name, None
    if kind == "file_search":
        from greg.planner import NEGATED_VERB
        for m in list(QUOTED.finditer(text)):
            if next(g for g in m.groups() if g is not None) in _phrases(spec):
                text = _mark(text, m.start(), m.end(), PHRASE)
        between = r"(?:,\s*(?:and\s+)?|\s+and\s+|\s*&\s*" + (r"|,?\s*n?or\s+" if value is False else "") + r")\s*"
        for m in list(re.finditer(rf"{PHRASE}+(?:{between}{PHRASE}+)+", text, re.I)):
            text = _mark(text, m.start(), m.end(), PHRASE)
        for m in list(NEGATED_VERB.finditer(text)) if value is False else []:
            text = _mark(text, m.start(), m.end(), NEVER)
    for m in list(A_FILE.finditer(text)):
        path = m[0]
        while path and Path(path).name != name and path[-1] in ".,;:?!)]}>*_":
            path = path[:-1]
        if Path(path).name == name:
            known.setdefault("path", path)
            text = _mark(text, m.start(), m.start() + len(path), FILE)
        elif kind == "check_file" and SUM_FILE.search(m[0].rstrip(".,;:?!)")):
            text = _mark(text, m.start(), m.end(), SUMS)
        first = first or m
    if "path" not in known and first:                   # the file under another name: a link, a folder spelled differently
        known["path"] = first[0].rstrip(".,;:?!)")
        text = _mark(text, first.start(), first.start() + len(known["path"]), FILE)
    for m in list(re.finditer(rf"(?<![\w/.-]){re.escape(name)}(?![\w-])", text)) if name else []:
        text = _mark(text, m.start(), m.end(), FILE)
    if kind == "check_file":
        for m in list(re.finditer(r"\b[0-9a-fA-F]{64}\b", text)):
            text = _mark(text, m.start(), m.end(), DIGEST) if m[0].lower() == str(value).lower() else text
        for m in list(re.finditer(r"\b(?:sha\d*sums?|checksums?)(?:\.txt)?\b(?=\s*(?:$|[.,;?!]|file))", text, re.I)):
            text = _mark(text, m.start(), m.end(), SUMS)
    if kind == "word_limit":
        for m in list(A_LIMIT.finditer(text)):
            if int(m[2]) - (m[1].lower() in ("under", "fewer than", "below")) == value:
                known.setdefault("limit", " ".join(m[0].split()))
                text = _mark(text, m.start(), m.end(), LIMIT)
    for a, b in _pieces(text):
        if m := re.search(ASTRAY[kind], text[a:b], re.I):
            text = _mark(text, a + m.start(), a + m.end(), STRAY)
    return text, known


def _unknown(piece: str, kind: str) -> list[tuple[int, int]]:
    """Where in this piece of his marked words stands something nobody accounts for."""
    def blank(m):
        return " " * len(m[0])

    def noun(m):                                        # "my cover letter ~/x.txt", and never "the intro of ~/x.txt"
        return m[0] if set(re.findall(r"[a-z']+", m[1].lower())) & CLOSED else blank(m)
    if kind in ("check_file", "word_limit", "file_search"):
        piece = re.sub(rf"\b(?:my|the|our|this|that|his|her|their|its|an?)\s+({NOUNS})(?:is\s+)?(?:at\s+)?(?=['\"\u201c\u2018]?{FILE})", noun, piece, flags=re.I)
    piece = re.sub(rf"(?<=[{MARKS}])'s\b", blank, UNITS[kind].sub(blank, piece))
    return [m.span() for m in WORD.finditer(piece) if m[0][0] == STRAY or m[0].lower().removesuffix("'s") not in FRAME[kind] and m[0].lower() not in FRAME[kind]]


def _apart(text: str, visible: dict) -> list:
    """The repositories he says to leave out, from the words around their names. It shapes what is offered, not what may start."""
    names, out = _names(visible), []
    one = "(?:" + ("|".join(sorted(map(re.escape, names), key=len, reverse=True)) or r"(?!)") + ")"
    several = rf"({one}(?:(?:\s*,\s*(?:and\s+|or\s+)?|\s+and\s+|\s+or\s+|\s*&\s*){one})*)(?![\w-])"
    fill = r"(?:(?:for|the|my|our|on|about|including|counting|in|with|anything|to)\s+)*"
    for pattern in (rf"(?<![\w-]){APART}\s+{fill}{several}", rf"(?:{ANY_ALL.pattern})\s*,?\s*{APART_FROM_ALL}\s+{fill}(?P<n>{one})(?![\w-])",
                    rf"\bleav(?:e|ing)\s+(?P<n>{one})\s+(?:out|aside|alone)\b", rf"(?<![\w-])(?P<n>{one})\s+(?:(?:isn't|is not)(?=\s*(?:$|[.,;!?]|in\b|needed|included|necessary|part\b))|not(?=\s*(?:$|[.,;!?]|needed|included|necessary))|can wait|can stay out|is out|aside|excluded)"):
        for m in re.finditer(pattern, text, re.I):
            if re.search(r"(?:n't|\bnot|\bnever)\s+$", text[:m.start()], re.I) or re.match(r"\s*(?:too|also|as well)\b", text[m.end():], re.I):
                continue                                # "don't forget billing"
            said = m.groupdict().get("n") or next(g for g in m.groups() if g and re.search(one, g, re.I))
            out += [names[w.lower()] for w in re.findall(rf"(?<![\w-]){one}(?![\w-])", said, re.I)]
    return list(dict.fromkeys(out))


def _brief(text: str, marked: str, known: dict, spec: dict, visible: dict, plain: list, left: list) -> tuple[str, str]:
    """Why a brief on what the route chose is not what he asked, and the brief to offer; ("", ...) when it is."""
    chosen = [r["name"] for r in spec["strategies"][0]["params"]["local"]]
    everything = list(visible) or chosen
    said_all = [a for a, but in known["all"] if not but and re.search(r"\b(?:all|both|every\w*|each|any|rest|others?)\b", a, re.I)]
    named = list(dict.fromkeys(known["names"].values()))
    asked = [(a, b) for a, b in plain if re.search(rf"[{REPO}{ALL}]|\b(?:{BRIEFS}|check|{BROKEN}|attention)\b", marked[a:b], re.I)]
    also = [(a, b) for a, b, _ in left if REPO in marked[a:b] and all(w.lower() in ("then", "after", "afterwards", "next", "first", "later", *FRAME["brief"]) or (
        w.lower() == "besides" and re.search(r"\b(?:too|also|as well)\b", text, re.I)) for w in re.findall(r"[a-z']+", marked[a:b], re.I))]          # "brief on shop, then billing"
    there = [n for at, n in known["names"].items() if any(a <= at < b for a, b in asked + also)] if asked else []
    apart = [n for n in _apart(text, visible or {n: "" for n in chosen}) if n not in there]
    offer, why = there or chosen, ""
    if apart:
        offer = [n for n in (everything if said_all or not set(chosen) - set(apart) else chosen) if n not in apart]
        why = f"you want {' and '.join(sorted(apart))} left out"
    elif said_all and named and set(named) != set(everything):
        offer = everything
        why = f"you said \"{said_all[0]}\" and named {' and '.join(named)}, and it covers either all it can see or the ones you name"
    elif left and (m := re.search(rf"\b(?:just|only)\s+(?:(?:the|my|on|for)\s+)*{REPO}+", marked, re.I)) and not re.search(r"\bnot\s+$", marked[:m.start()], re.I):
        offer = [n for at, n in known["names"].items() if m.start() <= at < m.end()] or offer
    elsewhere = [n for n in named if n not in apart and n not in offer]          # named in words nobody read: covered or left out?
    if left and elsewhere and not why:
        return (f"you named {', '.join(named)}, and it cannot tell which of them you want covered. For example, to cover them all, send: "
                f"Give me an engineering brief on {' and '.join(n for n in named if n not in apart)}."), ""
    if left and not why:
        unseen = [text[a + x:a + y] for a, b, spots in left for x, y in spots if marked[a + x] != STRAY and re.search(
            rf"(?:\b(?:on|about|for|across|in|and)|,|&|{REPO}\s*,?)\s+(?:(?:the|my|our)\s+)?$", marked[a:a + x] or marked[max(0, a - 3):a], re.I) and re.match(
            rf"\s*(?:repo\w*|codebase|project)?(?:\s+(?:please|pls|now|today|thanks|thank you|first))*\s*(?:$|[,&]|and\s+{REPO})", marked[a + y:b], re.I) and (REPO in marked or re.match(r"\s*(?:repo|codebase|project)", marked[a + y:b], re.I) or re.search(r"\bbrief", marked, re.I))]
        if unseen and len(unseen) == sum(len(spots) for *_, spots in left):
            offer = offer if named else []
            why = f"if {' or '.join(chr(34) + w + chr(34) for w in unseen)} is a repository, GREG cannot see it; it can see {', '.join(everything)}"
        else:
            why = f"a brief lists open pull requests, failing checks and stale work, and would do nothing about {_listed(text, marked, left)}"
            if not named and not said_all and any(re.search(r"\bbriefs?\b(?:\s+\w+)?\s+(?:on|about|for|of|to|from|over|covering)\b", marked[a:a + x], re.I) or re.search(r"\bbriefs?\s*$", marked[a:a + x], re.I) for a, b, spots in left for x, _ in spots[:1]):
                offer, why = [], why + f". It can see {', '.join(everything)}; name the ones to cover"          # "a brief on our two programs", "a brief must be drafted for the fabricators"
    if not why:
        return "", ""
    if not offer or not apart and not asked and AGAINST.search(_bearing(text, marked, left, "brief").replace("\u2019", "'")):
        return why + (". A running brief is paused or ended on its own page" if re.search(r"\b(?:stop|cancel|end|pause|quit|unsubscribe|no more)\b", text, re.I) else ""), ""
    return why, ("Every morning give" if spec["closure"]["kind"] != "bounded" else "Give") + f" me an engineering brief on {' and '.join(offer)}."


def _spans(piece: str) -> list[tuple[int, int]]:
    return [(piece.index(piece.strip()), len(piece.rstrip()))]


def _bearing(text: str, marked: str, left: list, kind: str) -> str:
    """The unread words that can turn the request round: beside what was used, or in a part that is itself an order. A story around it cannot."""
    order = r"\s*(?:(?:and|but|so|or|then|also|actually|please|just|oh)[\s,]+)*(?:no|not|never|don't|do not|stop|cancel|skip|ignore|scrap|forget|wait|leave|if|unless|then|explain|give|make|write|turn|cut|tell|show|send|summari[sz]e|get)\b"
    about = rf"[{MARKS}]" + (rf"|\b(?:{BRIEFS}|check|{BROKEN})\b" if kind == "brief" else "")
    return " ".join(text[a + x:a + y] for a, b, spots in left if re.search(about, marked[a:b], re.I) or re.match(order, marked[a:b].replace("\u2019", "'"), re.I) for x, y in spots)


# "Cancel that." after the request, and a first word nobody knows that orders something done to the thing itself ("zap the daily brief"):
# what GREG would offer to start may be what he wants ended. The verbs that only fetch are known.
CALLED_OFF = re.compile(r"\b(?:cancel|stop|scrap|forget|scratch|undo|drop|kill|ignore|disregard|skip|end)\s+(?:that|it|this|them|all of (?:that|it|this)|the (?:whole thing|request|mission))\b|\bnever ?mind(?:\s+(?:that|it|this|the)\b|[\s.!]*$)|\bon second thoughts?\b|"
                        rf"\bactually,?\s+(?:no|don't|not)\b|{ENDED}|{TAKEN_DOWN}", re.I)
FETCH = ("grab fetch pull gimme whip throw shoot hit gather compile produce create generate draft deliver hand provide spin cook scan eyeball inspect examine peek test measure compare validate ensure guarantee prove determine "
         "prepare write make let tell ask remind explain resume restart enable schedule watch monitor have has had is are was were did does can wants needs besides neither assess thats its heres theres that this it here there he she they we i run do bring put need want like love lets let's start begin use try review read study go keep file jot pen log record type set scribble stick pop enter capture").split()
AN_ORDER = re.compile(rf"\W*(?:(?:please|pls|hey|hi|greg|ok|okay|just|now|then|and|so|also|can|could|would|will|you|kindly|quickly)\W+)*(?P<verb>[a-z]+)\s+(?:(?:off|down|up|out|away)\s+)?(?:(?:the|my|our|that|this|these|those|every|each|all|any|an?|it|them)\b|[{MARKS}])", re.I)


def _against_it(text: str, marked: str, kind: str, left: list) -> bool:
    """Whether what is left over may end, undo or call off the thing the reading would start."""
    about = rf"[{MARKS}]" + (rf"|\b(?:{BRIEFS}|check|{BROKEN})\b" if kind == "brief" else r"|\bnotes?\b" if kind == "note" else "")
    for a, b, spots in left:
        piece = marked[a:b].replace("\u2019", "'")
        if CALLED_OFF.search(text[a:b].replace("\u2019", "'")):
            return True
        order = AN_ORDER.match(piece)
        if order and re.search(about, piece, re.I) and order["verb"].lower() not in (*FETCH, *CLOSED, "then", "also") and not order["verb"].lower().endswith(("ing", "ly")) and any(x == order.start("verb") for x, _ in spots) and not (
                piece[order.end() - 1] == REPO and re.fullmatch(APART, order["verb"], re.I)):          # "exclude billing": the offer leaves it out
            return True
    return False


def _listed(text: str, marked: str, left: list, most: int = 6) -> str:
    """The words nobody accounts for, each with what follows it, in his own spelling."""
    shown = []
    for a, b, spots in left:
        start, end = a + spots[0][0], a + spots[-1][1]
        if re.search(f"[{MARKS[:-1]}]", marked[start:end]):
            start, end = a, b                           # they stand on both sides of what was used
        elif not re.search(f"[{MARKS}]", marked[a:b]):
            start, end = a, b                           # a part of its own: all of it
        else:
            end = next((m.start() for m in re.finditer(f"[{MARKS[:-1]}]", marked[end:b])), b - end) + end
        said = " ".join(text[start:end].split()).strip(" ,;:&")
        shown.append(f'"{said if len(said) <= 120 else said[:120].rstrip() + "..."}"')
    return ", ".join(dict.fromkeys(shown[:most])) + (f" and {len(shown) - most} more" if len(shown) > most else "")


def second_look(text: str, proposal: dict, visible: dict | None = None) -> dict:
    """A keyword route's mission, let through or turned into a question; ``visible`` are the repositories GREG can see, with their GitHub names."""
    kind, spec = KINDS.get(proposal.get("origin")), proposal.get("spec")
    if kind is None or proposal["status"] != "PROPOSED" or not spec:
        return proposal
    his, text = text, text.replace("\u2019", "'").replace("\u2018", "'") if kind != "file_search" else text
    try:
        marked, known = _marked(text, kind, spec, visible or {})
        plain, left, story = [], [], []
        for a, b in _pieces(marked):
            spots = _unknown(marked[a:b].replace("\u2019", "'"), kind)
            if not spots:
                plain.append((a, b))
            elif not re.search(f"[{MARKS}]", marked[a:b]) and STORY.match(marked[a:b].strip()) and not NOT_A_STORY.search(A_LINK.sub(" ", marked[a:b + 1])):
                story.append(" ".join(his[a:b].split()))
            else:
                left.append((a, b, spots))
        doubt, reading = _judged(his, marked, known, kind, spec, visible or {}, plain, left)
        reading = "" if reading and _against_it(his, marked, kind, left) else reading
    except (ValueError, KeyError, TypeError, IndexError, StopIteration, RecursionError) as exc:      # what it cannot check, it does not start
        doubt, reading = f"it could not check what this would leave out of your words ({type(exc).__name__})", ""
    if not doubt:
        notes = ["repeats every day until you end it or its mandate expires"] if spec["closure"]["kind"] != "bounded" else []
        notes += ["not part of this mission, from your words: " + ", ".join(f'"{x[:160]}"' for x in story[:8])] if story else []
        return {**proposal, "notes": [*proposal.get("notes", []), *notes]} if notes else proposal
    asked = {"status": "NEEDS_INPUT", "origin": proposal["origin"], "questions": [f"GREG stopped before making this a mission: {doubt}" + ("" if doubt[-1] in ".?" else ".") + (
        f" GREG's reading: {reading} What is not in it will not be done. If it is what you mean, send it as it stands; if not, correct it and send that." if reading else
        "" if "send: " in doubt or doubt.endswith("to cover") else " Say it in other words.")]}
    return {**asked, "reading": reading} if reading else asked


def _judged(text: str, marked: str, known: dict, kind: str, spec: dict, visible: dict, plain: list, left: list) -> tuple[str, str]:
    """What stops it, and what he can send back instead; two empty strings when nothing does."""
    if kind == "brief":
        return _brief(text, marked, known, spec, visible, plain, left)
    checks = spec["success_checks"]
    if kind == "check_file" and SUM_FILE.search(checks[0]["sensor"].get("params", {}).get("path", "")):
        return "it would hold the list of checksums itself against that value; name the file the value belongs to", ""
    if kind == "file_search" and len(re.findall(f"{PHRASE}+", marked)) > len({str(c["predicate"].get("value")) for c in checks}) and not left:          # "it says "rent". It should be "fee""
        left = [(a, b, _spans(marked[a:b])) for a, b in plain if PHRASE in marked[a:b]]
    if not left:
        return "", ""
    rest = _listed(text, marked, left)
    if kind == "note":
        body = next(g for g in QUOTED.search(text).groups() if g is not None)
        if (m := re.match(r"\s*(?:please\s+)?(?:(?:can|could|would) you\s+(?:please\s+)?)?(?:remember|note|write down|make a note)\s+(?:that\s+)?(?!to\b|not\b)(\w.*?)[\s.]*$", text, re.I | re.S)) and len(left) == 1:
            whole = re.sub(r"[\"\u201c\u201d]", "", " ".join(m[1].split()))
            body = whole if len(whole) <= 300 and not re.search(r"\b(?:says|saying|reads|with the text)\b", whole, re.I) else body
        reading = "" if AGAINST.search(" ".join(text[a:b] for a, b, _ in left).replace(body, " ")) and PHRASE not in "".join(marked[a:b] for a, b in plain) else f'Make a note that says "{body}".'
        return f"it would write a note with the quoted words in GREG's own folder, and do nothing about {rest}", reading
    value, path = spec["success_checks"][0]["predicate"].get("value"), known.get("path", "")
    needed = {"check_file": (FILE, DIGEST), "word_limit": (FILE, LIMIT), "file_search": (FILE, PHRASE)}[kind]
    whole = all(any(sign in marked[a:b] for a, b in plain) for sign in needed)          # the plain question stands by itself; what is left is beside it
    around = _bearing(text, marked, left, kind).replace("\u2019", "'")
    if kind == "check_file":
        reading = f"Verify {path} against SHA-256 {value}."
        if not whole and AGAINST.search(around):
            return f"it can only say whether the file matches, and would do nothing about {rest}. To know whether it matches, send: {reading}", ""
    elif kind == "word_limit":
        reading = f"Is {path} {known.get('limit', f'at most {value} words')}?"
        if not whole and (WRITING.search(around) or AGAINST.search(around)):
            return f"it can only count the words of the file as it is, and would do nothing about {rest}. To have them counted, send: {reading}", ""
    else:
        phrases = ", ".join(dict.fromkeys(f'"{p}"' for p in _phrases(spec)))
        reading = f"Confirm {path} {'mentions' if value else 'never mentions'} {phrases}."
        if re.search(rf"{PHRASE}\s*,?\s*(?:and/)?or\s+(?:even\s+|maybe\s+)?{PHRASE}", marked, re.I):
            return f"it can say whether every phrase is there, or none is, not whether one or the other is; ask for one at a time, for example send: Confirm {path} mentions {phrases.split(', ')[0]}.", ""
        if not whole and AGAINST.search(around):
            return f"should {phrases} be in the file, or not? It would do nothing about {rest}. Send: Confirm {path} mentions {phrases}. Or send: Confirm {path} never mentions {phrases}.", ""
    return f"it would do nothing about {rest}", reading


# -- "Fix shop: ..." ------------------------------------------------------------------------------------------------------------

# "Update billing: Mrs. Alvarez wants her invoices by mail" is about a desk, not a repository: one of these in the change says it is code
CODE_WORDS = re.compile(r"[`_#{}()=]|\b\w+\.[a-z]{1,4}\b|\b(?:tests?|bugs?|functions?|modules?|endpoints?|apis?|pages?|buttons?|links?|typos?|readme|docs|documentation|css|html|json|sql|scripts?|errors?|crash\w*|exceptions?|log ?ins?|logs|logging|"
                        r"imports?|builds?|lint\w*|config\w*|dependenc\w+|packages?|checkout|quer(?:y|ies)|databases?|migrations?|timeouts?|retr(?:y|ies)|parsers?|routes?|cli|commands?|refactor\w*|renam\w+|cod(?:e|ing)|variables?|constants?|caches?|"
                        r"footers?|ui|calculat\w+|round\w*|validat\w+|pars(?:e|es|ing)|sort(?:s|ed|ing)?|render\w*|coverage|null|pointer|docker\w*|cors|ci|cd|branch(?:es)?|commits?|compil\w+|npm|pip|yarn|node|python|django|react|typescript|javascript|java|"
                        r"rust|golang|webhooks?|tokens?|cookies?|auth\w*|permissions?|uploads?|downloads?|pagination|filters?|schemas?|workers?|threads?|async|deadlock|regex\w*|unicode|utf-?8|encoding|locale|i18n|safari|chrome|firefox|browsers?|widgets?|"
                        r"components?|layouts?|icons?|modals?|popups?|dropdowns?|tooltips?|notifications?|email (?:template|link)s?|carts?|currency|timezones?|installs?|env)\b", re.I)
LEAVE_IT = re.compile(r"\s*(?:(?:and|but|so|or|oh|actually|ok|okay|hm+|well|wait)[\s,]+)*(?:on second thoughts?[\s,]+)?(?:no|nope|never ?mind(?: that| it)?|not yet|hold off(?: for now)?|scrap (?:that|it)|forget (?:it|that|about it)|wait|leave (?:it|that|them|the code)(?: alone| as (?:it|they) (?:is|are))?(?: for now)?|"
                      r"(?:don't|do not) (?:change|touch|edit|do) (?:anything|a thing|it|that|any of it)(?: yet| for now)?|just (?:tell|show|list|explain)\b.*|(?:it's|that's|it is|that is)? ?(?:already )?(?:fixed|done|solved|working)(?: now)?|(?:it|that) works(?: now)?)\s*", re.I)
DONE = re.compile(r"\b(?:already (?:fix\w*|done|did|work\w*|handl\w*)|is (?:already )?(?:fixing|handling)|(?:i|we|he|she|they|[A-Z]\w+) (?:have |has |just )?(?:fixed|solved|repaired|finished|handled))\b")
# What a coding worker, which changes a copy of one repository, does not do: other people, other places, other times, money
_DAY = r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day|tomorrow|tonight|noon|midnight|lunch|christmas)"
_ALSO = r"(?:(?:and|then|but|also|please|so|just|while (?:you're|you are) at it,?)\s+)*"
BESIDES = re.compile(rf"(?:[.;!,]\s*|\s(?:and|then|but)\s+){_ALSO}("
                     r"(?:(?:tell|let|e-?mail|message|notify|call|phone|text|ask|show|send|remind)\s+(?:me|us|him|her|them|my|(?-i:[A-Z])\w+|(?:the|a|every)\s+(?:clients?|team|boss|customers?|plumber))\b|(?:deploy|merge|ship|publish|release|push)(?:\s+(?:it|them|this|that|everything|the (?:change|fix|result|branch|pr)s?)\b|(?=\s*(?:$|[.;!,])))"
                     r"|(?:order|buy|pay)\s+(?:\d|some|more|the|a|for)\b|brief\s+(?:me|us)\b|spend\s+(?:no|at|up|less)\b|take\s+(?:no|at)\b|do the same\b|only\s+(?:if|when|after|once)\b)[^.;!]*"
                     rf"|(?:by|before|on|until|after)\s+{_DAY}\b[^.;!]*)|[.;!,]\s*{_ALSO}((?:cancel|wait|hold)\b[^.;!]*)|(?<!\bdue)(?<!\bfor)(?<!\bis)(?<!\bare)\s+((?:tomorrow|tonight|by {_DAY})(?=\s*(?:$|[.;!,]))[^.;!]*)", re.I)
# "why is the login page slow", "does it retry": asked; "when a file is missing it crashes", "should not crash": told
A_QUESTION = re.compile(r"\s*(?:(?:how|what|why|where|who|which|when)\s+(?:(?:[\w'-]+\s+){0,3}?(?:is|are|does|do|did|can|could|should|would|will|was|were)\s+(?:it|this|that|there|the|we|i|you|they|my|our|an?|any)\b|(?:is|are|does|do|did|can|could|should|would|will|was|were|happens|to)\b)|"
                        r"how (?:come|many|much|long|often)\b|(?:is|are|does|did|can|could|should|would)\s+(?:it|this|that|there|the|we|i|you|they|my|our|an?|any)\b)", re.I)


def code_question(text: str, name: str, objective: str, named_as_code: bool, others) -> dict | None:
    """Why "Fix NAME: ..." should not send a coding worker yet; None when it may be proposed. His whole objective goes to the worker, so nothing
    is dropped here: what can be wrong is that he means no work, no code, or a second repository as well."""
    plainly, reading = QUOTED.sub(" ", objective.replace("\u2019", "'")), f"Change {name} code: {objective.strip()}"

    def ask(why, offer=""):
        return {"status": "NEEDS_INPUT", "origin": "template:code-change", "questions": [why + (f" If you do, send: {offer}" if offer else "")], **({"reading": offer} if offer else {})}
    if stop := next((plainly[a:b].strip() for a, b in _pieces(plainly) if LEAVE_IT.fullmatch(plainly[a:b])), ""):
        return ask(f"You also said \"{stop}\". This would send a coding worker to change {name}. Say only the change you want, or ask for an engineering brief on it.")
    if plainly.rstrip().endswith("?") or A_QUESTION.match(plainly) and "." not in plainly:
        return ask(f"That reads as a question, and this would send a coding worker to change {name}. Say the change you want, or ask for an engineering brief on it.")
    if second := next((o for o in others if o.lower() != name.lower() and re.search(rf"\b(?:improve|change|fix|modify|update|extend)\s+(?:the\s+)?{re.escape(o)}\b[^.;?!]{{0,20}}:", plainly, re.I)), ""):
        return ask(f"You named two repositories, {name} and {second}. A coding worker changes one at a time: ask for each by itself.")
    if DONE.search(plainly):
        return ask(f"That reads as something already done, and this would send a coding worker to change {name}. Say the change you still want.")
    if beside := [next(g for g in m.groups() if g) for m in BESIDES.finditer(plainly)]:
        rest = re.sub(r"\s+(?=[.,;!])", "", " ".join(BESIDES.sub(" ", objective).split())).strip(" ,;")
        return ask(f"A coding worker changes a copy of {name}, now, and does nothing else. It would do nothing about " + ", ".join(f'"{" ".join(b.split())}"' for b in beside[:4]) + ".",
                   f"Change {name} code: {rest}" if len(rest) > 5 and not BESIDES.search(rest) else "")
    if not named_as_code and re.fullmatch(r"[a-z]+", name) and name not in ("greg", "uniimente", "kernel") and not CODE_WORDS.search(objective):
        return ask(f"Do you mean the code of {name}? Nothing in the rest says so, and this would send a coding worker to change it.", reading)
    return None
