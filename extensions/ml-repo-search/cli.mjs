#!/usr/bin/env node
// CLI bridge for `agentic-context repo ml-search` and `agentic-context repo setup-models`.
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { PROFILES, resolveProfile } from './models.mjs';

const [, , action, ...rest] = process.argv;
const modelsDir = path.join(os.homedir(), '.local', 'share', 'agentic-context', 'extensions', 'ml-repo-search', 'models');
const bundlePath = path.join(path.dirname(fileURLToPath(import.meta.url)), 'dist', 'headless.mjs');

async function loadBundle() {
  process.env.APPFORGE_RADAR_DB_DIR ||= path.join(os.homedir(), '.cache', 'agentic-context');
  return import(pathToFileURL(bundlePath).href);
}

async function run() {
  if (!action || action === '--help' || action === '-h') {
    console.log('Usage: cli.mjs <ml-search <need> [optsJson] | setup-models [small|balanced|best]>');
    return;
  }
  const mod = await loadBundle();
  if (action === 'setup-models') {
    const reqProfile = rest[0] || 'balanced';
    if (!Object.hasOwn(PROFILES, reqProfile)) {
      throw new Error(`Unknown profile "${reqProfile}" (expected: ${Object.keys(PROFILES).join(', ')})`);
    }
    const cfg = resolveProfile(reqProfile, modelsDir);
    await mod.prefetchModels(modelsDir, cfg.embedModel, cfg.rerankModel);
    console.log(JSON.stringify({ ok: true, profile: cfg.profile, modelsDir }));
    return;
  }
  if (action === 'ml-search') {
    const need = rest[0] || '';
    if (!need) throw new Error('ml-search requires a search description');
    const opts = rest[1] ? JSON.parse(rest[1]) : {};
    const reqProfile = opts.profile || 'balanced';
    if (!Object.hasOwn(PROFILES, reqProfile)) {
      throw new Error(`Unknown profile "${reqProfile}" (expected: ${Object.keys(PROFILES).join(', ')})`);
    }
    const cfg = resolveProfile(reqProfile, modelsDir);
    const res = await mod.runSearch(need, opts, {
      modelsDir,
      embed: cfg.embedModel,
      rerank: cfg.rerankModel,
      poolSize: cfg.poolSize,
      rerankPool: cfg.rerankPool,
      rerankWeight: cfg.rerankWeight,
      rerankScale: cfg.rerankModel.scale,
      minSimilarity: opts.minSimilarity ?? 0.25,
      minRerankScore: opts.minRerankScore ?? 0.0,
      finalists: opts.finalists ?? 15,
      modelIdleMinutes: opts.modelIdleMinutes ?? 5,
      cacheDir: process.env.APPFORGE_RADAR_DB_DIR,
    });
    console.log(JSON.stringify(res, null, 2));
    return;
  }
  throw new Error(`Unknown action "${action}"`);
}

run().catch((err) => {
  console.error(`ml-repo-search error: ${err instanceof Error ? err.message : String(err)}`);
  process.exitCode = 1;
});
