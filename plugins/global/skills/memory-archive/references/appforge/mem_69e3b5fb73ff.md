pitfall, 2026-10-24

RepoRadar's logger writes to stdout directly, bypassing the console redirect

upstream/src/lib/logger.ts uses process.stdout.write for info lines, which would put non-JSON lines on the MCP stdio channel. scripts/build-reporadar.mjs rewrites process.stdout.write -> process.stderr.write in upstream files at bundle time; tests/reporadar-shim.test.ts checks the bundle. Fixed in 0.1.6.
