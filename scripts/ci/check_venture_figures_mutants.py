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
    ('an amount is a string, never a float or bool',EVIDENCE,K,
     '    if not isinstance(value, str):\n        raise MarketError(f"{what} is a decimal','    if False:\n        raise MarketError(f"{what} is a decimal'),
    ('an amount is exact to the cent and finite',EVIDENCE,K,
     r're.fullmatch(r"-?\d{1,15}(\.\d{1,2})?", value, re.ASCII)','value'),
    ('a date is an ISO calendar date',EVIDENCE,K,r're.fullmatch(r"\d{4}-\d{2}-\d{2}", value, re.ASCII)','value'),
    ('untrusted text cannot close its code span',EVIDENCE,K,'.replace("`", "\'")',''),
    ('untrusted text stays on one line without hidden characters',EVIDENCE,K,'c if c.isprintable() else " "','c'),
    ('a record has every field and no other',EVIDENCE,K,'    if set(record) != wanted:','    if False:'),
    ('text fields are stated',EVIDENCE,K,'    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:','    if False:'),
    ('a future observation is refused',EVIDENCE,K,'    if observed > today:','    if False:'),
    ('a stale observation is refused',EVIDENCE,K,'    if today > until:','    if False:'),
    ('a source is cited with a digest',EVIDENCE,K,
     '    if not isinstance(source["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", source["sha256"]):','    if False:'),
    ('the source bytes match the digest',FIGURES,K,'        if hashlib.sha256(data).hexdigest() != source["sha256"]:','        if False:'),
    ('the source holds the quote',FIGURES,K,'        if quote not in data.decode("utf-8", "replace"):','        if False:'),
    ('a negative price is refused',EVIDENCE,K,'    if price < 0:','    if False:'),
    ('a currency is a three-letter code',EVIDENCE,K,'re.fullmatch(r"[A-Z]{3}", record["currency"])','record["currency"]'),
    ('the quote states the price',EVIDENCE,K,'    if not stated and','    if False and'),
    ('part of a longer number is not the price',EVIDENCE,K,r'(?![.,]?\d)',''),
    ('a price in another currency is refused',EVIDENCE,K,'    if stated and not any(','    if False and not any('),
    ('a currency code beside the price is read',EVIDENCE,K,'    named += [{code} & _CODES','    named += [set() & _CODES'),
    ('a record needs a usable id',EVIDENCE,K,'            if not named:','            if False:'),
    ('one id names one record',EVIDENCE,K,'            if ids.count(rid) > 1:','            if False:'),
    ('the record list is bounded',EVIDENCE,K,' or len(records) > MAX_RECORDS:',':'),
    ('positioning cites both kinds of evidence',EVIDENCE,K,'or not cited or not all','or not all'),
    ('positioning falls with evidence that does not stand',EVIDENCE,K,'        if fallen:','        if False:'),
    ('an unknown document shape supports nothing',EVIDENCE,K,' or set(document) - _SECTIONS:',':'),
    ('a missing competitor is a gap',EVIDENCE,K,'[] if competitors else ["competitor_evidence"]','[]'),
    ('a missing positioning is a gap',EVIDENCE,K,'[] if positioning else ["positioning"]','[]'),
    # business genome and commercial loop
    ('a genome without positioning does not compile',BUSINESS,G,'        if unpositioned:','        if False:'),
    ('a refused positioning is located in the document',FOUNDRY,C,' ("positioning stands", "market"),',''),
    ('a compiler dates the evidence by its day',FOUNDRY,C,'g.validate(c.today)','g.validate()'),
    ('a business needs market research',FOUNDRY,BC,'"required_capabilities", "market")','"required_capabilities")'),
    ('the genome hash covers the market evidence',BUSINESS,G,'            "market": self.market,\n',''),
    ('no offer goes out on stale positioning',BUSINESS,L,'        if unpositioned:','        if False:'),
    # the venture memo
    ('the assessment reads the market evidence',FIGURES,V,
     'venture_figures.with_market(_canonical_view(packet, receipt["appraisal"], assessment), params, ctx,\n'
     '                                            p["source_root"])','_canonical_view(packet, receipt["appraisal"], assessment)'),
    ('the memo states the market evidence',FIGURES,V,' + venture_figures.render_market(inputs["canonical"])',''),
    ('changed market evidence is a new memo',FIGURES,V,'                    + venture_figures.market_suffix(canonical))','                    )'),
    ('a memo on other or stale market evidence is not current',FIGURES,V,
     '        if not venture_figures.market_current(text, params, ctx):','        if False:'),
    ('the appraiser recomputes the market view',FIGURES,F,'    if view != kept:','    if False:'),
    ('the mission names the market file',FIGURES,T,'"economics_sha256": basis, "market": str(market)}\n    cognition','"economics_sha256": basis}\n    cognition'),
    ('the delivery check reads the market file',FIGURES,T,'"economics_sha256": basis, "market": str(market)},\n','"economics_sha256": basis},\n'),
    ('gaps cap the verdict',FIGURES,F,'"packet_unresolved": [*canonical["packet_unresolved"], *view["gaps"]]','"packet_unresolved": canonical["packet_unresolved"]'),
    ('a source stays inside the source root',FIGURES,F,'_inside(source_root / ref, (source_root,))','source_root / ref'),
    ('a memo names the market file it read',FIGURES,F,'    if f"\\n- Market evidence: {digest}\\n" not in text:','    if False:'),
    ('a memo stands until its evidence goes stale',FIGURES,F,'    return until is None or _today() <=','    return True or _today() <='),
    # the signed declaration
    ('a declaration names exactly its fields',FIGURES,F,
     '    if not isinstance(body, dict) or set(body) != {"venture", "currency", "opening_balance", "obligations"}:','    if False:'),
    ('an opening balance is not in the future',FIGURES,F,'            if day(opening["on"], "opening_balance.on") > today:','            if False:'),
    ('an obligation id is used once',FIGURES,F,' or o["id"] in seen:',':'),
    ('an obligation is positive',FIGURES,F,'            if amount <= 0:','            if False:'),
    ('the body records the validated declaration',FIGURES,B,'            self.journal.record("venture.cash", {**declared, "command_digest": digest}, key=digest)\n',''),
    # payments, refunds and their dates
    ('the latest check decides',FIGURES,F,'        if not observed["last"]["passed"]:','        if False:'),
    ('a payment that never matched is not a problem',FIGURES,F,' or not observed["first_passed"]:',':'),
    ('an unreadable statement withholds the figure',FIGURES,F,'so a later refund would not be seen: {exc}")','so a later refund would not be seen: {exc}", False)'),
    ('one payment is counted once',FIGURES,F,'        if first is not None:','        if False:'),
    ('one row under two references is one payment',FIGURES,F,'("row", str(Path(params["path"]).resolve()), matched[0]["row"])','("row", mid)'),
    ('another export of the statement is the same payment',FIGURES,F,'("posting", canon(str(params["reference"]).strip()), amount, currency, matched[0]["date"])','("posting", mid)'),
    ('a later payment with the reference is another payment',FIGURES,F,'amount, currency, matched[0]["date"])','amount, currency)'),
    ('a payment that the opening balance may hold withholds it',FIGURES,F,'    if opening:       #','    if False:       #'),
    ('fixture evidence is not cash',FIGURES,F,'        if record is None or _fixture((record.payload.get("result") or {}).get("output")):','        if record is None:'),
    ('a statement GREG wrote is not cash',FIGURES,F,'        if _greg_wrote_human_evidence(journal, mid, spec):','        if False:'),
    ('one venture at a time',FIGURES,F,'        if spec.get("venture") != venture or','        if'),
    ('a reference is a whole token',FIGURES,BL,r'return re.compile(r"(?<!\w)" + re.escape(canon(ref)) + r"(?!\w)")','return re.compile(re.escape(canon(ref)))'),
    ('a longer reference keeps its own rows',FIGURES,BL,' and not any(o.search(text) for o in longer)',''),
    ('the books know the other references',FIGURES,'greg/venture_books.py','after_life(paid[0]["sensor"]["params"], references)','after_life(paid[0]["sensor"]["params"])'),
    ('a won dispute is no second payment',FIGURES,F,'\n                   and not p["disputed"]]',']'),
    ('a won dispute gives money back',FIGURES,F,'            elif p["disputed"] and p["currency"] == currency:','            elif False:'),
    ('no more comes back than was taken',FIGURES,F,'back = min(p["amount"], charged)','back = p["amount"]'),
    ('money won back needs its date',FIGURES,F,'                if back and (p["date"] is None or p["date"] > today):','                if False:'),
    ('a malformed market receipt is refuted, not raised',FIGURES,F,'    except (KeyError, TypeError) as exc:','    except ZeroDivisionError as exc:'),
    ('dated obligations are disclosed',FIGURES,'greg/reinvestment.py',' if due else ""',' if False else ""'),
    ('exactly one posting is the payment',FIGURES,F,'        if len(matched) != 1:','        if not matched:'),
    ('the statement dates the payment',FIGURES,F,'        if matched[0]["date"] is not None and','        if False and'),
    ('an unreadable posting withholds the figure',FIGURES,F,'            if p["amount"] is None or p["currency"] == "":','            if p["amount"] is None:'),
    ('an undated refund withholds the figure',FIGURES,F,'            elif p["amount"] < 0 and (p["date"] is None or p["date"] > today):','            elif p["amount"] < 0 and p["date"] is None:'),
    # the projection
    ('a refund is an outflow in its own currency',FIGURES,F,'            flows.setdefault(r["currency"], []).append(','            flows.setdefault(p["currency"], []).append('),
    ('what the opening balance holds is not counted twice',FIGURES,F,'if start is None or f["date"] > start]','if True]'),
    ('the opening balance can be the lowest',FIGURES,F,'    points = [(running, start)] if opening else []','    points = []'),
    ('an unknown opening balance states no balance',FIGURES,F,'stated if opening else None','stated'),
    ('withheld figures are not stated',FIGURES,F,'if low and not blocking else None','if low else None'),
    # cohorts
    ('a buyer is one customer however it is spaced or capitalised',FIGURES,F,'canon(" ".join(p["buyer"].split())).casefold()','p["buyer"]'),
    ('a cohort starts at the first purchase',FIGURES,F,'        bought.sort(key=lambda p: (p["date"], p["mission_id"]))','        bought.sort(key=lambda p: (p["date"], p["mission_id"]), reverse=True)'),
    ('a small group is flagged and states no share',FIGURES,F,'        small = len(members) < SMALL_COHORT','        small = False'),
    ('a case without a buyer is listed, not grouped',FIGURES,F,'            unnamed.append(p["mission_id"])','            pass'),
    ('a period is month or quarter',FIGURES,F,'    if period not in ("month", "quarter"):','    if False:'),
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
        for name,test,rel,old,new in MUTANTS:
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
