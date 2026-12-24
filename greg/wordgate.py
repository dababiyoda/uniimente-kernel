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

from greg import plainwords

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

POLITE = (r"(?:i )?hope (?:you're|you are|this finds you|all is|all's|everything is|everything's) (?:(?:doing )?(?:well|ok|okay|good|fine|great))|how (?:are (?:you|things)|is it going|'s it going)(?: doing| today)?|how's it going|happy (?:new year|holidays|monday|friday)|merry christmas|thank (?:you|u)(?: (?:so|very) much)?|thanks(?: (?:a lot|a bunch|again|so much|in advance))?|many thanks|much appreciated|(?:i )?appreciate it|real quick(?:ly)?|(?:a )?quick (?:one|question|check|favou?r)(?=\s*(?:[:,.-]|$))|one (?:more )?(?:quick )?thing(?=\s*(?:[:,.-]|$))|do you(?= mind\b)|sorry to (?:bother|bug) you|by any chance|if (?:it's |that's )?(?:possible|ok|okay|alright)|when possible|at (?:the moment|this point)|once more|one more time|(?:hi|hello|hey) there|(?:can|could|would|will) (?:you|u|ya)(?: (?:please|just|quickly))?|(?:good )?(?:morning|afternoon|evening)(?=\s*(?:[.,!]|$))|ta(?=\W*$)|(?:for|to) (?:me|us)|when(?:ever)? you (?:can|get a (?:chance|minute|moment)|have (?:a )?(?:time|chance|minute|moment))|"
          r"if you (?:can|could|would|have time|don't mind)|no (?:rush|hurry)|right (?:now|away)|good (?:morning|afternoon|evening)|as soon as (?:possible|you can)")
ASKING = r"(?:am i|are we) (?:ok|okay|good|fine|safe|alright|all right)(?=\s*$)|(?:i was|i'm|i've been|we were) told(?: that)?|(?:i|we)(?:'d| would) appreciate it|(?:i|we)(?:'d| would) (?:like|love)(?: you)? to (?:know|see|check|verify|confirm|find out|be sure|make sure)(?: (?:if|whether|that))?|(?:(?:i'm|i am|i was|was|we're|just)\s+)*(?:wondering|curious|not (?:quite )?sure|unsure|checking|making sure|double[- ]checking)(?: (?:if|whether|that)\b)?|"
ASKING += r"(?:mind (?:checking|telling me|confirming|seeing|looking|having a look)|do you know|any idea|i wonder|i (?:can't|cannot|don't) (?:tell|remember|know|recall))(?: (?:if|whether)\b)?|(?:i hope|i'm hoping|hoping|hopefully)(?: that)?|(?:have|take|get) a (?:quick )?look(?: (?:at|in))?|(?:(?:i |we )?(?:just )?(?:need|want) )?(?:an? )?(?:quick |simple )?yes or no|true or false|is (?:that|this|it) what (?:you|u) (?:get|see|have|find)|is (?:it|this|that) (?:clean|clear|good|ok|okay|safe|fine)(?=\s*$)|or (?:what|nah|no)(?=\s*$)|(?:is|are) (?:it|that|this|they|he|she) (?:right|correct|true)|(?:right|correct|corect|true|yes)(?=\s*$)|"
ASKING += r"(?:let me know|tell me|tell us|show me|say|check|double[- ]check|confirm|verify|see|find out|know|look)(?: for me)? (?:if|whether|that)|(?:i|we)(?: just)? (?:want|need)(?: you)? to (?:know|see|check|verify|confirm|be sure)(?: (?:if|whether|that))?|make sure(?: that)?|be sure|whether or not|or not"
COMMON = ("a an the this that these it it's its my our is are be been please pls plz kindly thanks thx ty tysm tks cheers hi hey hello greg ok okay and just now currently asap so also yet quickly really actually yo hiya heya howdy hmm oh well btw sorry again "
          "teh adn chekc chcek cehck chek plase pelase plese thnx thnks thansk realy acutally").split()          # the last ones are slips, and no other word
OUGHT = r"(?:must|should|shd|shoud|shoudl|shuold|ought to|has to|have to|needs? to|is supposed to|supposed to|is meant to|meant to) (?:be|have|match|equal|stay|say|read|come (?:out )?(?:as|to|at))"
OWNER = r"(?:the|their|his|her|its|our|my) (?:[\w-]+ )?(?:site|website|page|vendor|publisher|author|developer|maker|project)'s"
SAYS = r"(?:they|it|he|she|(?:the|their|his|her|its) (?:[\w-]+ )?(?:site|website|page|vendor|publisher|author|release notes|readme|email)) (?:say|says|said|list|lists|listed|gives?|gave|publish|publishes|published|post|posts|posted|shows?)(?: (?:me|us))?(?: (?:it's|it is|it should be|that it's|that))?"
WHERE = r"(?:from|on|in) (?:the|their|his|her|its) (?:[\w-]+ )?(?:site|website|page|vendor|publisher|release notes|readme|email)"
RECORD = (r"(?:file|keep|save|leave|write|make) (?:a |the )?(?:verification )?record(?: of (?:it|that))?(?: in (?:the|my) workspace)?(?: if (?:so|it (?:does|is|matches)))?|"
          r"record (?:it|that|the result)(?: if (?:so|it (?:does|is|matches)))?")
