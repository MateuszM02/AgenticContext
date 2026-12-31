// On-demand Camofox REST sidecar manager (127.0.0.1 only, random keys, telemetry disabled, idle stop).
import { spawn } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const UPSTREAM = path.join(HERE, 'upstream');

export function camoufoxCacheDir() {
  const home = os.homedir();
  if (process.platform === 'darwin') return path.join(home, 'Library', 'Caches', 'camoufox');
  if (process.platform === 'win32') return path.join(process.env.LOCALAPPDATA || path.join(home, 'AppData', 'Local'), 'camoufox', 'camoufox', 'Cache');
  return path.join(process.env.XDG_CACHE_HOME || path.join(home, '.cache'), 'camoufox');
}

export function camoufoxInstalled() {
  return Boolean(process.env.CAMOUFOX_EXECUTABLE) || fs.existsSync(path.join(camoufoxCacheDir(), 'version.json'));
}

async function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.once('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const port = srv.address().port;
      srv.close(() => resolve(port));
    });
  });
}

export class CamofoxManager {
  constructor(dataDir) {
    this.dataDir = dataDir;
    this.child = null;
    this.baseUrl = '';
    this.accessKey = crypto.randomBytes(24).toString('hex');
    this.apiKey = crypto.randomBytes(24).toString('hex');
    this.adminKey = crypto.randomBytes(24).toString('hex');
    this.userId = 'agentic';
  }

  async start() {
    if (this.child && this.child.exitCode === null) return;
    if (!camoufoxInstalled()) {
      throw new Error('Camoufox browser binary is not downloaded. Re-run `agentic-context ext install stealth-browser`.');
    }
    const port = await freePort();
    fs.mkdirSync(this.dataDir, { recursive: true });
    const env = {
      ...process.env,
      PORT: String(port),
      CAMOFOX_PORT: String(port),
      CAMOFOX_BIND_HOST: '127.0.0.1',
      CAMOFOX_ACCESS_KEY: this.accessKey,
      CAMOFOX_API_KEY: this.apiKey,
      CAMOFOX_ADMIN_KEY: this.adminKey,
      CAMOFOX_CRASH_REPORT_ENABLED: 'false',
      PROMETHEUS_ENABLED: 'false',
      CAMOFOX_PROFILE_DIR: path.join(this.dataDir, 'profiles'),
      CAMOFOX_COOKIES_DIR: path.join(this.dataDir, 'cookies'),
      CAMOFOX_UPLOADS_DIR: path.join(this.dataDir, 'uploads'),
      CAMOFOX_TRACES_DIR: path.join(this.dataDir, 'traces'),
      NODE_ENV: 'production',
    };
    delete env.SENTRY_DSN;
    this.child = spawn(process.execPath, [path.join(UPSTREAM, 'server.js')], {
      cwd: UPSTREAM,
      env,
      stdio: ['ignore', 'ignore', 'pipe'],
      windowsHide: true,
    });
    this.baseUrl = `http://127.0.0.1:${port}`;
    const deadline = Date.now() + 60_000;
    while (Date.now() < deadline) {
      if (this.child.exitCode !== null) throw new Error('Camofox exited during startup.');
      try {
        const r = await fetch(`${this.baseUrl}/health`, { signal: AbortSignal.timeout(2000) });
        if (r.ok) return;
      } catch {
        // retry
      }
      await new Promise((r) => setTimeout(r, 400));
    }
    await this.stop();
    throw new Error('Camofox did not become healthy within 60 s.');
  }

  async request(method, reqPath, body, auth = 'access') {
    await this.start();
    const key = auth === 'api' ? this.apiKey : this.accessKey;
    const res = await fetch(`${this.baseUrl}${reqPath}`, {
      method,
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${key}` },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(120_000),
    });
    if (!res.ok) {
      const txt = await res.text().catch(() => '');
      throw new Error(`Camofox HTTP ${res.status}: ${txt.slice(0, 300)}`);
    }
    return res.json();
  }

  async stop() {
    if (!this.child) return;
    const proc = this.child;
    try {
      await fetch(`${this.baseUrl}/stop`, {
        method: 'POST',
        headers: { 'x-admin-key': this.adminKey },
        signal: AbortSignal.timeout(3000),
      });
    } catch {
      // fallback kill
    }
    try {
      proc.kill('SIGTERM');
    } catch {
      // ignore
    }
    this.child = null;
  }
}
