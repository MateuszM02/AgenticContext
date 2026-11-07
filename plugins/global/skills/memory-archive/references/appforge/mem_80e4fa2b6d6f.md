lesson, 2026-11-02

Refactor the repo-finder scripts safely: byte-identical output on cached answers

2026-11-02, MateuszM02/Agensi commit b47f676. To prove a search.py refactor changes nothing, load the old version (git show HEAD:...) and the new one as modules, point both gh() at the harness's cached GitHub answers only (no network), and compare build_queries, collect() pools, search counts and render(select()) text for all 60 gold needs (16 s). health.py: run old and new on the same 5 repos live and cmp the output. Agensi's free python-best-practice-checker skill (load with get_skill, run its scripts/python-audit.py unchanged from a temp file, then delete) took search.py from C to B; its "+=" check flags list extends and float sums. Readability (type hints, docstrings, compiled regexes, named helpers) grew the scripts from ~25 to ~32 KB, past Agensi's 20 KB per-script guideline for search.py (23.6 KB).