BRIEFS = r"(?:brief(?:ing)?|report|update|summary|overview|rundown|status)"
BROKEN = r"(?:checks?|builds?|tests?|ci|prs?|pull requests?|workflows?|pipelines?|jobs?|runs?)"
UNITS = {k: re.compile(rf"(?<![\w'])(?:{v}|{ASKING}|{POLITE})(?:(?<=\s)|(?![\w']))", re.I) for k, v in {
    "check_file": rf"v(?:s|ersus)|hash(?:es|ed|ing)?(?: out)? (?:to|as|at)|com(?:es?|ing) (?:out|up|back) (?:as|to|at|with)|works? out (?:as|to|at)|(?:line|check|add)s? (?:up|out)(?: with)?|agrees?(?: with)?|corresponds?(?: (?:to|with))?|(?:do|does) (?:they|these|those|the two|both|it) (?:match|agree)|the two|a match|"
                  rf"(?:has |have |was |were |is )?(?:been )?(?:tampered with|messed with|fiddled with|corrupted|damaged|altered|modified)(?=[^.;!]*\?|\s*$)|(?:hasn'?t|wasn'?t|isn'?t|(?:has|was|is) not|not)(?: been)? (?:tampered with|messed with|fiddled with|corrupted|damaged|altered|modified)|the (?:right|real|correct|genuine|same|original|official) (?:one|file|thing|version|copy)|in one piece|(?:i|we)(?:'d| would)? (?:need|want|like)(?= (?:(?:my|the|this|our) )?(?:[\w-]+ )?{FILE}[^.;?!]*\b(?:checked|verified|compared|confirmed)\b)|"
                  rf"double[- ]check|validate|i think(?= {FILE})|compare(?=[^.;?!]*\b(?:to|with|against)\b)|(?:i|we)(?:'ve| have)?(?: just)? (?:downloaded|got|grabbed|have)(?= (?:(?:a|the|this) )?(?:[\w-]+ )?{FILE})|{OUGHT}|{SAYS}|{WHERE}|{OWNER}|which says|sha[- ]?(?:256|2)(?:sum)?|same as|they're|(?:(?:i'm|we're|i am) )?expecting|expected(?=\W*{DIGEST})|[\w'-]+(?: [\w'-]+){{0,3}} is at(?= {FILE})|{RECORD}",
    "word_limit": rf"too (?:long|wordy)|would(?= {FILE})|(?:pass|clear|make|meet|beat) (?=(?:the |a |an |my |our )?{LIMIT})|(?:does|did|is|will) it(?=\s*$)|within (?:it|that|this)|for(?= {FILE})|(?:i|we) (?:need|want)(?= {FILE})|at(?= {LIMIT})|on(?= (?:(?:my|the|this|our) )?(?:[\w-]+ )?{FILE})|(?:did|do|have|am|are|will|would|can) (?:i|we)(?: (?:stay|stayed|keep|kept|go|gone|went|manage|managed)(?: to (?:stay|keep))?)?(?= {LIMIT})|(?:sticks?|keeps?) to (?=(?:the |a |my |our )?{LIMIT})|(?:meets?|respects?|obeys?) (?=(?:the |a |my |our )?{LIMIT})|"
                  rf"(?:comes?|coming|clocks?|sits?|sitting|lands?|ends?|weighs?)(?: up| in)?(?: at)?(?= {LIMIT})|(?:within|inside|under|over) (?:the|its|that|this|my|our) (?:word )?(?:limit|cap|count)|double[- ]check|i think(?= {FILE})|(?:in|to)(?= (?:(?:my|the|this|our) )?(?:[\w-]+ )?{FILE})|come to|are there(?= {LIMIT})|overall|{OUGHT}|(?:the )?(?:word count|number of words|length) (?:of|in|for)|in (?:total|all)|(?:short|long) enough|{RECORD}",
    "file_search": rf"(?:(?:my|the|our|his|her) )?(?!(?:nobody|noone|who|what|no|not|never|nothing)\b)[\w'-]+ (?:swears?|reckons?|claims?|insists?|thinks?|says?)(?: that)?(?= {FILE})|(?:for )?(?:the |these |those |this |that |my |our )?exact (?:words?|phrases?|text|wording|sentences?|lines?)|for these(?: (?:two|three|four|\d))?(?: (?:words|phrases|lines|things))?(?=\W)|uses?|used|(?:i'm|i am) (?:after|looking for|searching for|hunting for)|(?:(?:i'm|i am) )?(?:look|looking|after|hunt|hunting|search|searching|checking|scan|scanning)(?: out)?(?: for)?(?= (?:[\w'-]+ ){{0,4}}?['\"\u201c\u2018]?{PHRASE})|(?:(?:search|scan|grep)(?: (?:in|inside|through|over))?|(?:look|go|read|check) (?:in|inside|through|over))(?= (?:(?:my|the|this|our) (?:[\w-]+ )?)?{FILE})|(?:any|some)thing (?:about|on|like)(?= ['\"\u201c\u2018]?{PHRASE})|(?:talks?|speaks?|refers?|alludes?) (?:about|of|to)(?= ['\"\u201c\u2018]?{PHRASE})|ma(?:ke|de) it (?:in|into|onto)|(?:end|ended|slip|slipped|sneak|snuck|crept|show|shows|showed|turn|turns|turned|crop|crops|cropped|pop|pops|popped) (?:up|in|into)|"
                   rf"(?:my|the|our|that|this|an?|any|these|those)\s+(?:[\w'-]+\s+){{0,2}}?(?:line|sentence|clause|section|bit|wording|part|passage|word|phrase|term|name|number|figure|amount|title|heading|slogan|tagline|disclaimer|warning|notice|quote|paragraph|promise|claim|statement|address|date|price|expression)s?(?=\s*:?\s*['\"\u201c\u2018]?{PHRASE})|"
                   rf"word for word|(?:exactly )?(?:as|like) (?:that|this|written)|by (?:mistake|accident)|left(?= (?:in|inside|anywhere)\b)|find(?: me)?(?=[^.;!]*{PHRASE})|all there|any ?more|any longer|double[- ]check|i think(?= {FILE})|ever|look at(?= {FILE})|for(?= ['\"\u201c\u2018]?{PHRASE})|(?:look|search|check) (?:in|inside|through|over)(?= {FILE})|search(?= (?:in |through )?{FILE})|(?:for )?(?:any )?mentions of|at all|(?:the|any) (?:words?|phrases?|text|mention)|{OUGHT}|{RECORD}",
    "note": rf"(?:i|we)(?: just)? (?:need|want)|(?:put down|start) (?=(?:an?|the|my|this) )|called(?=\s*:?\s*['\"\u201c\u2018]?{PHRASE})|(?:note )?to (?:self|myself)|write (?:this |it )?down|jot (?:this |it )?down",
    "brief": rf"cover(?:s|ing)?(?= (?:(?:both|all|just|the|my|our) )*[{REPO}{ALL}])|(?:just |only )?(?:for )?this (?:once|one time|time)|just once|one[- ]time|one[- ]off|(?:gone|going|went) (?:stale|quiet|cold)|(?:(?:nobody|no one|noone)(?:'s| is| has| has been)? (?:touching|touched|working on|looked at|looking at))|(?:old|stale|open|broken|failing|unfinished|half[- ]finished|abandoned|forgotten) (?:stuff|things|work|items|branches|drafts)|"
             rf"(?:catch|bring|fill|run|walk|take) me (?:up(?: to (?:speed|date))?|in|through)(?: (?:on|with))?|(?:write|sum)(?: me)? up|write[- ]?up|from (?:now|today|here) on(?:wards?)?|starting (?:now|today)|(?:look|looks|stands?|sits?)(?=\s*$)|where (?:the |my |our )?(?=[{REPO}]+(?: (?:repo|repository|codebase|code|project))? (?:is|are|stands?|sits?)\b)|(?:i|we)(?:'d| would) (?:like|love)|"
             rf"(?:turn|switch) on(?= (?:the|a|an|my|our)\b)|(?:enable|activate)(?= (?:the|a|an|my|our)\b)|and nothing else|no changes|read[- ]only|(?:don't|do not) (?:change|touch|edit) (?:anything|any of it)(?: (?:in )?there)?|gimme|as well as(?= [{REPO}])|where (?=[{REPO}]+ (?:is|stands)\b)|stands|see (?=(?:(?:any|open|failing|broken|stale|red|the|my|our)\s+)*{BROKEN}\b)|(?:do|did) (?:i|we) have(?= (?:any|open|failing|broken|stale)\b)|(?:don't|do not|never) (?:forget|skip|leave out|miss|omit|ignore)(?: about)?(?: to include)?(?: the)? (?=[{REPO}{ALL}])|not (?:only|just) (?:the )?(?=[{REPO}])|besides (?=[{REPO}]+[^.;?!]*\b(?:too|also|as well)\b)|too|as well|can i (?:get|have|see)|could i (?:get|have|see)|let me know(?= (?:what|which)\b)|for (?=(?:(?:any|open|failing|broken|stale|red|the)\s+)*{BROKEN}\b)|"
             rf"(?:i|we)(?: would|'d)? (?:need|want|like)(?: to see| to know)?|(?:should|do|must) i(?: (?:need|have) to)? (?:look at|know(?: about)?|decide|see)|for me to (?:look at|see|decide|review)|that needs? (?:(?:my|a) )?(?:attention|decision|review)|(?:need|needs|waiting|pending|for) reviews?|"
             rf"waiting (?:on|for) (?:me|us|my review|a review|review|my decision)|(?:do|run|make|write|prepare|put together|get|grab|fetch|draft|set up|start|begin|create|generate|let's (?:have|see|get)|time for)(?: me| us)? (?:an?|the|my|one|our) (?:[\w-]+ )?(?=(?:quick |short |engineering |{DAY}+ )*{BRIEFS}\b)|get (?:me|us)|(?:an?|the|my|our|status|quick|short|daily|morning) update|update (?:me|us)|"
             rf"for (?=[{REPO}{ALL}])|(?:for|of) (?:today|this morning)|this morning|let me (?:have|see|get)|how many (?=(?:(?:open|failing|broken|stale|red)\s+)+{BROKEN}\b|{BROKEN}\s+(?:are|is)\s+(?:open|failing|broken|stale|red|waiting)\b)|(?:does|has|do|have) (?=[{REPO}{ALL}])|(?:have|got) (?=(?:(?:any|open|failing|broken|stale|red)\s+)+{BROKEN}\b)|(?:or|nor) (?=(?:(?:any|open|failing|broken|stale|red|the)\s+)*(?:{BROKEN}|broken|failing)\b)|"
             rf"failed (?={BROKEN}\b)|stale work|pull requests?|state of(?: (?:my|the))?(?: (?:code|codebase|repos?))?|open (?={BROKEN}\b|(?:drafts|issues|branches)\b)|"
             r"what's up with|going on|look (?:at|into|over)|checks? (?:on|over)|need(?:s)? attention|for problems|for issues|last night|overnight|this week|a? ?brief (?:note|report|update) (?:on|about)|that nothing (?:is|has|was)? ?(?=(?:broken|broke|failing|failed|wrong)\b)|"
             rf"daily check(?:-?in)?s?|nightly checks?|i'd appreciate|(?:just )?want(?=\s)|showing|put together|(?:or|nor) (?=[{REPO}]|(?:work|stale|gone|going|anything)\b)|put (?:it|that|this|them|all of (?:it|that)) (?:all )?(?:in|into) (?:an?|one|the) (?=(?:quick |short |engineering )*{BRIEFS}\b)|that's"}.items()}
