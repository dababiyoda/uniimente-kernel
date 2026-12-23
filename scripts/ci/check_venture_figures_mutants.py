"""Each venture-figure safeguard must fail a behavioral test when removed (scratch copy; live source never mutated).

The safeguards: market evidence counts only while it is complete, dated, fresh, cited and held by its source; a
positioning falls with the evidence it cites; the venture memo, the business genome, the Foundry compilers and an
outgoing offer read that;
the cash projection and the cohorts state only what dated, readable evidence supports, per currency."""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile
ROOT=Path(__file__).resolve().parents[2]
EVIDENCE='tests/unit/test_market_evidence.py'
FIGURES='tests/unit/test_greg_venture_figures.py'
BUSINESS='tests/unit/test_business.py'
FOUNDRY='tests/unit/test_foundry_systems.py'
K='business/market.py'
F='greg/venture_figures.py'
BL='greg/business_loop.py'
G='business/genome.py'
L='business/commercial_loop.py'
V='greg/ventures.py'
C='foundry/systems/compiler.py'
BC='foundry/systems/business_compiler.py'
B='greg/body.py'
T='greg/templates.py'
MUTANTS=[
    # business/market.py
    ('an amount is a string, never a float or bool',K,EVIDENCE,
     '    if not isinstance(value, str):\n        raise MarketError(f"{what} is a decimal','    if False:\n        raise MarketError(f"{what} is a decimal'),
    ('an amount is exact to the cent and finite',K,EVIDENCE,
     r're.fullmatch(r"-?\d{1,15}(\.\d{1,2})?", value, re.ASCII)','value'),
    ('a date is an ISO calendar date',K,EVIDENCE,r're.fullmatch(r"\d{4}-\d{2}-\d{2}", value, re.ASCII)','value'),
    ('untrusted text cannot close its code span',K,EVIDENCE,'.replace("`", "\'")',''),
    ('untrusted text stays on one line without hidden characters',K,EVIDENCE,'c if c.isprintable() else " "','c'),
    ('a record has every field and no other',K,EVIDENCE,'    if set(record) != wanted:','    if False:'),
    ('text fields are stated',K,EVIDENCE,'    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:','    if False:'),
    ('a future observation is refused',K,EVIDENCE,'    if observed > today:','    if False:'),
    ('a stale observation is refused',K,EVIDENCE,'    if today > until:','    if False:'),
    ('a source is cited with a digest',K,EVIDENCE,
     '    if not isinstance(source["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", source["sha256"]):','    if False:'),
    ('the source bytes match the digest',K,FIGURES,'        if hashlib.sha256(data).hexdigest() != source["sha256"]:','        if False:'),
    ('the source holds the quote',K,FIGURES,'        if quote not in data.decode("utf-8", "replace"):','        if False:'),
    ('a negative price is refused',K,EVIDENCE,'    if price < 0:','    if False:'),
    ('a currency is a three-letter code',K,EVIDENCE,'re.fullmatch(r"[A-Z]{3}", record["currency"])','record["currency"]'),
    ('the quote states the price',K,EVIDENCE,'    if not stated and','    if False and'),
    ('part of a longer number is not the price',K,EVIDENCE,r'(?![.,]?\d)',''),
    ('a price in another currency is refused',K,EVIDENCE,'    if stated and not any(','    if False and not any('),
    ('a currency code beside the price is read',K,EVIDENCE,'    named += [{code} & _CODES','    named += [set() & _CODES'),
    ('a record needs a usable id',K,EVIDENCE,'            if not named:','            if False:'),
    ('one id names one record',K,EVIDENCE,'            if ids.count(rid) > 1:','            if False:'),
    ('the record list is bounded',K,EVIDENCE,' or len(records) > MAX_RECORDS:',':'),
    ('positioning cites both kinds of evidence',K,EVIDENCE,'or not cited or not all','or not all'),
    ('positioning falls with evidence that does not stand',K,EVIDENCE,'        if fallen:','        if False:'),
    ('an unknown document shape supports nothing',K,EVIDENCE,' or set(document) - _SECTIONS:',':'),
    ('a missing competitor is a gap',K,EVIDENCE,'[] if competitors else ["competitor_evidence"]','[]'),
    ('a missing positioning is a gap',K,EVIDENCE,'[] if positioning else ["positioning"]','[]'),
    # business genome and commercial loop
    ('a genome without positioning does not compile',G,BUSINESS,'        if unpositioned:','        if False:'),
    ('a refused positioning is located in the document',C,FOUNDRY,' ("positioning stands", "market"),',''),
    ('a compiler dates the evidence by its day',C,FOUNDRY,'g.validate(c.today)','g.validate()'),
    ('a business needs market research',BC,FOUNDRY,'"required_capabilities", "market")','"required_capabilities")'),
    ('the genome hash covers the market evidence',G,BUSINESS,'            "market": self.market,\n',''),
    ('no offer goes out on stale positioning',L,BUSINESS,'        if unpositioned:','        if False:'),
    # the venture memo
    ('the assessment reads the market evidence',V,FIGURES,
     'venture_figures.with_market(_canonical_view(packet, receipt["appraisal"], assessment), params, ctx,\n'
     '                                            p["source_root"])','_canonical_view(packet, receipt["appraisal"], assessment)'),
    ('the memo states the market evidence',V,FIGURES,' + venture_figures.render_market(inputs["canonical"])',''),
    ('changed market evidence is a new memo',V,FIGURES,'                    + venture_figures.market_suffix(canonical))','                    )'),
    ('a memo on other or stale market evidence is not current',V,FIGURES,
     '        if not venture_figures.market_current(text, params, ctx):','        if False:'),
    ('the appraiser recomputes the market view',F,FIGURES,'    if view != kept:','    if False:'),
    ('the mission names the market file',T,FIGURES,'"economics_sha256": basis, "market": str(market)}\n    cognition','"economics_sha256": basis}\n    cognition'),
    ('the delivery check reads the market file',T,FIGURES,'"economics_sha256": basis, "market": str(market)},\n','"economics_sha256": basis},\n'),
    ('gaps cap the verdict',F,FIGURES,'"packet_unresolved": [*canonical["packet_unresolved"], *view["gaps"]]','"packet_unresolved": canonical["packet_unresolved"]'),
    ('a source stays inside the source root',F,FIGURES,'_inside(source_root / ref, (source_root,))','source_root / ref'),
    ('a memo names the market file it read',F,FIGURES,'    if f"\\n- Market evidence: {digest}\\n" not in text:','    if False:'),
    ('a memo stands until its evidence goes stale',F,FIGURES,'    return until is None or _today() <=','    return True or _today() <='),
    # the signed declaration
    ('a declaration names exactly its fields',F,FIGURES,
     '    if not isinstance(body, dict) or set(body) != {"venture", "currency", "opening_balance", "obligations"}:','    if False:'),
    ('an opening balance is not in the future',F,FIGURES,'            if day(opening["on"], "opening_balance.on") > today:','            if False:'),
    ('an obligation id is used once',F,FIGURES,' or o["id"] in seen:',':'),
    ('an obligation is positive',F,FIGURES,'            if amount <= 0:','            if False:'),
    ('the body records the validated declaration',B,FIGURES,'            self.journal.record("venture.cash", {**declared, "command_digest": digest}, key=digest)\n',''),
    # payments, refunds and their dates
    ('the latest check decides',F,FIGURES,'        if not observed["last"]["passed"]:','        if False:'),
    ('a payment that never matched is not a problem',F,FIGURES,' or not observed["first_passed"]:',':'),
    ('an unreadable statement withholds the figure',F,FIGURES,'so a later refund would not be seen: {exc}")','so a later refund would not be seen: {exc}", False)'),
    ('one payment is counted once',F,FIGURES,'        if first is not None:','        if False:'),
    ('one row under two references is one payment',F,FIGURES,'("row", str(Path(params["path"]).resolve()), matched[0]["row"])','("row", mid)'),
    ('another export of the statement is the same payment',F,FIGURES,'("posting", canon(str(params["reference"]).strip()), amount, currency, matched[0]["date"])','("posting", mid)'),
    ('a later payment with the reference is another payment',F,FIGURES,'amount, currency, matched[0]["date"])','amount, currency)'),
    ('a payment that the opening balance may hold withholds it',F,FIGURES,'    if opening:       #','    if False:       #'),
    ('fixture evidence is not cash',F,FIGURES,'        if record is None or _fixture((record.payload.get("result") or {}).get("output")):','        if record is None:'),
    ('a statement GREG wrote is not cash',F,FIGURES,'        if _greg_wrote_human_evidence(journal, mid, spec):','        if False:'),
    ('one venture at a time',F,FIGURES,'        if spec.get("venture") != venture or','        if'),
    ('a reference is a whole token',BL,FIGURES,r'return re.compile(r"(?<!\w)" + re.escape(canon(ref)) + r"(?!\w)")','return re.compile(re.escape(canon(ref)))'),
    ('a longer reference keeps its own rows',BL,FIGURES,' and not any(o.search(text) for o in longer)',''),
    ('the books know the other references','greg/venture_books.py',FIGURES,'after_life(paid[0]["sensor"]["params"], references)','after_life(paid[0]["sensor"]["params"])'),
    ('a won dispute is no second payment',F,FIGURES,'\n                   and not p["disputed"]]',']'),
    ('a won dispute gives money back',F,FIGURES,'            elif p["disputed"] and p["currency"] == currency:','            elif False:'),
    ('no more comes back than was taken',F,FIGURES,'back = min(p["amount"], charged)','back = p["amount"]'),
    ('money won back needs its date',F,FIGURES,'                if back and (p["date"] is None or p["date"] > today):','                if False:'),
    ('dated obligations are disclosed','greg/reinvestment.py',FIGURES,' if due else ""',' if False else ""'),
    ('exactly one posting is the payment',F,FIGURES,'        if len(matched) != 1:','        if not matched:'),
    ('the statement dates the payment',F,FIGURES,'        if matched[0]["date"] is not None and','        if False and'),
    ('an unreadable posting withholds the figure',F,FIGURES,'            if p["amount"] is None or p["currency"] == "":','            if p["amount"] is None:'),
    ('an undated refund withholds the figure',F,FIGURES,'            elif p["amount"] < 0 and (p["date"] is None or p["date"] > today):','            elif p["amount"] < 0 and p["date"] is None:'),
    # the projection
    ('a refund is an outflow in its own currency',F,FIGURES,'            flows.setdefault(r["currency"], []).append(','            flows.setdefault(p["currency"], []).append('),
    ('what the opening balance holds is not counted twice',F,FIGURES,'if start is None or f["date"] > start]','if True]'),
    ('the opening balance can be the lowest',F,FIGURES,'    points = [(running, start)] if opening else []','    points = []'),
    ('an unknown opening balance states no balance',F,FIGURES,'stated if opening else None','stated'),
    ('withheld figures are not stated',F,FIGURES,'if low and not blocking else None','if low else None'),
    # cohorts
    ('a buyer is one customer however it is spaced or capitalised',F,FIGURES,'canon(" ".join(p["buyer"].split())).casefold()','p["buyer"]'),
    ('a cohort starts at the first purchase',F,FIGURES,'        bought.sort(key=lambda p: (p["date"], p["mission_id"]))','        bought.sort(key=lambda p: (p["date"], p["mission_id"]), reverse=True)'),
    ('a small group is flagged and states no share',F,FIGURES,'        small = len(members) < SMALL_COHORT','        small = False'),
    ('a case without a buyer is listed, not grouped',F,FIGURES,'            unnamed.append(p["mission_id"])','            pass'),
    ('a period is month or quarter',F,FIGURES,'    if period not in ("month", "quarter"):','    if False:'),
]

