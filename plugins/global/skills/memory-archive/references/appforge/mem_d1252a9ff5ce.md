decision, 2026-11-01

Repo-finder pack: two skills only; a workflow-only skill whose trigger overlaps another is never picked

2026-11-01, commit 014af41. Dropped reuse-before-build: it had no script and its trigger ("about to build something") was already in find-repo's description, so agents always chose find-repo; its depend/fork/borrow/build advice is now one line in find-repo's answer step. Kept check-repo: find-repo calls it to confirm projects added from memory and to compare the shortlist, and it has its own requests ("is X maintained?", "A vs B"). README rewritten in the Agensi listing style (About, How the search works, skills, Who it is for, How it is built, Results, Known limitations, FAQ).