FRAME = {k: set(COMMON) | set(v.split()) for k, v in {
    "check_file": "verify check confirm match matches matched matching against with to equal equals same identical hash digest checksum fingerprint sum value file download downloaded copy installer archive image package "
                  "good right correct intact genuine safe fine valid real original official published given listed stated expected posted one checked verified compared confirmed look they them does do did has have still here for from in of at as on lists listed says gives shows really actually = sha sha256 sha-256 sha256sum",
    "word_limit": "check confirm verify count counts word words long length total fit fits come comes stay stays does do did has have got contain contains still file document here currently allowed look altogether",
    "file_search": "check confirm verify mention mentions mentioned contain contains contained include includes included say says said word words phrase phrases text string term anywhere somewhere any in inside into of there they them does do did has have had got both all look appear appears appeared exist exists present verbatim "
                   "with still file document should must",
    "note": "note create make take write down remember add leave save keep jot new quick short that says saying which reads reading with text down me",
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
                     r"out|old|older|previous|former|last|differ\w*|different|wrong|already|unless|until|fails?|anything|opposite|doubt|yet|chang\w*|alter\w*|modif\w*|replac\w*|swap\w*|refus\w*|declin\w*|enough|tired|sick|hate|rest|nah|nope|nvm|spare|unsub|a\s+break|pass\s+on|later|miss(?:ed|es)?|lapse|don?t|doesnt|didnt|isnt|arent|wasnt|wont|cant|couldnt|shouldnt|wouldnt|havent|hasnt)\b|\b(?:done|finished|through|fed up)\s+with\b|\b(?:hold|hang|lay)\s+off\b|\bon hold\b|\b(?:can|needs? to|must|should|has to) (?:go|wait)\b|n't\b|!=|\u2260", re.I)
# "Stop the daily check", "check everything except shop": words after which a brief may be the opposite of what he asks
REFUSED = re.compile(r"\b(?:no|not|never|neither|stop\w*|cancel\w*|end|pause|quit|skip\w*|ignor\w*|avoid\w*|exclud\w*|except|besides|without|unsubscribe|forget|drop|instead|rather|(?:turn|switch|shut)\w*\s+(?:\S+\s+){0,3}?(?:off|down))\b|n't\b", re.I)
WRITING = re.compile(r"\b(?:explain\w*|summar\w+|sum|gist|condens\w+|shorten\w*|trim|cut|reply|answer|respond|describe|translate|rewrite|write|draft|points?|tl;?dr|turn|make|get|give|gimme|boil|compress|paraphrase|edit|reduce|bring|outline|compose|"
                     r"version|abstract|retell|tell|proof\w*|rephrase|simplify|pitch|blurb|caption|email|post|tweet)\b", re.I)
APART = r"(?:except(?: for)?|exclud(?:e|es|ed|ing)|drop(?:ping)?|remov(?:e|ing)|omit(?:ting)?|exempt(?:ing)?|cut(?:ting)?|save for|never|without|w/o|not|no(?: need for)?|skip(?:ping)?|ignor(?:e|ing)|leav(?:e|ing) out|instead of|rather than|forget(?: about)?|minus|isn't(?: in)?|bar)"
APART_FROM_ALL = r"(?:but(?: not)?|besides|other than|apart from|aside from)"
ANY_ALL = re.compile(r"\b(?:every\s*thing|(?:all|each|every|any|both)(?: of)?(?: (?:my|the|our|these|those))?(?: (?:\d+|two|three|four|five|other|whole|entire|visible))? (?:repos?|repositor(?:y|ies)|codebases?|projects?)\b|"
                     r"(?:my|the|our)(?: (\d+|two|three|four|five))? (?:repos|repositories|codebases|projects)\b|the (?:rest|others?)\b(?!\s+(?:repo|project|codebase))|(?:all|both)(?: of (?:them|it|these|those))?(?=\s*(?:$|[.,;:?!()]| please\b| but\b| except\b)))", re.I)
NUMBERS = {"two": 2, "three": 3, "four": 4, "five": 5}
EVERY_DAY = re.compile(rf"\b(?:once\s+)?(?:a|per)\s+day\b(?=\s*(?:$|[.,;:?!]|(?:on|of|for|about|covering|please)\b))|\bon\s+a\s+daily\s+basis\b|\bdaily\b(?=\s+from\s+(?:now|today|here)\b)|\b(?:every|each|evry|evrey)\s+(?:single\s+)?(?:morning|day|night)\b|\b(?:daily|nightly)\b(?=\s+(?:engineering\s+|morning\s+|standing\s+)?(?:{BRIEFS}|check)\b|\s*(?:$|[.,;:?!])|\s+(?:on|of|for|about|please)\b)", re.I)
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
                   rf"{_NEXT}(?:(?:open|pass|fail|break|block|clear)\s+(?:the|my|our|all|any|every|those|these)\b|decide\b)|\b(?:one|some|part) of\s+(?={ALL})|\b(?:one|other|another|some|certain|main|first|second|biggest)\s+(?:repos?|repositor(?:y|ies)|projects?|codebases?)\b|(?:^|(?<=[.,;:?!] )|\b(?:i'll|we'll|let's|please|and|but)\s+)pass\s+on\b|\ba\s+break\b|(?:^|(?<=[.,;:?!-] ))pass(?=\s*(?:$|[.;!]))|"
                   rf"(?:^|(?<=[.,;:?!] ))(?:(?:and|but|so|because|since|as)\s+)?{REPO}+(?:'s|\s+(?:is|looks?|was))\s+(?:(?:all|still|now|just)\s+)?(?:fine|ok|okay|good|green|healthy|red|broken|failing)\b(?![^.;!]*\?)(?=\s*(?:$|[.,;!]|so\b|and\b|but\b))|"
                   rf"\b(?:if|when|whenever)\s+[^.;?!]*\b(?:fails?|breaks?)\b|"
                   r"^\W*(?:did|was|were|is|are|has|have|does|do|why|when|where)\s+(?:the|my|our|that|last|today's|yesterday's|this morning's)\s+(?:[\w']+\s+){0,2}brief\w*\b",
          "check_file": rf"\b(?:is|was)\s+(?:it|this|that)\s+(?:really\s+|actually\s+)?from\b|{_NEXT}(?:(?:download|copy|archive|package|image|sum|sign)\b|file\b(?!\s+(?:a |the )?(?:verification )?record)|(?:correct|match)\s+(?={FILE}|it\b|the\b|my\b))",
          "file_search": rf"^\W*(?:(?:please|and|then|just|also)\s+)*have\s+(?=(?:(?:the|my|our)\s+)?(?:[\w-]+\s+)?{FILE})|{_LEAD}(?:include|mention|contain|say|term|text|phrase)\b|\b(?:and|then|to)\s+(?:text|phrase)\b",
          "word_limit": rf"^\W*(?:(?:please|and|then|just|also)\s+)*have\s+(?=(?:(?:the|my|our)\s+)?(?:[\w-]+\s+)?{FILE})|{_NEXT}(?:(?:document|total)\b|file\b(?!\s+(?:a |the )?(?:verification )?record)|fit\s+(?={FILE}|it\b|the\b|my\b))",
          "note": rf"{TAKEN_DOWN}|\b(?:which|what)\s+notes?\b|^\W*(?:my|the|that|this|a)\s+note\s+(?:that\s+)?(?:says|reads|said)\b|\btext\s+(?:me|it|this|that|us)\b"}
