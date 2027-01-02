// URL SSRF/metadata guard and Netscape cookies.txt parser (pure Node stdlib).
import dns from 'node:dns';

export const MAX_COOKIE_FILE_BYTES = 5 * 1024 * 1024;

const BLOCKED_HOSTS = new Set([
  'localhost',
  '169.254.169.254',
  '169.254.170.2',
  '100.100.100.200',
  '[::]',
  '[::1]',
  '[0:0:0:0:0:0:0:0]',
  '[0:0:0:0:0:0:0:1]',
  '[::ffff:169.254.169.254]',
  '[::ffff:a9fe:a9fe]',
  '[::ffff:a9fe:aa02]',
  '[::ffff:6464:64c8]',
  '[fd00:ec2::254]',
  'metadata.google.internal',
  'metadata.goog',
]);

function isBlockedIpv4(a, b) {
  if (a === 0 || a === 10 || a === 127) return true;
  if (a === 169 && b === 254) return true;
  if (a === 172 && b >= 16 && b <= 31) return true;
  if (a === 192 && b === 168) return true;
  if (a === 100 && b >= 64 && b <= 127) return true;
  return false;
}

function expandIpv6Words(raw) {
  const parts = raw.split('::');
  if (parts.length > 2) return null;
  const parseSide = (side) => {
    if (!side) return [];
    const tokens = side.split(':');
    const out = [];
    for (const tok of tokens) {
      if (tok.includes('.')) {
        const v4 = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(tok);
        if (!v4) return null;
        const o = v4.slice(1).map(Number);
        if (o.some((n) => n > 255)) return null;
        out.push((o[0] << 8) | o[1], (o[2] << 8) | o[3]);
      } else {
        if (!/^[0-9a-f]{1,4}$/i.test(tok)) return null;
        out.push(parseInt(tok, 16));
      }
    }
    return out;
  };
  const left = parseSide(parts[0]);
  if (!left) return null;
  if (parts.length === 1) return left.length === 8 ? left : null;
  const right = parseSide(parts[1]);
  if (!right) return null;
  const fill = 8 - left.length - right.length;
  if (fill < 0) return null;
  return [...left, ...Array(fill).fill(0), ...right];
}

function isBlockedIpv6(ip6Raw) {
  const clean = ip6Raw.split('%')[0].toLowerCase();
  const w = expandIpv6Words(clean);
  if (!w) return false;
  const allZeroPrefix = (n) => w.slice(0, n).every((x) => x === 0);
  // Unspecified (::), loopback (::1), IPv4-compatible (::/96), IPv4-mapped (::ffff:0:0/96)
  if (allZeroPrefix(6)) return true;
  if (allZeroPrefix(5) && w[5] === 0xffff) return true;
  // NAT64 (64:ff9b::/96 and 64:ff9b:1::/48)
  if (w[0] === 0x0064 && w[1] === 0xff9b && w[2] === 0 && w[3] === 0 && w[4] === 0 && w[5] === 0) return true;
  if (w[0] === 0x0064 && w[1] === 0xff9b && w[2] === 0x0001) return true;
  // 6to4 (2002::/16), Teredo (2001:0::/32), Documentation (2001:db8::/32)
  if (w[0] === 0x2002) return true;
  if (w[0] === 0x2001 && (w[1] === 0x0000 || w[1] === 0x0db8)) return true;
  // ULA (fc00::/7), link-local (fe80::/10), multicast (ff00::/8)
  if ((w[0] & 0xfe00) === 0xfc00) return true;
  if ((w[0] & 0xffc0) === 0xfe80) return true;
  if ((w[0] & 0xff00) === 0xff00) return true;
  return false;
}

export function isBlockedIpHost(host) {
  const norm = String(host || '').toLowerCase().replace(/\.+$/, '');
  if (BLOCKED_HOSTS.has(norm) || norm.endsWith('.localhost')) return true;
  const v4 = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(norm);
  if (v4 && isBlockedIpv4(Number(v4[1]), Number(v4[2]))) return true;
  const bare = norm.startsWith('[') && norm.endsWith(']') ? norm.slice(1, -1) : norm;
  if (bare.includes(':') && isBlockedIpv6(bare)) return true;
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

export async function validateBrowserUrlAsync(raw, lookupFn = (h) => dns.promises.lookup(h, { all: true })) {
  const validated = validateBrowserUrl(raw);
  const host = new URL(validated).hostname.toLowerCase().replace(/\.+$/, '').replace(/^\[|\]$/g, '');
  if (/^\d{1,3}(\.\d{1,3}){3}$/.test(host) || host.includes(':')) return validated;
  const addrs = await lookupFn(host);
  for (const rec of addrs || []) {
    const addr = typeof rec === 'string' ? rec : rec?.address;
    if (addr && isBlockedIpHost(addr)) {
      throw new Error(`Refusing to open host "${host}" resolving to private/metadata address "${addr}".`);
    }
  }
  return validated;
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
