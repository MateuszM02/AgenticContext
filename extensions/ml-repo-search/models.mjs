// Model profiles for RepoRadar semantic search (ported from AppForge/server/src/models.ts).
export const ENCODERS = {
  minilm: { id: 'Xenova/all-MiniLM-L6-v2', kind: 'embed', mb: 23, pooling: 'mean' },
  'granite-small': { id: 'onnx-community/granite-embedding-small-english-r2-ONNX', kind: 'embed', mb: 97, pooling: 'cls' },
  'gte-rerank-modernbert': { id: 'Alibaba-NLP/gte-reranker-modernbert-base', kind: 'rerank', mb: 151, readme: false, weight: 1, scale: 'minmax' },
  'zerank-1-small': {
    id: 'zerank-1-small',
    kind: 'rerank',
    mb: 1107,
    readme: false,
    yes: 'Yes',
    weight: 0.35,
    gguf: { uri: 'hf:keisuke-miyako/zerank-1-small-gguf-q4_k_m/zerank-1-small-Q4_k_m.gguf', file: 'zerank-1-small-Q4_k_m.gguf' },
  },
  'zerank-2': {
    id: 'zerank-2',
    kind: 'rerank',
    mb: 2497,
    readme: false,
    yes: 'Yes',
    weight: 0.35,
    gguf: { uri: 'hf:keisuke-miyako/zerank-2-gguf-q4_k_m/zerank-2-Q4_k_m.gguf', file: 'zerank-2-Q4_k_m.gguf' },
  },
};

export const PROFILES = {
  small: { embed: 'minilm', rerank: 'gte-rerank-modernbert', poolSize: 500, rerankPool: 150, quality: 0.58 },
  balanced: { embed: 'granite-small', rerank: 'zerank-1-small', poolSize: 1000, rerankPool: 150, quality: 0.69 },
  best: { embed: 'granite-small', rerank: 'zerank-2', poolSize: 1000, rerankPool: 150, quality: 0.74 },
};

import path from 'node:path';

export function resolveProfile(name = 'balanced', modelsDir = '') {
  const key = Object.hasOwn(PROFILES, name) ? name : 'balanced';
  const p = PROFILES[key];
  const embedModel = { ...ENCODERS[p.embed] };
  const rawRerank = ENCODERS[p.rerank];
  const rerankModel = rawRerank.gguf
    ? {
        ...rawRerank,
        ggufSource: rawRerank.gguf,
        gguf: modelsDir ? path.join(modelsDir, rawRerank.gguf.file) : rawRerank.gguf.file,
      }
    : { ...rawRerank };
  return {
    profile: key,
    ...p,
    rerankWeight: rawRerank.weight ?? 1,
    embedModel,
    rerankModel,
  };
}
