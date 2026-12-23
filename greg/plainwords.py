"""More of the ways people ask for the jobs GREG already does.

Three of GREG's jobs were known by a few exact wordings: a limit on words only as "under/at most/no more than N words", a search only by
"mentions/contains/includes", a change of code only as "Fix NAME: ...", and a note only with its text in quotes. This module reads more, and
keeps the rule of ``wordgate``: nothing starts unless every word of the request is accounted for.

* ``limits`` and ``absence`` find what the word-count and search jobs need. ``wordgate`` then accounts for every other word.
* ``restated`` matches a dictated note or a change of code from the first word to the last. Anything more in the request (a time, a person, a
  second job, a "not") leaves the form unmatched, and GREG asks as it did before. What it read is shown as "read as: ...".

No model is used.
"""

from __future__ import annotations

import re

FILE, PHRASE = "\ue001", "\ue004"          # the marks wordgate puts in the place of the file and of the quoted phrases

# -- a limit on words -----------------------------------------------------------------------------------------------------------

_ONES = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), 1)}
_TENS = {w: 10 * n for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_WORDED = "|".join([*sorted([*_ONES, *_TENS], key=len, reverse=True)])
_N = (rf"(\d{{1,3}}(?:,\d{{3}})+|\d{{1,4}}(?:\.\d)?k|\d{{1,7}}(?![\d,.]*\d)|(?:an?|{_WORDED})\s+(?:hundred|thousand)(?:\s+(?:and\s+)?(?:{_WORDED}|(?:an?|{_WORDED})\s+hundred))*|(?:{_WORDED})(?:[\s-](?:{_WORDED}))?)")
_CAP = r"(?:limit|cap|max(?:imum)?|ceiling)"
_OVER = r"(?:over|past|above|beyond|more\s+than|longer\s+than)"
LIMITS = tuple((re.compile(form, re.I), less, asked) for form, less, asked in (
    (rf"(?:\b(?:not|never|cannot|cant|mustnt|shouldnt|wont|dont)|n't)\s+(?:(?:be|go|run|get)\s+(?:any\s+)?{_OVER}|exceed|pass)\s+(?:the\s+)?{_N}\s+words?\b", 0, False),
    (rf"(?:\b(?:under|below|less\s+than|fewer\s+than|shorter\s+than)|<)\s*{_N}\s+words?\b(?!\s+(?:from|of)\s+the\b)", 1, False),
    (rf"(?:\b(?:at\s+(?:the\s+)?(?:very\s+)?most|(?:no|not)\s+(?:more|longer|bigger)\s+than|(?:no|not)\s+(?:over|above|past)|up\s+to|within|fits?\s+(?:in|into|inside)|(?:a\s+)?max(?:imum)?(?:\s+of)?|capped\s+at|limited\s+to)|<=|\u2264)\s*{_N}\s+words?\b(?:\s+max(?:imum)?\b)?", 0, False),
    (rf"\b{_N}\s+words?\s*,?\s+(?:or\s+(?:less|fewer|under|below|shorter)|max(?:imum)?|tops|at\s+(?:the\s+)?(?:very\s+)?most|and\s+(?:no|not)\s+more)\b", 0, False),
    (rf"\b(?:word[- ])?{_CAP}(?:\s+(?:here|on\s+(?:it|this|that)|for\s+(?:it|this|that)))?(?:'s|\s+is|\s+of|\s+was)?\s*[=:]?\s*{_N}(?:\s+words?\b)?", 0, False),
    (rf"\b(?:{_OVER}\s+(?:the|its|their|my|our|a|that)\s+){_N}[- ]words?\s+{_CAP}\b", 0, True),
    (rf"\b{_N}[- ]words?\s+{_CAP}\b", 0, False),
    (rf"\bword[\s-]?count\s+(?:(?:is|be|stays?|under|now)\s+)?(?:under|below|less\s+than|fewer\s+than)\s+{_N}(?!\s*words?\b)", 1, False),
    (rf"\bword[\s-]?count\s+(?:(?:is|be|stays?|now)\s+)?(?:at\s+most|no(?:t)?\s+(?:more\s+than|over|above)|within|up\s+to)\s+{_N}(?!\s*words?\b)", 0, False),
    # "did it go over 1200 words?" is answered by "at most 1200"; "it must go over 1200 words" is not, so these count only in a question
    (rf"\b(?:(?:go|goes|gone|going|went|run|runs|ran|come|comes)\s+)?(?:{_OVER}|exceed(?:s|ed|ing)?)\s+{_N}\s+words?\b", 0, True)))
_ASKED = re.compile(r"^\W*(?:(?:hi|hey|hello|hiya|heya|howdy|yo|there|morning|afternoon|evening|good|greg|ok|okay|so|and|please|pls|quick\s+(?:question|one))\W+)*(?:is|isn't|are|does|do|did|has|have|will|would)\b|\b(?:if|whether)\b", re.I)
_AT_LEAST = re.compile(r"\b(?:needs?|must|should|has\s+to|have\s+to|ought|suppos\w+|requir\w+|want\w*|at\s+least|min(?:imum)?|make\s+sure|when(?:ever)?|once|(?:let\s+me\s+know|tell\s+me|warn|alert|remind|notify)\b.*\bif\b.*\b(?:goes|gets|runs|comes))\b", re.I)


def _number(said: str) -> int:
    said = said.lower().replace(",", "").replace("-", " ")
    if said[-1] == "k" and said[0].isdigit():
        return round(float(said[:-1]) * 1000)
    if said.isdigit():
        return int(said)
    total, last = 0, 0
    for word in said.split():
        if word in ("hundred", "thousand"):
            total, last = total + max(last, 1) * {"hundred": 100, "thousand": 1000}[word], 0
        elif word != "and":
            last += 1 if word in ("a", "an") else _ONES.get(word) or _TENS[word]
    return total + last


def limits(text: str) -> list[tuple[int, int, int]]:
    """Where the request sets a limit on words, and the largest count each allows."""
    text, found = text.replace("\u2019", "'"), []
    for form, less, asked in LIMITS:
        for m in form.finditer(text):
            start = max([0, *(e.end() for e in re.finditer(r"[.!?;]\s", text[:m.start()]))])
            sentence = text[start:m.end()]
            if not re.search(r"word", m[0], re.I) and not re.search(r"\bwords?\b", text, re.I):          # "the limit is 650": of what?
                continue
            if asked and (not _ASKED.search(sentence) or _AT_LEAST.search(sentence)):
                continue
            if not any(a < m.end() and m.start() < b for a, b, _ in found):
                found.append((m.start(), m.end(), _number(m[1]) - less))
    return sorted(found)


# -- whether a file says something ------------------------------------------------------------------------------------------------

_NOT = (r"(?:never|not|cannot|no\s+longer|nowhere|(?:does|do|did|is|are|was|were|has|have|had|ca|can|wo|could|would|should|must)n'?t)")
_HOLDS = r"(?:mention|contain|include|say|use|have|has|appear|show\s+up|turn\s+up|crop\s+up|exist)"
SAYS_NOT = re.compile(rf"\b{_NOT}\s+(?:(?:ever|actually|still|even|currently|to|be|get|anywhere)\s+)*(?:{_HOLDS}\w*(?:\s+up)?|in(?:side)?|there|anywhere|present)\b"
                      rf"|(?:\b(?:has|have|had|contains?|includes?|mentions?|says?|is|are|with)\s+)?\bno\s+(?:more\s+|longer\s+)?(?:(?:mentions?|traces?|signs?|instances?|occurrences?|references?)\s+(?:of|to)\s+)?(?=(?:the\s+(?:words?|phrases?)\s+)?{PHRASE})"
                      rf"|(?:\b(?:has|have|had|contains?|includes?|mentions?|says?|is|are|with)\s+)?\bneither\s+(?:of\s+)?(?={PHRASE})"
                      rf"|\bfree\s+(?:of|from)\s+(?=(?:the\s+(?:words?|phrases?)\s+)?{PHRASE})|\bgone\b(?!\s+(?:in|over|past))(?:\s+from(?=\s+(?:[\w']+\s+){{0,3}}?{FILE}))?|\b(?:been|is|was)\s+(?:removed|deleted|taken\s+out|cut)\s+(?:from|of)(?=\s+(?:[\w']+\s+){{0,3}}?{FILE})", re.I)
_OPEN = re.compile(rf"\b(?:{_NOT}|no|none|neither|nor|nothing|without|except|unless|only|just|instead|rather|other\s+than|apart\s+from|besides|missing|absent|lack\w*|gone|removed|deleted|out|away)\b|n't\b", re.I)
_JUST_ASKING = re.compile(r"\b(?:have|take|get)\s+a\s+(?:quick\s+|good\s+)?look\b|\bjust\s+(?=(?:quickly\s+)?(?:check\w*|confirm\w*|mak\w+\s+sure|see|tell|let|look\w*|search|want\w*|need\w*|verify\w*|wondering|curious|double|asking)\b)|\bor\s+not\b", re.I)
SOUGHT = re.compile(rf"\b(?:{_HOLDS}\w*|said|had|got|in|inside|into|from|anywhere|somewhere|find|search|scan|look|there|for|any|free)\b", re.I)


def absence(marked: str) -> bool | None:
    """Whether the words ask that the phrases be absent (True) or present (False); None when they leave it open."""
    marked = re.sub(rf"{PHRASE}+(?:\s*,?\s*(?:and|nor|&|,)\s*(?:(?:and|nor)\s+)?{PHRASE}+)+", PHRASE, marked.replace("\u2019", "'"), flags=re.I)
    rest, denied = SAYS_NOT.subn(" ", marked)
    rest = _JUST_ASKING.sub(" ", rest)
    if _OPEN.search(rest) or denied and re.search(rf"\b{_HOLDS}s?\b", rest, re.I):
        return None
    return bool(denied)


# -- a note without quotes --------------------------------------------------------------------------------------------------------

HELLO = (r"(?:(?:hi|hey|hello|hiya|heya|howdy|yo|good\s+(?:morning|afternoon|evening)|(?:morning|afternoon|evening)(?=\s*[,.!])|greg|ok|okay|so|and|also|quick\s+(?:one|question|favou?r)|one\s+(?:more\s+)?thing|sorry\s+to\s+bother\s+you|please|pls|plz|kindly|just)\b"
         r"(?:\s+there|\s+again|\s+greg)?[\s,.!:;-]*)*")
BYE = (r"(?:[\s,.!?;:-]+(?:please|pls|plz|thanks|thank\s+you|thx|ty|tysm|cheers|many\s+thanks|thanks\s+(?:a\s+lot|a\s+bunch|so\s+much|in\s+advance|again)|thank\s+you\s+(?:so|very)\s+much|ok|okay|greg|asap|if\s+you\s+(?:can|could)|"
       r"ta(?=[\s.!]*$)|if\s+you\s+don't\s+mind|when(?:ever)?\s+you\s+(?:can|get\s+a\s+(?:chance|minute|moment)|have\s+(?:a\s+)?(?:time|chance|minute|moment))|get\s+(?:that|this|it)\s+done|do\s+(?:that|this|it)\s+(?:for\s+me|now)))*[\s.!]*")
ASK = (r"(?:(?:would|do)\s+you\s+mind\s+|(?:can|could|would|will)\s+(?:you|u|ya|somebody|someone|anybody|anyone)\s+(?:please\s+|just\s+|quickly\s+|kindly\s+)*|(?:i|we)(?:'d|\s+would)?\s+(?:want|need|like|love)(?:\s+you)?\s+to\s+|(?:let's|lets)\s+|please\s+|pls\s+|plz\s+|just\s+)?")
_A_NOTE = r"(?:(?:a|an|the|this|one|another|my)\s+)?(?:(?:quick|short|new|small|little)\s+)*note"
_CALLED = (rf"(?:(?:make|take|add|leave|write|save|keep|create|start|do|put|get|put\s+down|jot\s+down|write\s+down)(?:\s+(?:me|us))?\s+{_A_NOTE}(?:\s+for\s+(?:me|us|myself))?|(?:new|quick|another)\s+note|note(?:\s+for\s+me)?|(?:a\s+)?note\s+to\s+(?:self|myself|me)|"
           rf"(?:pop|put|stick|drop|get|add|save|write)\s+(?:this|that|it)\s+(?:in|into|down\s+in|down\s+as|as)\s+{_A_NOTE}(?:\s+for\s+me)?|"
           rf"(?:pop|put|stick|drop|get|add|save|write|scribble|jot)(?:\s+(?:this|that|it))?(?:\s+down)?\s+(?:in|into|to)\s+(?:my|the|your)\s+(?:notes?|notebook|note\s?pad)|"
           rf"(?:(?:i|we)(?:'d|\s+would)?\s+(?:want|need|like)\s+)?{_A_NOTE}\s+(?:kept|made|saved|written|taken|left)(?:\s+down)?|this\s+(?:needs|wants)\s+(?:writing|noting|jotting)(?:\s+down)?|this\s+is\s+worth\s+(?:writing|noting)(?:\s+down)?)")
_DOWN = r"(?:(?:jot|write|get|put|take|scribble)(?:\s+(?:this|that|it))?\s+down(?:\s+for\s+me)?(?:\s+this)?|(?:writing|jotting)(?:\s+this)?\s+down|noting(?:\s+down)?|jot\s+this|remember(?:\s+this)?|note(?:\s+down)?)"
_THANKS = r"(?:[\s,]+(?:please|pls|plz|thanks|thx|cheers))?"
_THEN = r"(?:\s*,?\s+(?:with\s+)?(?:the\s+|this\s+)?(?:text|words?|wording|contents?)(?:\s+(?:is|are|reads|of|being))?\s*(?::|(?<=is)\s|(?<=reads)\s)|\s*(?::|[\u2013\u2014-]+(?=\s)|[.?!,](?=\s))|\s+(?:that|saying|to\s+say|which\s+says)\b(?:\s+(?:says|reads))?\s*:?|\s+(?:of|about)\s+this\s*[:,-])"
PLAIN_NOTE = re.compile(rf"{HELLO}{ASK}(?:{_CALLED}{_THANKS}(?:(?P<named>{_THEN})|\s+of\b)|{_DOWN}{_THANKS}(?:(?P<told>(?:\s+that)?\s*(?::|[\u2013\u2014-]+(?=\s))|(?<!remember)(?<!note)\s*,(?=\s)|\s+that\b)|(?=\s)))\s*(?P<body>\S.*?){BYE}", re.I | re.S)
_ABBREVIATION = r"(?<!\bMr)(?<!\bMrs)(?<!\bMs)(?<!\bDr)(?<!\bSt)(?<!\bNo)(?<!\bapprox)(?<!\bvs)"
# In a note's text: words said to GREG, a second job, or a sign that he means a habit, a condition or something to look up
NOT_ONE_NOTE = re.compile(rf"\b(?:and|then|also|plus|but)\s+(?:(?:then|also|please|just)\s+)?(?!(?:that|if|so|when|because|is|was|as|said|says|told|for|with|on|in|by|of|to|at|after|before)\b)\w+\s+(?:it|them|this|that)\b(?!\s+(?:is|was|are|were|has|had|will|would|can|could|should|must|may|might)\b)|"
                          rf"[\"\u201c\u201d]|[!?;]\s|{_ABBREVIATION}\.\s|\n|\?\s*$|\b(?:remind|tell|show|send|e-?mail|text|call|ping|message|give|let|ask|bring|read|brief)\s+(?:me|us)\b|\b(?:and|then|also|plus|but)\s+(?:(?:then|also|please|just)\s+)?"
                          r"(?:e-?mail|send|text|forward|share|post|print|put|add|pin|copy|read|stick|set|remind|tell|notify|cc|attach|file|upload|save|move|call|order|book|pay|delete|make|check|brief|fix|let|give|show|translate|schedule|don't|do\s+not|not|cancel|scrap|ignore)\b|"
                          r"\bas\s+(?:they|it|he|she|you|we)\b|\b(?:actually|nvm|never\s?mind|scratch|scrap|forget|cancel|ignore)\s+(?:that|it|this|no|don't)\b|\b(?:nvm|never\s?mind)\b|,\s*(?:in|as)\s+(?:a\s+|an\s+)?(?:spanish|french|german|email|letter|table|list|bullets?|pdf|word)\b", re.I)
NOT_ITS_TEXT = re.compile(r"\W*(?:it|this|that|them|these|those|one|something|anything|everything|nothing|down|here|again|to|not|never|me|us|who\w*|what\w*|when\w*|where\w*|how|why|which\w*|if|unless|until|once|after|before|every|each|any\w*|tomorrow|tonight|today|later|next|at|on|in|for|from|with|about)\b", re.I)


NOTE_AFTER = re.compile(rf"{HELLO}(?P<body>\S.*?)\s*(?:[.!;,]|\s[\u2013\u2014-]+)\s+(?:(?:and|so)\s+)?{ASK}(?:(?:note|write|jot|put|get|take|scribble)\s+(?:that|this|it)\s+down(?:\s+(?:as\s+{_A_NOTE}|in\s+(?:my|the)\s+notes?))?|"
                        rf"(?:add|put|save|keep|pop|stick|write|make)\s+(?:that|this|it)\s+(?:as|in|into|to|a)\s*(?:{_A_NOTE}|(?:my|the)\s+notes?)|(?:make|take|add)\s+{_A_NOTE}\s+of\s+(?:that|this|it)|note\s+(?:that|this|it))(?:\s+for\s+me)?{BYE}", re.I | re.S)
# "check ~/a.txt, note it down" is another job first; and a question is not a thing to write down
A_JOB_FIRST = re.compile(r"[/~\ue001?]|^\W*(?:check|verify|brief|give|send|show|tell|look|see|is|are|am|does|do|did|can|could|would|will|has|have|compare|confirm|find|search|count|make|get|run|start|stop|cancel|fix|change|add|remove|update|let|if|when|please|read|open|ask|remind|call|email|text|what|why|how|who|where|which)\b", re.I)


def plain_note(text: str) -> tuple[str, bool] | None:
    """The text of a note he dictates without quotes, and whether it is plainly the text ("that ...", ": ...") and not a thing to look up
    ("write down the failing checks"). None when a note is not all he asks."""
    m = PLAIN_NOTE.fullmatch(text.strip())
    if not m and (after := NOTE_AFTER.fullmatch(text.strip())):
        body = after["body"].strip()
        return None if len(body) > 300 or len(re.findall(r"\w+", body)) < 3 or NOT_ONE_NOTE.search(body) or A_JOB_FIRST.search(body) else (body, True)
    if not m:
        return None
    body, plainly = m["body"].strip().rstrip(","), bool(m["named"] or m["told"])
    if len(body) > 300 or len(re.findall(r"\w+", body)) < 2 or NOT_ONE_NOTE.search(body) or (not plainly and NOT_ITS_TEXT.match(body)):
        return None
    return body, plainly


# -- a change to the code of one repository ------------------------------------------------------------------------------------------

_CODE = r"(?:repo(?:sitory)?|code(?:base)?|app|site|website|web\s?shop|software|project)"
_DO = (r"(?:add(?!\s+(?:a\s+|the\s+|my\s+)?(?:note|reminder)\b)|allow|bring\s+back|bump|cent(?:er|re)|change(?!\s+my\s+mind\b)|clean\s+up|correct|cover|decrease|delete|disable|display|enable|enlarge|extend|fix|get\s+rid\s+of|handle|hide|implement|improve|increase|kill(?=\s+(?:the|an?|that|those|these|all|every|our|my)\s)|start(?=\s+(?:[\w'-]+\s+){1,3}(?:at|from|with)\b)|let(?!\s+me\b|\s+us\b)|lower|"
       r"make(?!\s+(?:me|us|sure)\b|\s+(?:an?|the|my)\s+(?:[\w-]+\s+)?(?:brief|briefing|report|summary|overview|update|note|list|copy|plan)\b)|modify|move(?!\s+on\b)|paginate|prevent|put(?!\s+together\b|\s+down\b|\s+(?:a|the|another|one)\s+(?:coding\s+)?(?:worker|coder|developer|dev|engineer)\b)|raise|reduce|refactor|remove|rename|reorder|replace|resize|rewrite|round|set(?!\s+up\b)|shorten|"
       r"shrink|simplify|sort|speed\s+up|split|stop(?=\s+(?:the|it|its|an?|users?|customers?|people|visitors?)\s+(?:[\w-]+\s+){0,3}(?:from\s+)?\w+ing\b)|support|swap|switch|translate|trim|turn\s+(?:off|on)|update(?!\s+me\b|\s+us\b)|upgrade|use|validate|wrap|write\s+(?:an?\s+|the\s+|some\s+|more\s+)?(?:\w+\s+)?tests?)\b")
_WORKER = r"(?:a|the|your|another|one)\s+(?:coding\s+)?(?:worker|coder|developer|dev|programmer|engineer)"
_A_CODER = re.compile(r"\b(?:coding|coder|developer|dev|programmer)\b", re.I)          # "send a worker to the shop" may be about a parcel: then GREG asks if he means the code
_WHY = r"(?P<why>,?\s+(?:because|since|cause|cuz)\b.+?|\s*,\s*(?:it|they|right\s+now|currently|at\s+the\s+moment)\b.+?)?"          # "..., they get cut off": it goes to the worker too
_NOTHING_SAID = re.compile(rf"{_DO}\s+(?:it|this|that|them|these|those|something|things?|stuff|everything|anything|bugs?|issues?|problems?)\W*", re.I)
_CODE_JOB = re.compile(r"\b(?:failing|failed|broken|red)\s+(?:checks?|tests?|builds?|ci|pipelines?)\b", re.I)


_BY_WORKER = rf"(?:(?:have|get|ask|send|start|put|use|commission)\s+{_WORKER}\s+(?:to\s+)?|(?:can|could|would|will)\s+{_WORKER}\s+(?:please\s+)?)"
_GO = r"(?:[\s,.;-]+(?:please\s+)?(?:(?P<sent>(?:send|get|put|have|use)\s+(?:a|the|your)\s+(?:coding\s+)?(?:worker|coder|developer|dev)(?:\s+on\s+(?:it|this|that))?|(?:change|fix|update)\s+(?:the|its)\s+code)|(?:change|fix|correct|sort)\s+(?:it|this|that)))"
_CODE_THING = (r"(?:checkout|page|pages|site|website|app|code|codebase|repo|form|forms|button|buttons|menu|footer|header|banner|template|templates|email\s+template|api|cart|basket|login|navbar|sidebar|layout|css|stylesheet|homepage|dashboard|tests?|script|"
               r"database|settings\s+page|config|search\s+box|popup|modal|totals?|field|column|table|label|icon|logo|theme|link|links|text|copy|title|heading|error|errors|bug|bugs|currency|default|export|import|invoices?|receipts?)")


def _inside(change: str, names) -> tuple[str, bool] | None:
    """The one repository a change names in its own words ("shop's green button", "the default currency in billing"), and whether they call it code."""
    said = {n for n in names if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", change, re.I)}
    if len(said) != 1:
        return None
    n = re.escape(said.pop())
    if not (m := re.search(rf"(?:\b(?:in|on|of|from|to|for|inside|within)\s+(?:the\s+|my\s+|our\s+)?(?P<a>{n})(?P<code>(?:'s)?\s+{_CODE}\b)?|(?<![\w-])(?P<b>{n})(?:'s\s|\s+(?=(?:needs?|must|should|has\s+to|ought\s+to)\b))|(?<![\w-])(?P<c>{n})\s+(?={_CODE_THING}\b))", change, re.I)):
        return None
    return m["a"] or m["b"] or m["c"], bool(m["code"])


def plain_change(text: str, names) -> tuple[str, str, bool] | None:
    """The repository, the change in his own words, and whether he called it code: "in shop, make the button green", "remove the fax number from the
    footer, shop repo", "have a coder work on billing: ...". None when the request is anything else, or says more than that."""
    if not names:
        return None
    name = rf"(?P<the>(?:the|my|our)\s+)?(?P<name>{'|'.join(sorted(map(re.escape, names), key=len, reverse=True))})(?P<code>(?:'s)?\s+{_CODE})?"
    dash = r"[\u2013\u2014-]+(?=\s)"
    for form, by_worker in ((rf"in\s+{name}\s*[,:]?\s+{ASK}(?P<change>{_DO}.+?)", False), (rf"{name}\s*(?::|{dash}|,(?=\s))\s*(?P<change>.+?)", False), (rf"(?P<change>{_DO}.+?),?\s+(?:in|on|of|from|to|for|inside|within)\s+{name}{_WHY}", False),
                            (rf"(?P<change>{_DO}.+?)\s*[,\u2013\u2014-]\s*{name}", False), (rf"{name}\s+(?:should|must|needs?\s+to|has\s+to|ought\s+to)\s+(?P<change>.+?)", False),
                            (rf"(?:have|get|send|put|commission|ask|start)\s+{_WORKER}\s+(?:to\s+)?(?:(?:work\s+|working\s+)?on\s+|to\s+|into\s+|at\s+|in\s+|fix\s+|change\s+|update\s+)?{name}\s*(?::|,|{dash}|\bto\b|\band\b)\s*(?P<change>.+?)", True),
                            (rf"(?:i|we)(?:'d|\s+would)?\s+(?:want|need|like)\s+{name}\s+to\s+(?P<change>.+?)", False)):
        if (m := re.fullmatch(rf"{HELLO}(?P<ask>{ASK}){form}{BYE}(?P<q>\??){BYE}", text.strip().replace("\u2019", "'"), re.I | re.S)) is None:
            continue
        change = m["change"].strip() + (m.groupdict().get("why") or "") + ("" if re.match(r"(?:can|could|would|will)\b", m["ask"], re.I) else m["q"])          # "could you ...?" asks for it
        code = by_worker and bool(_A_CODER.search(m[0])) or bool(m["code"]) or bool(_CODE_JOB.search(change))
        orders = re.match(_DO, change, re.I) or re.search(r"\b(?:should|must|needs?\s+to|has\s+to|ought\s+to)\b", change, re.I)
        by_name = bool(re.match(r"\s*[:,\u2013\u2014-]", text.strip()[m.end("code") if m["code"] else m.end("name"):]))
        others = "|".join(re.escape(n) for n in names if n.lower() != m["name"].lower())
        if len(re.findall(r"\w+", change)) < 2 or _NOTHING_SAID.fullmatch(change) or by_name and not code and not orders or m["the"] and not code or others and re.search(rf"(?<![\w-])(?:{others})(?![\w-])", change, re.I):
            return None                                 # "shop: open PRs", "fix it in shop", "the locks on the shop", "move the header from billing to shop"
        return m["name"], change, code
    said = text.strip().replace("\u2019", "'")
    for form in (rf"(?P<worker>{_BY_WORKER})?(?P<change>{_DO}.+?)", r"(?:(?:i|we)(?:'d|\s+would)?\s+(?:want|need|like)\s+)(?P<change>(?:the|an?|our|my)\s+.+?\b(?:set|changed|raised|lowered|moved|renamed|removed|fixed|shown|hidden|made|turned|added|capped|rounded|sorted|replaced)\b.*?)",
                 r"(?P<change>(?:typo|bug|error|mistake|problem|issue)\s+(?:in|on|with)\s+.+?|.+?\b(?:should|must|needs?\s+(?:to|its|the|an?)|has\s+to|have\s+to|ought\s+to)\b.+?)"):
        if not (m := re.fullmatch(rf"{HELLO}{ASK}{form}{_GO}?(?P<q>\??){BYE}", said, re.I | re.S)):
            continue
        change, worker = m["change"].strip(), " ".join(filter(None, (m.groupdict().get("worker"), m["sent"])))
        if form.startswith("(?P<change>(?:typo") and not (m["sent"] or re.search(r"\b(?:fix|correct|change|sort)\s+(?:it|this|that)\b", said, re.I)) or m["q"] and not re.match(rf"{HELLO}(?:can|could|would|will)\b", said, re.I):
            continue                                # "refunds in billing should be negative" tells; it asks for no change
        if (found := _inside(change, names)) and len(re.findall(r"\w+", change)) > 2 and not _NOTHING_SAID.fullmatch(change):
            return found[0], change, bool(_A_CODER.search(worker)) or bool(re.search(r"\bcode\b", worker, re.I)) or found[1] or bool(_CODE_JOB.search(change))
    return None


def restated(text: str, names=()) -> tuple[str, bool] | None:
    """The plain sentence GREG's routes know, for a request one of the forms above matches whole; and whether it may stand without asking him."""
    if note := plain_note(text):
        return f'Make a note that says "{note[0]}".', note[1]
    if found := plain_change(text, names):
        name, change, code = found
        return f"Change {name}{' code' if code else ''}: {change}", True
    return None