FOR_NOW = r"\b(?:this (?:week|month|morning)|(?<!from )(?<!starting )today|tonight|(?:right )?(?<!from )(?<!starting )now)\b"                                                  # beside "every morning"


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
        for m in list(re.finditer(ASTRAY[kind] + (rf"|{FOR_NOW}|\bone(?:[- ](?:time|off))?\s+brief\b|\bonce\b" if DAY in text else r"|\bin the (?:morning|evening|afternoon)\b"), text.replace("\u2019", "'"), re.I)):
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
        for m in list(QUOTED.finditer(text)):
            if next(g for g in m.groups() if g is not None) in _phrases(spec):
                text = _mark(text, m.start(), m.end(), PHRASE)
        between = r"(?:,\s*(?:and\s+)?|\s+and\s+|\s*&\s*" + (r"|,?\s*n?or\s+" if value is False else "") + r")\s*"
        for m in list(re.finditer(rf"{PHRASE}+(?:{between}{PHRASE}+)+", text, re.I)):
            text = _mark(text, m.start(), m.end(), PHRASE)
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
    if kind == "file_search":                           # "all three": as many as he quotes, or it is something else
        many = rf"\b(?:(?:all|these|those|the|my|our)\s+)*({'|'.join(NUMBERS)}|\d)(?:\s+exact)?(?:\s+(?:phrases?|things?|words?|lines?|terms?|items?|names?|bits?|sentences?|of\s+(?:them|these|those)))?\b"
        for m in list(re.finditer(many, text, re.I)):
            text = _mark(text, m.start(), m.end(), ALL if (NUMBERS.get(m[1].lower()) or int(m[1] if m[1].isdigit() else 0)) == len(set(_phrases(spec))) else STRAY)
    if kind == "file_search" and value is False:
        from greg.planner import NEGATED_VERB
        for m in [*NEGATED_VERB.finditer(text), *plainwords.SAYS_NOT.finditer(text)]:
            text = _mark(text, m.start(), m.end(), NEVER)
    if kind == "check_file":
        for m in list(re.finditer(r"\b[0-9a-fA-F]{64}\b", text)):
            text = _mark(text, m.start(), m.end(), DIGEST) if m[0].lower() == str(value).lower() else text
        for m in list(re.finditer(r"\b(?:sha\d*sums?|checksums?)(?:\.txt)?\b(?=\s*(?:$|[.,;?!]|file))", text, re.I)):
            text = _mark(text, m.start(), m.end(), SUMS)
    if kind == "word_limit":
        for start, end, most in plainwords.limits(text):
            if most == value:
                said = " ".join(text[start:end].split())
                known.setdefault("limit", said if A_LIMIT.fullmatch(said) else f"at most {value} words")
                text = _mark(text, start, end, LIMIT)
    for a, b in _pieces(text):
        if m := re.search(ASTRAY[kind], text[a:b], re.I):
            text = _mark(text, a + m.start(), a + m.end(), STRAY)
    return text, known


def _unknown(piece: str, kind: str) -> list[tuple[int, int]]:
    """Where in this piece of his marked words stands something nobody accounts for."""
    def blank(m):
        return " " * len(m[0])

    def noun(m):                                        # "my cover letter ~/x.txt", never "the intro of ~/x.txt" or "the client signed ~/x.txt"
        words = m[1].lower().split()
        return m[0] if {*re.findall(r"[a-z']+", m[1].lower())} & CLOSED or len(words) > 1 and re.fullmatch(PAST, words[-1]) else blank(m)
    if kind in ("check_file", "word_limit", "file_search"):
        piece = re.sub(rf"\b(?:my|the|our|this|that|his|her|their|its|an?)\s+({NOUNS})(?:is\s+)?(?:at\s+)?(?=['\"\u201c\u2018]?{FILE})", noun, piece, flags=re.I)
    piece = re.sub(rf"(?<=[{MARKS}])'s\b", blank, UNITS[kind].sub(blank, piece))
    return [m.span() for m in WORD.finditer(piece) if m[0][0] == STRAY or m[0].lower().removesuffix("'s") not in FRAME[kind] and m[0].lower() not in FRAME[kind]]


