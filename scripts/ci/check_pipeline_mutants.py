"""Each load-bearing handoff boundary must fail a behavioral test when removed."""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile
ROOT=Path(__file__).resolve().parents[2]
# A copy is reused, and Python trusts cached bytecode whose source has the same size and whole-second mtime: without
# this a mutant can be judged on the mutant before it (seen in CI: "a look-alike exception counted", -33 bytes twice).
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
MUTANTS=[
    ('mission boundary','data.get("mission_id") != mission_id or data.get("action_id")','False or data.get("action_id")'),
    ('typed output','if type(output) not in (wanted if isinstance(wanted, tuple) else (wanted,)):','if False:'),
    ('authority scope','if protected or not set(value) <= {"$from_action", "$cases"}:',
     'if not set(value) <= {"$from_action", "$cases"}:')]

def main():
    invalid=0
    with tempfile.TemporaryDirectory(prefix='greg-pipeline-mutants-') as temp:
        repo=Path(temp)/'repo'
        shutil.copytree(ROOT,repo,ignore=shutil.ignore_patterns('.git','__pycache__','.pytest_cache'))
        path=repo/'greg/pipeline.py';original=path.read_text()
        for name,old,new in MUTANTS:
            if original.count(old)!=1:
                print('STALE',name);invalid+=1;continue
            path.write_text(original.replace(old,new))
            run=subprocess.run([sys.executable,'-m','pytest','-q','-x','-p','no:cacheprovider',
                'tests/integration/test_greg_pipeline.py'],cwd=repo,
                env={**os.environ,'PYTHONPATH':str(repo)},capture_output=True,text=True,timeout=45)
            caught=run.returncode==1 and 'FAILED tests/integration/test_greg_pipeline.py::' in run.stdout and 'ERROR collecting' not in run.stdout
            print('CAUGHT' if caught else 'SURVIVED_OR_INVALID',name)
            invalid+=not caught;path.write_text(original)
    return int(bool(invalid))
if __name__=='__main__':raise SystemExit(main())
