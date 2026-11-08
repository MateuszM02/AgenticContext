pitfall, 2026-11-07

Standalone claude.ai skills sync without their scripts/ folder

Skills uploaded on their own to the claude.ai account reach Claude Code with only SKILL.md, not scripts/. If a skill needs scripts (for example check-repo/health.py or find-repo/search.py), ship it inside an account plugin's skills/ folder, and delete the standalone copy so the skill isn't listed twice.