# "The daily brief on shop is broken", "what's wrong with the brief", "how's the daily brief doing": about a brief, not a request for one
A_BRIEF = rf"(?:(?:the|my|our|that|this|an?|today's|yesterday's|last)\s+)*(?:(?:quick|short|daily|nightly|morning|engineering|status|standing|full|[{DAY}{STRAY}]+)\s+)*"
A_TOPIC = rf"(?:\s+(?:on|about|for|of|over|across|covering)\s+(?:(?:my|the|our)\s+)*[{REPO}{ALL}]+(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s*&\s*)[{REPO}{ALL}]+)*)?"
ABOUT_A_BRIEF = re.compile(rf"^\W*(?:(?:and|but|so|hey|hi|greg|ok|okay|also|hmm?|oh)\W+)*(?:{A_BRIEF}brief(?:ing)?|(?:the|my|our|that|this)\s+(?:[\w-]+\s+|[{DAY}{STRAY}]+\s+)?(?:report|update|summary)){A_TOPIC}\s+(?:(?:is|are|was|were|did|does|had|has|still|just|broke|broken|breaks?|wrong|fail\w*|pass\w*|fine|ok|okay|good|healthy|doing|going|looks?|looking|needs?|stuck|blocked|green|red|not|never)\b|isn't|wasn't|didn't)|"
                           rf"^(?:(?!\b(?:give|send|get|want|need|like|show|make|do|have|run|write|prepare|in|as|brief)\b)[^{DAY}{STRAY}])*\b(?:what|how|who|where|why|when|which)(?:'s|s)?\b(?:(?!\b(?:give|send|get|want|need|show|make|have|run|write|prepare)\b).)*\b(?:the|my|our|that|this|an?|[{DAY}{STRAY}]+)\s+(?:[\w-]+\s+|[{DAY}{STRAY}]+\s+)*?brief(?:ing)?\b", re.I)
# The words before a brief that only name it: with anything left over, he may be saying something about the one he has
ASKS_FOR = r"\b(?:give|send|show|get|gimme|want|need|like|have|see|do|run|start|begin|prepare|write|resume|restart|brief)\b"
THE_ONE_HE_HAS = re.compile(rf"^(?:(?!{ASKS_FOR}).)*\b(?:the|my|our|that|this|today's|yesterday's)\s+(?:[\w-]+\s+|[{DAY}{STRAY}]+\s+)?brief(?:ing)?\b|^\W*(?:(?:and|but|so|hey|hi|greg|ok|okay|also)\W+)*(?:why|where|when|who|did|do|does|is|are|was|were|has|have|should|would)(?:'s)?\b.*\bbrief(?:ing)?\b", re.I)
THE_BRIEF = re.compile(rf"^\W*(?:(?:and|but|so|hey|hi|greg|ok|okay|also)\W+)*(?:the|my|our|that|this)\s+(?:(?:quick|short|daily|nightly|morning|engineering|status|standing|full|[{DAY}{STRAY}]+)\s+)*(?:brief(?:ing)?|report|update|summary)\b", re.I)


def left_out(text: str, visible: dict) -> list:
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
    apart = [n for n in left_out(text, visible or {n: "" for n in chosen}) if n not in there]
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
    about = any(THE_BRIEF.match(marked[a:b]) or ABOUT_A_BRIEF.search(marked[a:b]) for a, b, _ in left)          # "the daily brief on shop can go"
    after = [x for x in left if asked and x[1] > asked[0][0]]
    known["doubtful"] = bool(not apart and AGAINST.search(_bearing(text, marked, after, "brief").replace("\u2019", "'")))
    if not offer or any(THE_ONE_HE_HAS.match(marked[a:b]) for a, b, _ in left) or not apart and (about or not asked and AGAINST.search(_bearing(text, marked, left, "brief").replace("\u2019", "'"))):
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


STOPPED = "GREG stopped before making this a mission: "          # how every question begins that words of his raised (greg/planner.py keeps it when he taught the wording)


def second_look(text: str, proposal: dict, visible: dict | None = None, *, plainly: bool = False) -> dict:
    """A keyword route's mission, let through or turned into a question; ``visible`` are the repositories GREG can see, with their GitHub names.
    ``plainly``: the route knew it only by ordinary words (plainwords), so a reading that leaves something out is shown and never one tap away."""
    kind, spec = KINDS.get(proposal.get("origin")), proposal.get("spec")
    if proposal["status"] == "PROPOSED" and spec and proposal.get("origin") in OTHERS:
        return _called(text, proposal)
    if kind is None or proposal["status"] != "PROPOSED" or not spec:
        return proposal
    his, text = text, text.replace("\u2019", "'").replace("\u2018", "'") if kind != "file_search" else text
    try:
        marked, known = _marked(text, kind, spec, visible or {})
        plain, left, story = [], [], []
        for a, b in _pieces(marked):
            spots = _unknown(marked[a:b].replace("\u2019", "'"), kind)
            if kind == "brief" and not spots and ABOUT_A_BRIEF.search(marked[a:b]):
                spots = _spans(marked[a:b])             # about a brief: read, and still not a request for one
            if not spots:
                plain.append((a, b))
            elif not re.search(f"[{MARKS}]", marked[a:b]) and STORY.match(marked[a:b].strip()) and not NOT_A_STORY.search(A_LINK.sub(" ", marked[a:b + 1])):
                story.append(" ".join(his[a:b].split()))
            else:
                left.append((a, b, spots))
        doubt, reading = _judged(his, marked, known, kind, spec, visible or {}, plain, left)
        reading = "" if reading and _against_it(his, marked, kind, left) else reading
        beside = bool(reading) and (plainly or known.get("doubtful", False) or _set_apart(marked, left, kind, plain) or _another_time(his, marked, left))
    except (ValueError, KeyError, TypeError, IndexError, StopIteration, RecursionError) as exc:      # what it cannot check, it does not start
        doubt, reading, beside = f"it could not check what this would leave out of your words ({type(exc).__name__})", "", False
    if not doubt:
        notes = ["repeats every day until you end it or its mandate expires"] if spec["closure"]["kind"] != "bounded" else []
        notes += ["not part of this mission, from your words: " + ", ".join(f'"{x[:160]}"' for x in story[:8])] if story else []
        return {**proposal, "notes": [*proposal.get("notes", []), *notes]} if notes else proposal
    asked = {"status": "NEEDS_INPUT", "origin": proposal["origin"], "questions": [f"{STOPPED}{doubt}" + ("" if doubt[-1] in ".?" else ".") + (
        f" GREG's reading: {reading} What is not in it will not be done. If it is what you mean, send it as it stands; if not, correct it and send that." if reading else
        "" if "send: " in doubt or doubt.endswith("to cover") else " Say it in other words.")]}
    return {**asked, "reading": reading} if reading and not beside else asked


# "When it has finished, see if ...", "every Monday at 7": doing it now is not what he asks
ANOTHER_TIME = re.compile(r"\b(?:when(?:ever)?|once|after|until|till|as soon as)\b(?! (?:you|u)\b)|\b(?:later|(?<!by )(?<!before )(?:tomorrow|tonight|noon|midnight)|weekly|monthly|hourly|(?:mon|tues|wednes|thurs|fri|satur|sun)days?|next (?:week|month|time)|(?:every|each) \w+|(?<!by )(?<!before )at \d{1,2}(?::\d\d)?\s?(?:am|pm)?|in (?:an?|\d+|a few|a couple of) (?:hours?|minutes?|mins?|days?|weeks?)|remind\w*)\b", re.I)
# "but only once I have finished it", "the payments work has to be merged first"
NOT_YET = re.compile(r"\W*(?:but|and|only|just|so|not)\W+(?:(?:only|just|not)\W+)*(?:when(?:ever)?|once|after|as soon as|until|till|if|unless)\b(?!\s+(?:you|u)\b)|.*(?<!what )(?<!which )\b(?:has|have|needs?|got)\s+to\s+(?:[\w']+\s+){1,5}first\W*$", re.I | re.S)


