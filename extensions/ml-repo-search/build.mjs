// Bundles downloaded RepoRadar upstream/src/lib with headless adapters into dist/headless.mjs.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)));
const upstreamSrc = path.join(root, 'upstream', 'src');
const headless = path.join(root, 'headless');

const redirects = {
  '@prisma/client': path.join(headless, 'prisma-shim.ts'),
  '@/lib/db': path.join(headless, 'prisma-shim.ts'),
  openai: path.join(headless, 'openai-stub.ts'),
  'next/cache': path.join(headless, 'next-cache-stub.ts'),
};

const resolvePlugin = {
  name: 'reporadar-paths',
  setup(b) {
    b.onResolve({ filter: /^(@prisma\/client|@\/lib\/db|openai|next\/cache)$/ }, (args) => ({ path: redirects[args.path] }));
    b.onResolve({ filter: /^@xenova\/transformers$/ }, () => ({ path: '@huggingface/transformers', external: true }));
    b.onResolve({ filter: /^@\// }, async (args) => {
      const r = await b.resolve('./' + args.path.slice(2), { resolveDir: upstreamSrc, kind: args.kind });
      return r.errors.length ? { errors: r.errors } : { path: r.path };
    });
    b.onLoad({ filter: /upstream[\\/]src[\\/].*\.ts$/ }, async (args) => {
      const code = await fs.promises.readFile(args.path, 'utf8');
      return {
        contents: code
          .replaceAll('process.cwd()', '(process.env.APPFORGE_RADAR_DB_DIR || process.cwd())')
          .replaceAll('process.stdout.write(', 'process.stderr.write('),
        loader: 'ts',
      };
    });
  },
};

fs.mkdirSync(path.join(root, 'dist'), { recursive: true });
await build({
  entryPoints: [path.join(headless, 'entry.ts')],
  outfile: path.join(root, 'dist', 'headless.mjs'),
  bundle: true,
  platform: 'node',
  format: 'esm',
  target: 'node22',
  packages: 'external',
  plugins: [resolvePlugin],
  logLevel: 'warning',
  banner: { js: "import { createRequire as __cr } from 'node:module'; const require = __cr(import.meta.url);" },
});
console.log('built dist/headless.mjs');
