// URL SSRF/metadata guard and Netscape cookies.txt parser (pure Node stdlib).

export const MAX_COOKIE_FILE_BYTES = 5 * 1024 * 1024;

const BLOCKED_HOSTS = new Set([
  '169.254.169.254',
  '169.254.170.2',
  '100.100.100.200',
  '[::ffff:169.254.169.254]',
  '[::ffff:a9fe:a9fe]',
  '[::ffff:a9fe:aa02]',
  '[::ffff:6464:64c8]',
  '[fd00:ec2::254]',
  'metadata.google.internal',
  'metadata.goog',
]);

export function isBlockedIpHost(host) {
  if (BLOCKED_HOSTS.has(host)) return true;
  const v4 = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(host);
  if (v4) {
    const a = Number(v4[1]);
    const b = Number(v4[2]);
    if (a === 169 && b === 254) return true;
    if (a === 100 && b >= 64 && b <= 127) return true;
  }
  if (host.startsWith('[') && host.endsWith(']')) {
    const ip6 = host.slice(1, -1);
    if (/^f[cd][0-9a-f]{0,2}:/i.test(ip6)) return true;
    if (/^fe[89ab][0-9a-f]?:/i.test(ip6)) return true;
    if (/^::ffff:169\.254\./i.test(ip6) || /^::ffff:a9fe:/i.test(ip6)) return true;
    if (/^::ffff:100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\./i.test(ip6)) return true;
    if (/^::ffff:64([4-7][0-9a-f]):/i.test(ip6)) return true;
  }
  return false;
}

export function validateBrowserUrl(raw) {
  let u;
  try {
    u = new URL(raw);
  } catch {
    throw new Error(`Invalid URL: "${raw}"`);
  }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') {
    throw new Error(`Only http:// and https:// URLs are allowed (got "${u.protocol}").`);
  }
  const host = u.hostname.toLowerCase().replace(/\.+$/, '');
  if (isBlockedIpHost(host)) {
    throw new Error(`Refusing to open metadata/private host "${u.hostname}".`);
  }
  return u.toString();
}

export function parseNetscapeCookies(text, domainSuffix) {
  const out = [];
  const want = domainSuffix ? domainSuffix.replace(/^\./, '').toLowerCase() : null;
  for (let line of String(text || '').split(/\r?\n/)) {
    let httpOnly = false;
    if (line.startsWith('#HttpOnly_')) {
      httpOnly = true;
      line = line.slice('#HttpOnly_'.length);
    }
    if (!line.trim() || line.startsWith('#')) continue;
    const f = line.split('\t');
    if (f.length < 7) continue;
    const [domain, , cpath, secure, expires, name, value] = f;
    if (want) {
      const d = domain.replace(/^\./, '').toLowerCase();
      if (d !== want && !d.endsWith('.' + want)) continue;
    }
    out.push({
      name,
      value,
      domain,
      path: cpath || '/',
      expires: Number(expires) || -1,
      httpOnly,
      secure: secure.toUpperCase() === 'TRUE',
      sameSite: 'Lax',
    });
  }
  return out;
}