def _another_time(text: str, marked: str, left: list) -> bool:
    """Whether what is left over puts the job off: a time beside what was used, or "when it is done, ..." before it. A story's times do not."""
    return any(NOT_YET.match(text[a:b]) or (
        any(m.start() < y and x < m.end() for m in ANOTHER_TIME.finditer(text[a:b]) for x, y in spots) if re.search(f"[{MARKS[:-1]}]", marked[a:b]) else
        marked[b:b + 1] == "," and re.match(r"\W*(?:when(?:ever)?|once|after|as soon as|until|if|unless)\b", text[a:b], re.I)) for a, b, spots in left)


def _set_apart(marked: str, left: list, kind: str, plain: list) -> bool:
    """Whether something said after what he asks may take the whole request back: a few words by themselves ("stop", "not yet", "wrong chat"), or a question
    about something else ("What does that mean?"). Then the sentence is shown and never put one tap away. "I'm in a hurry" takes nothing back, and nor
    does "good or bad?" after a file to check."""
    how = r"how(?!\s+(?:many|close|long|far)\b)" if kind == "word_limit" else "how"          # "how close is it to 500 words?" is answered by counting
    if kind != "brief" and any(re.search(f"[{MARKS[:-1]}]", marked[a:b]) and not marked[:a].rstrip().endswith(",") and re.match(
            rf"\W*(?:(?:so|and|but|ok|okay|hey|hi|hello|greg|please|also)\W+)*(?:{how}|why|who|when|where|which|what(?!\s+about))\b", marked[a:b], re.I) for a, b, _ in left):
        return True                                     # "how long would it take you to check ...", "what does it prove if ...": asked about, not asked for
    if kind == "word_limit" and any(LIMIT in marked[a:b] and FILE not in marked[a:b] and re.search(r"\byours?\b", marked[a:b], re.I) for a, b, _ in left):
        return True                                     # "keep your replies under 50 words. That one about FILE was long": a limit on something else
    asked = [a for a, b in _pieces(marked) if re.search(f"[{MARKS[:-1]}]", marked[a:b])] or [a for a, b in plain if re.search(rf"\b(?:{BRIEFS}|check|notes?|{BROKEN}|attention)\b", marked[a:b], re.I)] or [-1]
    for a, b, _ in left:
        piece = marked[a:b].replace("\u2019", "'")
        if a <= asked[0] or re.search(f"[{MARKS[:-1]}]", piece):
            continue
        if len(WORD.findall(piece)) <= 4 and (kind in ("brief", "note") and not re.match(r"\W*(?:i|i'm|we|we're|my|our|he|she|they|the)\b", piece, re.I) or AGAINST.search(piece) or CALLED_BACK.fullmatch(piece) or HANDED_OFF.fullmatch(piece)):
            return True
        if kind != "brief" and re.match(rf"\W*(?:(?:so|and|but|ok|okay)\W+)*(?:what|why|how|explain{'' if marked[:a].rstrip().endswith(',') else '|who|where|which'})\b", piece, re.I):          # ", who is 78," asks nothing
            return True
    return False


def _judged(text: str, marked: str, known: dict, kind: str, spec: dict, visible: dict, plain: list, left: list) -> tuple[str, str]:
    """What stops it, and what he can send back instead; two empty strings when nothing does."""
    if kind == "brief":
        return _brief(text, marked, known, spec, visible, plain, left)
    checks = spec["success_checks"]
    if kind == "check_file" and SUM_FILE.search(checks[0]["sensor"].get("params", {}).get("path", "")):
        return "it would hold the list of checksums itself against that value; name the file the value belongs to", ""
    if kind == "file_search" and len(re.findall(f"{PHRASE}+", marked)) > len({str(c["predicate"].get("value")) for c in checks}) and not left:          # "it says "rent". It should be "fee""
        left = [(a, b, _spans(marked[a:b])) for a, b in plain if PHRASE in marked[a:b]]
    if kind == "file_search" and checks[0]["predicate"].get("value") and len(_phrases(spec)) > 1 and re.search(r"\b(?:any|one|some|either|which)\s+(?:one\s+)?of\b|\beither\b", marked, re.I):
        first = next(iter(_phrases(spec)))
        return f"it can say whether every phrase is there, or none is, not whether one of them is; ask for one at a time, for example send: Confirm {known.get('path', '')} mentions \"{first}\".", ""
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
                        r"components?|layouts?|icons?|modals?|popups?|dropdowns?|tooltips?|notifications?|email (?:template|link)s?|carts?|currency|timezones?|installs?|env|headers?|menus?|logos?|colou?rs?|fonts?|banners?|navbar|sidebar|homepage|screens?|titles?|search|exports?|mobile)\b", re.I)
# After the change itself: he takes it back, puts it off, or gives it to someone. Software is never told these things.
_WHO = r"(?:i|we|he|she|they|(?!(?:it|this|that|the|which|what|when|if|and|or|but|then|so|please|just|users?|customers?|everyone|nobody)\b)[a-z][\w-]+)"
_SO = r"(?:(?:and|but|so|or|oh|oops|actually|ok|okay|hm+|well|please|pls|just|sorry)[\s,]+)*"
CALLED_BACK = re.compile(rf"\s*{_SO}(?:(?:on second thoughts?[\s,]*)?(?:on second thoughts?|no|nope|nah|nvm|never ?mind|not (?:yet|now|today)|no need|no thanks|wait|stop|cancel|hold(?: on| off| it)?|on hold|skip|scrap|scratch|undo|ignore|forget|drop|kill|leave|abort)"
                         r"(?:\s+(?:that|it|this|them|about (?:it|that)|i asked|alone|as (?:it|they) (?:is|are)|for now|then|please|the (?:code|request|whole thing)))*|"
                         r"(?:don't|do not|dont)(?:\s+(?:start|begin|do|change|touch|edit|bother|run)\s+(?:it|this|that|them|anything(?! else| in\b| on\b| about\b| outside\b)|a thing|any (?:of (?:it|that|this)|code)|the code|yet|now|for now|until)\b.*|\s+(?:start|begin|bother))?|"
                         r"(?:(?:it's|that's|it is|that is)\s+)?(?:already\s+)?(?:fixed|done|solved|working|handled)(?: now)?|(?:it|that) works(?: now)?|just (?:tell|show|list|explain)\b.*)\s*", re.I)
