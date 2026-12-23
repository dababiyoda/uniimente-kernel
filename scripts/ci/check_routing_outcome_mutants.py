"""Each routing-outcome safeguard must fail a behavioral test when removed (scratch copy; live source never mutated).

The safeguards: an identical outcome is recorded once, a new wording of the same blame is not a new outcome, a
material change is appended as a revision that names what it supersedes, and only an execution's current record moves
routing and autonomy (tests/unit/test_greg_routing_outcome_supersession.py)."""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile
ROOT=Path(__file__).resolve().parents[2]
TESTS=['tests/unit/test_greg_routing_outcome_supersession.py']
R='greg/routing.py'
M='greg/missions.py'
A='greg/autonomy.py'
MUTANTS=[
    ('the blamed check is material',R,
     '            blamed.group(1) if blamed else reason)','            None if blamed else reason)'),
    ('an unrecognised reason is material word for word',R,
     '            blamed.group(1) if blamed else reason)','            blamed.group(1) if blamed else None)'),
    ('the verdict is material',R,
     '    return (outcome.get("verdict"), outcome.get("capability"),','    return (None, outcome.get("capability"),'),
    ('routing counts only the current record of an execution',R,
     '    for event in current_outcomes(journal):','    for event in journal.replay("routing.outcome"):'),
    ('a superseded record is not current',R,
     '        if e.payload.get("supersedes") in by_id:\n            continue','        if False:\n            continue'),
    ('a material change is recorded, not dropped (the #435 repair)',M,
     '                elif routing.material(prior.payload) != routing.material(outcome):','                elif False:'),
    ('a new wording of the same blame is not a revision',M,
     '                elif routing.material(prior.payload) != routing.material(outcome):','                elif prior.payload != outcome:'),
    ('a revision names the record it supersedes',M,
     '{**outcome, "supersedes": prior.event_id}','outcome'),
    ('autonomy names the current record',A,
     '    for first, e in routing.outcome_chains(journal):','    for first, e in [(x, x) for x in journal.replay("routing.outcome")]:'),
    ('autonomy dates a failure where the run was first judged',A,
     '"at": pos.get(first.event_id, -1),','"at": pos.get(e.event_id, -1),'),
]

def purge(repo):
    for cache in repo.rglob('__pycache__'):
        shutil.rmtree(cache,ignore_errors=True)

def main():
    invalid=caught_count=0
    with tempfile.TemporaryDirectory(prefix='greg-routing-outcome-mutants-') as temp:
        repo=Path(temp)/'repo';scratch_tmp=Path(temp)/'tmp';scratch_tmp.mkdir()
        shutil.copytree(ROOT,repo,ignore=shutil.ignore_patterns('.git','__pycache__','.pytest_cache'))
        env={**os.environ,'PYTHONPATH':str(repo),'PYTHONDONTWRITEBYTECODE':'1','TMPDIR':str(scratch_tmp)}
        for name,rel,old,new in MUTANTS:
            path=repo/rel;original=path.read_text()
            if original.count(old)!=1:
                print('STALE',name,flush=True);invalid+=1;continue
            path.write_text(original.replace(old,new));purge(repo)
            run=subprocess.run([sys.executable,'-B','-m','pytest','-q','-x','-p','no:cacheprovider',*TESTS],
                cwd=repo,env=env,capture_output=True,text=True,timeout=300)
            caught=run.returncode==1 and 'FAILED tests/' in run.stdout and 'ERROR collecting' not in run.stdout
            print('CAUGHT' if caught else 'SURVIVED_OR_INVALID',name,flush=True)
            invalid+=not caught;caught_count+=caught;path.write_text(original)
        purge(repo)
        clean=subprocess.run([sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider',*TESTS],
            cwd=repo,env=env,capture_output=True,text=True,timeout=300)
        print('UNMUTATED', 'PASS' if clean.returncode==0 else 'FAIL',flush=True)
        invalid+=clean.returncode!=0
    print(f'{caught_count}/{len(MUTANTS)} mutants caught',flush=True)
    return int(bool(invalid))
if __name__=='__main__':raise SystemExit(main())
