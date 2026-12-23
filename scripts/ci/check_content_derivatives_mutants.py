"""Each guard of the content derivatives (greg/derivatives.py), removed one at a time, must fail a test.

    python scripts/ci/check_content_derivatives_mutants.py

The guards: the approval (a signed decision, an intact organ chain, the item's own digest under that grant, not stale),
the item's form, what supplied wording and a translation must keep, who receives an issue, what the media engine and
the owned site refuse, and what counts as a citation of an owned page. Every mutant is applied to a scratch copy of
the repository. Exit status 1 if any mutant survives or no longer applies.
"""
from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
D, SITE, MEDIA, CLI = "greg/derivatives.py", "foundry/systems/webserver.py", "foundry/systems/media_engine.py", "greg/cli.py"
TESTS = "tests/unit/test_greg_derivatives.py"
MUTANTS = [
    # approval
    (D, "a grant no signed decision stands behind approves", "or not isinstance(output, dict) or request is None:",
     "or not isinstance(output, dict):"),
    (D, "a declined request approves", '.get("answer") == "approve"}', '.get("answer")}'),
    (D, "a broken organ chain approves", 'if organ.get("chain_ok") is not True or not any(', "if not any("),
    (D, "any submitted text approves this one", '"sha256:" + str(a.get("content_sha256")) == digest and a.get', "a.get"),
    (D, "a corrected mission still approves", '        if p["mission_id"] in withdrawn:', "        if False:"),
    (D, "an item changed in memory is derived from",
     'if parse(item["text"].encode()) != {k: v for k, v in item.items() if k != "approval"} or \\\n            stands',
     "if stands"),
    (D, "an item without its approval is derived from", '            stands.get("digest") != item["digest"]:',
     "            False:"),
    (D, "a translation skips the approved text", "    _approved(item)\n    if not isinstance(supplied, dict)",
     "    if not isinstance(supplied, dict)"),
    (D, "a draft swapped after the ask is approved",
     '        if _draft_read_before(journal, p["mission_id"], asked_at.get(request, -1), at) != digest:', "        if False:"),
    (D, "a reading after the ask counts as before it", ' and at[event.event_id] < position:', ":"),
    # the item
    (D, "an uncited claim is accepted", '\\[\\d{1,3}\\]\\s*)+)([.!?]?)")', '\\[\\d{1,3}\\]\\s*)*)([.!?]?)")'),
    (D, "a second sentence hides behind one citation", 'or _SENTENCE_END.search(_ABBREVIATION.sub(" ", text)):', "or False:"),
    (D, "a citation of an unlisted source is accepted", "or not set(cites) <= set(sources):", "or False:"),
    (D, "a source nobody cites is accepted",
     '    if set(sources) != {n for c in claims for n in c["citations"]}:', "    if False:"),
    (D, "a hidden character is accepted", '("Cc", "Cf", "Zl", "Zp", "Cs")', "()"),
    # wording
    (D, "wording may drop a citation", '    if cited and marks != sorted(claim["citations"]):', "    if False:"),
    (D, "wording may drop a hedge or a limit", "    lost = sorted(Counter(w for w in old if w in guarded) - Counter(new))",
     "    lost = []"),
    (D, "a word said twice may be dropped once", "    lost = sorted(Counter(w for w in old if w in guarded) - Counter(new))",
     "    lost = sorted(set(w for w in old if w in guarded) - set(new))"),
    (D, "wording may change a unit", '    if _units(text) != _units(claim["text"]):', "    if False:"),
    (D, "changed lines are not shown", 'for c, u in zip(item["claims"], said) if c["text"] != u["text"]]',
     'for c, u in zip(item["claims"], said) if False]'),
    (D, "the month of May stands in for the hedge", 'in _LETTERS.findall(_MAY_MONTH.sub(" ", re.sub(r"n[\'’]t\\b", " not", text)))]',
     'in _LETTERS.findall(re.sub(r"n[\'’]t\\b", " not", text))]'),
    (D, "wording may change a negation", "    if negations[0] != negations[1]:", "    if False:"),
    (D, "wording may change a figure", '    if _amounts(_digits(text)) != _amounts(_digits(claim["text"])) or \\\n', "    if \\\n"),
    (D, "wording may change a scale", '            _scales_in(text, _SCALES) != _scales_in(claim["text"], _SCALES):',
     "            False:"),
    (D, "a figure's sign is not read", 'out[("-" if sign else "") + ', "out[" ),
    (D, "wording may change a month", '    if _months(text) != _months(claim["text"]):', "    if False:"),
    (D, "wording may drop a name", '        problems.append(f"dropped the names {names}")', "        pass"),
    (D, "wording may widen or strengthen a claim",
     '    problems += [c["detail"] for c in distortions(text, [claim["text"]]) if c["class"] not in ("figure", "negation")]',
     "    pass"),
    (D, "wording may skip a claim", 'or len(wording) != len(item["claims"]):', "or False:"),
    (D, "a post over the limit is accepted", "        if len(post) > limit:", "        if False:"),
    (D, "a page's description may drop a hedge",
     '    elif not any(_restates(claim, description) for claim in item["claims"]):', "    elif False:"),
    # newsletter
    (D, "an unsubscribed address receives the issue", "if a not in stopped or at > stopped[a])", ")"),
    (D, "an unsubscribe at the same instant loses", "or at > stopped[a])", "or at >= stopped[a])"),
    (D, "an address is compared as typed", 'r["address"].strip().lower()\n        if', 'r["address"].strip()\n        if'),
    (D, "an unsubscribe from every list is ignored", 'in (_list_key(list_name), "*"):', "in (_list_key(list_name),):"),
    (D, "an unsubscribe is matched to the list as typed", 'if _list_key(r["list"]) in (_list_key(list_name), "*"):',
     'if r["list"] in (list_name, "*"):'),
    (D, "consent for another list counts", 'if r["list"] == list_name and at <= now:', "if at <= now:"),
    (D, "consent from the future counts", 'if r["list"] == list_name and at <= now:', 'if r["list"] == list_name:'),
    (D, "a malformed address is accepted", 'or not _ADDRESS.fullmatch(r["address"].strip()):', "or False:"),
    (D, "consent without a source counts", '        _clean(r["source_ref"], ', '        print(r["source_ref"], '),
    (D, "an issue without a way out is built", 'raise DerivativeError("every issue carries an https or mailto unsubscribe address")', "pass"),
    # translation
    (D, "a translation may drop a citation",
     '    if marks != sorted(claim["citations"]):\n', "    if False:\n"),
    (D, "a translation may drop a hedge", '                 if sum(w in lang[name].split() for w in new) < len(words)]',
     "                 if False]"),
    (D, "one hedge in a translation stands for two", "for w in new) < len(words)]", "for w in new) < 1]"),
    (D, "a translation may drop a negation", "    if got < wanted or (got and not wanted):", "    if got and not wanted:"),
    (D, "a translation may add a negation", "    if got < wanted or (got and not wanted):", "    if got < wanted:"),
    (D, "a translation may change a scale", '    if _scales_in(source, _SCALES) != _scales_in(text, lang["scales"]):', "    if False:"),
    (D, "a translation may change a month", "    if _months(source) != Counter(", "    if False and _months(source) != Counter("),
    (D, "a translation may change a figure", "    if amounts[0] != amounts[1]:", "    if False:"),
    (D, "a translation may drop a name", '        problems.append(f"names {lost} missing', '        str(f"names {lost} missing'),
    (D, "the glossary may rename a hedge or a month",
     "                guarded & {w.lower() for w in _LETTERS.findall(term)}:", "                False:"),
    (D, "the original passes as its own translation", "    if text.casefold() == source.casefold():", "    if False:"),
    # recorded answers
    (D, "a user part hides the real host", 'return parts.hostname.rstrip(".")',
     'return parts.netloc.split("@")[0].rstrip(".")'),
    (D, "another port is the owned page", "            port not in (None, 80, 443):", "            False:"),
    (D, "any page of the host is the owned page", "return parts.hostname.rstrip(\".\").lower(), unquote(parts.path).rstrip(\"/\") or \"/\"",
     'return parts.hostname.rstrip(".").lower(), "/notes/payment.html"'),
    (D, "a repeated record counts twice", "            repeated += 1\n            continue\n",
     "            repeated += 1\n            key = (*key, n)\n"),
    (D, "two answers for one asking are both kept",
     'if (seen[key]["answer"], seen[key]["citations"]) != (a["answer"], a["citations"]):', "if False:"),
    (D, "an answer from the future counts", "        if at > now:\n", "        if False:\n"),
    (D, "the window is ignored", 'if since is None or r["at"] >= since]', "]"),
    (D, "no answers is a rate", "if group else None,\n                \"first\"", "if group else 0.0,\n                \"first\""),
    (D, "a link in markup is missed", '`“”‘’—、。，；：！？」』》]+", re.I)', ']+", re.I)'),
    (D, "one engine is counted as two", 'engine, question = spelled.setdefault(key[0], engine), spelled.setdefault((key[1],), question)', "pass"),
    # files
    (D, "NaN is read", "parse_constant=constant)", ")"),
    (D, "a repeated key wins silently", "object_pairs_hook=unique, ", ""),
    (D, "a result replaces a file", "    if out and os.path.lexists(out):", "    if False:"),
    (D, "a page is stored before its result has a place", '    if out and not os.path.isdir(os.path.dirname(out) or "."):',
     "    if False:"),
    # the media engine
    (MEDIA, "text the frame cuts off is rendered",
     "            if len(lines) > room or any(font.getlength(line) > w - w // 10 for line in lines):", "            if len(lines) > room:"),
    (MEDIA, "lines below the frame are rendered",
     "            if len(lines) > room or any(", "            if any("),
    (MEDIA, "a scene without a real length is rendered",
     "            if type(seconds) not in (int, float) or not 0 < seconds <= 120 or not lines:", "            if not lines:"),
    (MEDIA, "a script longer than the limit is rendered", "        if total > 180:", "        if False:"),
    (MEDIA, "a title the frame cuts off is rendered",
     "        if font.getlength(f\"{self.canon['mark']} · {brief['title']}\") > w - w // 10:", "        if False:"),
    (MEDIA, "a character the font lacks is rendered", '            if not drawn("".join(lines)):', "            if False:"),
    (MEDIA, "a title character the font lacks is rendered", '        if not drawn(brief["title"]):', "        if False:"),
    # the owned site
    (SITE, "a title is not escaped", '<title>{e(title)}</title>', "<title>{title}</title>"),
    (SITE, "a description is not escaped", 'content="{e(description)}"', 'content="{description}"'),
    (SITE, "text is not escaped", 'f"<p>{e(p)}</p>\\n"', 'f"<p>{p}</p>\\n"'),
    (SITE, "a source is not escaped", 'f"<li>{e(s)}</li>"', 'f"<li>{s}</li>"'),
    (SITE, "a customer's portal page is listed", ' or path.startswith(("/portal/", "/.well-known/")):', ":"),
    (SITE, "any base address is canonical", '        if base.scheme != "https" or not HOST.fullmatch(base.netloc)',
     "        if False and not HOST.fullmatch(base.netloc)"),
    (SITE, "one site has two bases", '        if state.get("base_url", origin) != origin:', "        if False:"),
    (SITE, "a page without a description is published", "or not description.strip() or not paragraphs", "or not paragraphs"),
    (SITE, "a replaced page stays in the sitemap", "        if listed:  ", "        if False:  "),
    # the caller
    (CLI, "greg content is gone", '        elif args.cmd == "content":', '        elif args.cmd == "content-off":'),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, "content-derivatives-mutant-", purge_dirs=("greg", "foundry", "tests")))