HANDED_OFF = re.compile(rf"\s*{_SO}(?:wrong (?:chat|repo|one|thread|window|person|project|tab)|(?:just |only )?(?:an? )?(?:idea|thought|plan|question|joke|draft)(?: only| for now)?|(?:just |only )?(?:tell|show|give) me\b.*|(?:let's|lets|let us) (?:talk|wait|discuss|hold|see|not|think|plan)\b.*|"
                        rf"(?:check|talk|ask|confirm|speak|clear it)\b.*\bfirst\b.*|(?:it|that|this) can wait\b.*|{_WHO}(?:'s|'ll|'m|'re|\s+(?:is|are|am|will|can))\s+(?:(?:already|just)\s+)?(?:on (?:it|this)|(?:do|doing|handle|handling|fix|fixing|take|taking)\s+(?:it|this|that|care)\b.*)|"
                        rf"{_WHO}(?:'s|'ve)?\s+(?:got|has|have)\s+(?:it|this)(?:\s+\w+)?)\s*", re.I)
# A short sentence after the change that goes on describing it: it starts with the thing, a place, a condition, or what to do to it
DESCRIBES = re.compile(r"\s*(?:(?:and|also|but|then|so|please|just)\s+)*(?:it|its|it's|they|they're|this|that|there|there's|the|an?|all|each|every|some|users?|customers?|people|everyone|nobody|nothing|when|whenever|if|on|in|at|for|from|with|after|before|same|only|should|must|see|use|make|add|keep|move|remove|"
                       r"put|set|show|hide|try|test|return|replace|rename|write|handle|update|change|check|ensure|expected|actual|steps?|error|no|not|never|don't|do not|thanks|thank|thx|please|ty|cheers|asap|urgent|important)\b", re.I)
DONE = re.compile(r"\b(?:already (?:fix\w*|done|did|work\w*|handl\w*)|is (?:already )?(?:fixing|handling)|(?:i|we|he|she|they|[A-Z]\w+) (?:have |has |just )?(?:fixed|solved|repaired|finished|handled))\b")
# What a coding worker, which changes a copy of one repository now, does not do: other people, other places, other times, money
_DAY = r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day|tomorrow|tonight|noon|midnight|lunch|christmas|eod|eow|(?:the )?end of (?:the )?(?:day|week|month)|next (?:week|month)|\d{1,2}(?::\d\d)?\s?(?:am|pm)?)"
_END = r"(?=\s*(?:please|pls|thanks|thx)?\s*(?:$|[.;!,]))"
_AND = r"(?:[.;!,]\s*|\s(?:and|then|but|&|\+)\s+|\s-\s+)(?:(?:and|then|but|also|please|so|just|while (?:you're|you are) at it,?)\s+)*"
_IN_CODE = r"(?:them|it|users?|customers?|visitors?|buyers?|people|the|an?|that|this|which|whether|if|what|when|how|why|errors?|messages?)\b"
BESIDES = re.compile(rf"{_AND}((?:(?:tell|let|ask|show|send|remind|brief|give)\s+(?:me|us|my|our|(?!{_IN_CODE})[a-z][\w-]*)|(?:e-?mail|message|notify|call|phone|text|ping|slack|dm)\s+(?:me|us|my|our|(?!{_IN_CODE})[a-z][\w-]*|the\s+(?:clients?|team|boss|plumber|office|landlord|vendor)))\b"
                     r"|(?:re)?(?:deploy|ship|release|publish|push|merge)(?:\s+(?:it|them|this|that|everything|live|(?:it )?to (?:production|prod|main|live|staging|the (?:server|store|site))|the (?:change|fix|result|branch|pr)s?)\b|\s*(?=$|[.;!,]))|go live\b|(?:put|get|make|push|take|set)\s+(?:it|this|that|them|everything)\s+(?:all\s+)?live\b|restart\b|refund\b|roll (?:it|this|that|them) out\b|(?:ship|release) (?:to|v?\d)|(?:book|schedule) (?:a|the|an?)\b|invoice\s+(?!pages?\b|pdfs?\b|totals?\b)[a-z]"
                     r"|(?:order|buy|pay)\s+(?:\d|some|more|the|a|for)\b|(?:delete|cancel|shut down|turn off) the old\b|cancel (?:the|my|our) (?!button|link|page|icon|dialog|flow|form|modal)\w+|spend\s+(?:no|at|up|less|under|max)\b|(?:(?:i|we)\s+)?(?:don'?t|do\s+not|never|won'?t|can'?t)\s+(?:(?:want|like)\s+(?:(?:you|it|this)\s+)?to\s+)?(?:spend|go\s+over|take)\b|take\s+(?:no|at)\b|max(?:imum)?\s+\$?\d|(?:under|at most|no more than)\s+(?:\$\d|\d+\s+(?:dollars|bucks|hours?|minutes?))|do the same\b|(?:the )?same (?:in|for|on|to)\b|only\s+(?:if|when|after|once)\b)[^.;!]*"
                     rf"|\s((?:by|before|until)\s+(?:{_DAY})(?:\s+(?:morning|night|afternoon|evening|latest|at the latest|at\s+\S+|or\b[^.;!,]*))?{_END}|(?<!\bfail )(?<!\bfails )(?<!\bcrash )(?<!\bcrashes )(?<!\bruns )(?<!\bbreaks )(?:on|after)\s+(?:the (?:demo|meeting|call|launch|release)|(?:mon|tues|wednes|thurs|fri|satur|sun)day){_END}"
                     rf"|(?<!\bdue )(?<!\bfor )(?<!\bis )(?<!\bare )(?:tomorrow|tonight)(?:\s+(?:morning|night|afternoon|evening|at\s+\S+))?{_END}|(?:next (?:week|month)|this (?:weekend|week|afternoon|evening)|later(?: today| this week| on)?|(?<!expire )(?<!expires )(?<!out )in (?:an?|\d+|a few|a couple of) (?:hours?|minutes?|days?|weeks?)|(?<!runs )(?<!run )(?<!sends )(?<!sent )every (?:night|day|morning|week|hour)){_END}"
                     r"|(?:as soon as|once|after|when|if|unless|until)\s+(?:(?:the|my|our|his|her)\s+)?[\w']+\s+(?:approves?|agrees?|says (?:so|yes|ok)|signs? (?:it )?off|is (?:done|happy|ok|okay|fine|back)|gives? (?:(?:me|us|you|it) )?(?:the|a|his|her|their)|confirms?|gets? back|has (?:approved|agreed|signed))\b[^.;!]*|if\s+(?:it's|it is)\s+(?:still|really|not)\b[^.;!]*)", re.I)
# "why is the login page slow", "does it retry": asked; "when a file is missing it crashes", "should not crash": told
A_QUESTION = re.compile(r"\s*(?:(?:how|what|why|where|who|which|when)\s+(?:(?:[\w'-]+\s+){0,3}?(?:is|are|does|do|did|can|could|should|would|will|was|were)\s+(?:it|this|that|there|the|we|i|you|they|my|our|an?|any)\b|(?:is|are|does|do|did|can|could|should|would|will|was|were|happens|to)\b)|"
                        r"how (?:come|many|much|long|often)\b|(?:is|are|does|did|can|could|should|would)\s+(?:it|this|that|there|the|we|i|you|they|my|our|an?|any)\b)", re.I)


A_DESK = re.compile(r"\b(?:Mr|Mrs|Ms|Dr)\b\.?|\b(?!(?:I|It|The|This|That|When|If|Users?|Customers?)\b)[A-Z][a-z]+(?:'s)?\s+(?:wants?|needs?|asked|asks|says|said|was|called|paid|owes)\b")
IN_QUOTES = re.compile(r"\s*[\"\u201c]([^\"\u201c\u201d]*[^\W_][^\"\u201c\u201d]*)[\"\u201d]\s*[.!]?\s*")          # "Change shop code: "...": every word is the change


