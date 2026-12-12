# Body Zero evidence, 2026-12-12

Container run, test founder key (not founder-tier; VEPMC unchanged), session `session_01KucyfoSggs1NJTVRdxj4qF`.

- `brief-before-fix.md`: the brief a signed `engineering-brief --daily` mission delivered from live
  api.github.com data at kernel `112dd405`. It lists 8 pull requests as failing `collaboration-receipt`; each had a
  later passing re-run in another check suite (verified for #360 and #361 against the check-runs API).
- `brief-after-fix.md`: the same mission on a fresh body, after `greg/briefs.py` `_latest_runs`. False failures 0;
  "Needs your attention" 9 to 2.

Both are renders of public pull request data; titles are untrusted external text. The separate appraiser process
returned `VERIFIED` for each mission (`greg.mission.appraised` in each body's ledger).
