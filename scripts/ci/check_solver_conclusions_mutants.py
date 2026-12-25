"""What the formal engines may conclude: each safeguard must fail its tests when removed (directive section 6)."""
from mutation_harness import run

TESTS = "tests/unit/test_solver_conclusions.py"
FORMAL, CPSAT, VERIFY = "cortex/organs/formal.py", "cortex/organs/cpsat.py", "greg/cognition/verification.py"
MUTANTS = [
    (FORMAL, "Z3: contradictory constraints guarantee anything", "                    if res == z3.unsat:\n                        core",
     "                    if False:\n                        core"),
    (CPSAT, "CP-SAT: contradictory constraints guarantee anything",
     '                    if name == "INFEASIBLE":\n                        core', '                    if False:\n                        core'),
    (FORMAL, "Z3: an unasked consistency question is not said",
     '                    warnings = warnings + [unestablished_note("solver-call budget")]\n', ""),
    (CPSAT, "CP-SAT: an unasked consistency question is not said",
     '                    warnings = warnings + [unestablished_note("solver-call budget")]\n', ""),
    (FORMAL, "a range that holds no value is reported as an infeasible problem",
     '(math.ceil(lo) > math.floor(hi) if sort == "int" else lo > hi)', "False"),
    (FORMAL, "a witness for a whole number may be a fraction", " and value == value // 1", ""),
    (FORMAL, "any witness value counts as true or false", "        ok = isinstance(value, bool)\n", "        ok = True\n"),
    (FORMAL, "a rounded value is presented as exact", "return None if Fraction(repr(float(exact))) == exact else str(exact)",
     "return None"),
    (FORMAL, "an optimum's certificate names the rounded objective", "{exact or number}", "{number}"),
    (FORMAL, "a number beyond a float's range crashes the engine",
     "            except OverflowError:\n                return str(v) ", "            except KeyError:\n                return str(v) "),
    (CPSAT, "fractional limits are cut toward zero", "math.ceil(lo), math.floor(hi), name", "int(lo), int(hi), name"),
    (CPSAT, "a range beyond 64 bits reaches the solver", "elif max(abs(lo), abs(hi)) > INT_LIMIT:", "elif False:"),
    (CPSAT, "a constant beyond 64 bits reaches the solver", "return [] if abs(node) <= INT_LIMIT else", "return [] if True else"),
    (VERIFY, "a proof from contradictory premises is not called empty", "] if contradictory else []", "] if False else []"),
    (VERIFY, "an unanswered consistency question about premises is not said", "    if contradictory is None:\n", "    if False:\n"),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, "greg-solver-conclusions-"))