def code_question(text: str, name: str, objective: str, named_as_code: bool, others) -> dict | None:
    """Why "Fix NAME: ..." should not send a coding worker yet; None when it may be proposed. His whole objective goes to the worker, and a change he
    puts in quotes is taken as written. What can be wrong is that he means no work, no code, another time, or something beside the change; what he can
    send back is always his own words, whole."""
    if IN_QUOTES.fullmatch(objective):
        return None
    plainly = QUOTED.sub(" ", objective.replace("\u2019", "'"))
    inner = re.sub("[\u201c\u201d\"]", "'", objective.strip())
    whole = f'Change {name} code: "{inner}"'

    def ask(why, offer=""):
        return {"status": "NEEDS_INPUT", "origin": "template:code-change", "questions": [why], **({"reading": offer} if offer else {})}
    if len(WORD.findall(objective)) < 2 and re.fullmatch(r"\W*(?:nothing|it|this|that|them|everything|anything|something|stuff|things?|bugs?|later|soon|tbd|todo)?\W*", objective, re.I):
        return ask(f"What should change in {name}? Say the change after the colon.")
    pieces = [(plainly[a:b], plainly[:a].rstrip()[-1:]) for a, b in _pieces(plainly)]
    if stop := next((t.strip() for t, _ in pieces if CALLED_BACK.fullmatch(t)), "") or next((t.strip() for t, _ in pieces[1:] if HANDED_OFF.fullmatch(t)), "") or next((t.strip() for t, before in pieces[1:] if before in tuple(".;!?") and len(WORD.findall(t)) <= 5 and not DESCRIBES.match(t) and not CODE_WORDS.search(t)), ""):
        return ask(f"You also said \"{stop}\". This would send a coding worker to change {name}, now. If those words belong to the change, put it all in quotes and send: {whole}")
    if plainly.rstrip().endswith("?") or A_QUESTION.match(plainly) and "." not in plainly:
        return ask(f"That reads as a question, and this would send a coding worker to change {name}. Say the change you want, or ask for an engineering brief on it.")
    if second := next((o for o in others if o.lower() != name.lower() and re.search(rf"\b(?:improve|change|fix|modify|update|extend)\s+(?:the\s+)?{re.escape(o)}\b[^.;?!]{{0,20}}:|\b(?:and|plus|also(?: in)?|same (?:in|for|on|to))\s+(?:the\s+)?{re.escape(o)}(?:\s+(?:too|also|as well))?\s*(?:$|[.,;!])", plainly, re.I)), ""):
        return ask(f"You named two repositories, {name} and {second}. A coding worker changes one at a time: ask for each by itself. If it is one change in {name}, put it in quotes and send: {whole}")
    if DONE.search(plainly):
        return ask(f"That reads as something already done, and this would send a coding worker to change {name}. Say the change you still want.")
    if beside := [next(g for g in m.groups() if g) for m in BESIDES.finditer(plainly) if not (re.match(r"\s*(?:when|if|whenever)\b", plainly, re.I) and re.match(r"(?:tell|show|send|ask|notify|give|cancel)\b", next(g for g in m.groups() if g), re.I))]:
        return ask(f"A coding worker changes a copy of {name}, now, and does nothing else. It would do nothing about " + ", ".join(f'"{" ".join(b.split())}"' for b in beside[:4]) + ". Send the change without that; "
                   f"or, if it is part of the change, put it all in quotes and send: {whole}")
    fixing = re.match(r"\s*fix\b", text, re.I)
    if not named_as_code and re.fullmatch(r"[a-z]+", name) and name not in ("greg", "uniimente", "kernel") and not CODE_WORDS.search(objective) and (not fixing or A_DESK.search(objective)):
        return ask(f"Do you mean the code of {name}? Nothing in the rest says so, and this would send a coding worker to change it. If you do, send: {whole}", whole)
    return None


# -- the other keyword routes ---------------------------------------------------------------------------------------------------

# A tool call and the first mission are recognized by a name or a phrase too. What only reads runs with the words it did not use named beside it, unless one of
# them turns the request round; what changes something runs only when every word is accounted for.
REFUSES = re.compile(r"\b(?:no|not|never|nothing|none|stop\w*|cancel\w*|end|pause|quit|skip|ignore|avoid|without|except|unless|until|instead|forget|scrap|scratch|drop|kill|undo|hold|wait|later|tomorrow|tonight|yet|nvm|if|when|once|broken|wrong)\b|n't\b|\bnever ?mind\b", re.I)
A_CALL = set("""use using run call ask have get do make with via through on in into to of at as for from by and then that which who show shows shown see check verify confirm page board list file folder document line lines entry item text words note record name called titled
    server service mcp tool tools new it's there here open under put write append add create save store insert update what time current today me us my your his her their one""".split())
ENDS_IT = {"delete", "remove", "rename", "move", "commit", "post", "send", "replace", "edit"}
OTHERS = {"template:mcp-tool": False, "template:mcp-act": True, "template:mcp-remote-act": True, "template:first-mission": False}          # whether it changes something


def _called(text: str, proposal: dict) -> dict:
    """A tool call or the first mission, let through with what it did not use, or turned into a question."""
    origin, spec = proposal["origin"], proposal["spec"]
    params = {} if origin == "template:first-mission" else (spec["strategies"] or [spec["success_checks"][0]["sensor"]])[0]["params"]
    named = {w for part in (params.get("server", ""), params.get("tool", "")) for w in re.findall(r"[a-z0-9]+", str(part).lower())}
    said = re.sub(r"\b(?:UTC|[A-Z]\w+/\w+(?:/\w+)?)\b", " ", A_FILE.sub(" ", A_LINK.sub(" ", QUOTED.sub(" ", text.replace("\u2019", "'")))))
    if origin == "template:first-mission":
        from greg import templates
        said = re.sub(r"\beffort budget(?: of)? \d+(?: units?)?\b", " ", templates.FIRST_MISSION_WORDS.sub(" ", said), flags=re.I)
    known = {*COMMON, *A_CALL, *named, *(w + "s" for w in named), *(w.removesuffix("s") for w in named)} | (ENDS_IT & named) - {"not"}
    left = [m[0] for m in WORD.finditer(UNITS["check_file"].sub(" ", said)) if m[0].lower().removesuffix("'s") not in known and m[0].lower() not in known or m[0].lower() in ENDS_IT - named]
    if not left:
        return proposal
    listed = ", ".join(f'"{w}"' for w in dict.fromkeys(left[:8])) + (f" and {len(left) - 8} more" if len(left) > 8 else "")
    if OTHERS[origin] or REFUSES.search(said):
        what = "start the first mission" if origin == "template:first-mission" else f"call {params.get('server')}'s {params.get('tool')}" + (f" with {params['arguments']}" if params.get("arguments") else "")
        return {"status": "NEEDS_INPUT", "origin": origin, "questions": [f"{STOPPED}it would {what}, and nothing it does accounts for {listed}. Say only what it should do."]}
    return {**proposal, "notes": [*proposal.get("notes", []), f"not used, from your words: {listed}"]}