def purge(repo):
    for cache in repo.rglob('__pycache__'):
        shutil.rmtree(cache,ignore_errors=True)

def main():
    invalid=caught_count=0
    with tempfile.TemporaryDirectory(prefix='greg-venture-figures-mutants-') as temp:
        repo=Path(temp)/'repo';scratch_tmp=Path(temp)/'tmp';scratch_tmp.mkdir()
        shutil.copytree(ROOT,repo,ignore=shutil.ignore_patterns('.git','__pycache__','.pytest_cache'))
        env={**os.environ,'PYTHONPATH':str(repo),'PYTHONDONTWRITEBYTECODE':'1','TMPDIR':str(scratch_tmp)}
        for name,rel,test,old,new in MUTANTS:
            path=repo/rel;original=path.read_text()
            if original.count(old)!=1:
                print('STALE',name,flush=True);invalid+=1;continue
            path.write_text(original.replace(old,new));purge(repo)
            run=subprocess.run([sys.executable,'-B','-m','pytest','-q','-x','-p','no:cacheprovider',test,
                 *(['-k','business'] if test==FOUNDRY else [])],
                cwd=repo,env=env,capture_output=True,text=True,timeout=300)
            caught=run.returncode==1 and 'FAILED tests/' in run.stdout and 'ERROR collecting' not in run.stdout
            print('CAUGHT' if caught else 'SURVIVED_OR_INVALID',name,flush=True)
            invalid+=not caught;caught_count+=caught;path.write_text(original)
        purge(repo)
        clean=subprocess.run([sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider',EVIDENCE,FIGURES,BUSINESS],
            cwd=repo,env=env,capture_output=True,text=True,timeout=300)
        print('UNMUTATED', 'PASS' if clean.returncode==0 else 'FAIL',flush=True)
        invalid+=clean.returncode!=0
    print(f'{caught_count}/{len(MUTANTS)} mutants caught',flush=True)
    return int(bool(invalid))
if __name__=='__main__':raise SystemExit(main())
