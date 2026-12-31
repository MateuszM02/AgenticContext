#!/usr/bin/env node
// CLI bridge invoked by `agentic-context browser <action>` (browser_evaluate intentionally disabled by default).
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { MAX_COOKIE_FILE_BYTES, parseNetscapeCookies, validateBrowserUrl } from './guards.mjs';
import { CamofoxManager } from './manager.mjs';

const [, , action, ...rest] = process.argv;
const dataDir = path.join(os.homedir(), '.local', 'share', 'agentic-context', 'extensions', 'stealth-browser', 'data');
const mgr = new CamofoxManager(dataDir);

async function run() {
  if (!action || action === '--help' || action === '-h') {
    console.log('Usage: browser <open|snapshot|act|navigate|extract|tabs|cookies|stop> [args...]');
    return;
  }
  if (action === 'stop') {
    await mgr.stop();
    console.log(JSON.stringify({ stopped: true }));
    return;
  }
  if (action === 'open') {
    const url = validateBrowserUrl(rest[0] || '');
    const res = await mgr.request('POST', '/tabs', { userId: mgr.userId, url });
    console.log(JSON.stringify(res, null, 2));
    return;
  }
  if (action === 'tabs') {
    const res = await mgr.request('GET', `/tabs?userId=${encodeURIComponent(mgr.userId)}`);
    console.log(JSON.stringify(res, null, 2));
    return;
  }
  if (action === 'snapshot') {
    const tabId = rest[0];
    if (!tabId) throw new Error('snapshot requires <tabId>');
    const res = await mgr.request('GET', `/tabs/${encodeURIComponent(tabId)}/snapshot?userId=${encodeURIComponent(mgr.userId)}`);
    console.log(JSON.stringify(res, null, 2));
    return;
  }
  if (action === 'navigate') {
    const [tabId, target] = rest;
    if (!tabId || !target) throw new Error('navigate requires <tabId> <url-or-macro>');
    const payload = target.startsWith('@') || ['back', 'forward', 'refresh'].includes(target)
      ? { userId: mgr.userId, macro: target }
      : { userId: mgr.userId, url: validateBrowserUrl(target) };
    const res = await mgr.request('POST', `/tabs/${encodeURIComponent(tabId)}/navigate`, payload);
    console.log(JSON.stringify(res, null, 2));
    return;
  }
  if (action === 'act') {
    const [tabId, payloadJson] = rest;
    if (!tabId || !payloadJson) throw new Error('act requires <tabId> <json>');
    const res = await mgr.request('POST', `/tabs/${encodeURIComponent(tabId)}/act`, { userId: mgr.userId, ...JSON.parse(payloadJson) });
    console.log(JSON.stringify(res, null, 2));
    return;
  }
  if (action === 'extract') {
    const [tabId, schemaJson] = rest;
    if (!tabId || !schemaJson) throw new Error('extract requires <tabId> <schema-json>');
    const res = await mgr.request('POST', `/tabs/${encodeURIComponent(tabId)}/extract`, { userId: mgr.userId, schema: JSON.parse(schemaJson) });
    console.log(JSON.stringify(res, null, 2));
    return;
  }
  if (action === 'cookies') {
    const filePath = rest[0];
    const domain = rest[1];
    if (!filePath) throw new Error('cookies requires <cookies.txt> [domainSuffix]');
    const st = fs.statSync(filePath);
    if (!st.isFile() || st.size > MAX_COOKIE_FILE_BYTES) {
      throw new Error('cookies file must be a regular file <= 5 MB');
    }
    const cookies = parseNetscapeCookies(fs.readFileSync(filePath, 'utf8'), domain);
    const res = await mgr.request('POST', '/cookies', { userId: mgr.userId, cookies }, 'api');
    console.log(JSON.stringify({ imported: cookies.length, res }, null, 2));
    return;
  }
  throw new Error(`Unknown browser action "${action}"`);
}

run()
  .catch((err) => {
    console.error(`browser error: ${err instanceof Error ? err.message : String(err)}`);
    process.exitCode = 1;
  })
  .finally(() => mgr.stop());
