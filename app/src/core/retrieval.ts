/**
 * Lexical (BM25) retrieval over the first-aid guide, with abstention, and red-flag detection.
 * See section 8 of spec/algorithms.md.
 */
import data from './retrieval-data.json';

export const K1 = 1.2;
export const B = 0.75;
export const MIN_SCORE = 3.5;
export const MIN_COVERAGE = 0.1;
/** Floor for short queries fully covered by one section, such as "tourniquet". */
export const FULL_MATCH_MIN_SCORE = 3;
/** Runners-up must score at least this fraction of the best section to be listed. */
export const RELATIVE_CUTOFF = 0.5;
export const TITLE_WEIGHT = 3;
export const RED_FLAG_WEIGHT = 2;

// The patterns are Python regexes, where \b, \d and \w are Unicode-aware.
const WORD = '[\\p{L}\\p{N}_]';
const PYTHON_CLASSES: Record<string, string> = {
  b: `(?:(?<!${WORD})(?=${WORD})|(?<=${WORD})(?!${WORD}))`,
  d: '\\p{Nd}',
  w: WORD,
};

const pythonRegex = (pattern: string, flags = ''): RegExp =>
  new RegExp(
    pattern.replace(/\\([bdw])/g, (_, c: string) => PYTHON_CLASSES[c]!),
    `u${flags}`,
  );

const STOP_WORDS: ReadonlySet<string> = new Set(data.stop_words);
const SYNONYMS = data.synonyms.map(
  ([pattern, expansion]) => [pythonRegex(pattern!), expansion!] as const,
);
const RED_FLAGS = data.red_flag_patterns.map((pattern) => pythonRegex(pattern));

const APOSTROPHES = /['\u2019]/g;
const THOUSANDS = pythonRegex(String.raw`(?<=\d)[,.](?=\d{3}\b)`, 'g');
// Python's whitespace, which differs from JavaScript's \s.
// biome-ignore lint/suspicious/noControlCharactersInRegex: Python splits on \x1c-\x1f too
const WHITESPACE = /[\p{White_Space}\x1c-\x1f]+/gu;

/** Lower-case, drop apostrophes and thousands separators, collapse whitespace. */
export function normalise(text: string): string {
  return text
    .toLowerCase()
    .replace(APOSTROPHES, '')
    .replace(THOUSANDS, '')
    .replace(WHITESPACE, ' ')
    .replace(/^ | $/g, '');
}

/** Very light suffix stripping; only needs to make query and guide forms agree. */
export function stem(input: string): string {
  let word = input;
  if (word.length > 4 && word.endsWith('ies')) {
    word = `${word.slice(0, -3)}y`;
  } else if (word.length > 3 && word.endsWith('s') && !/(ss|us|is)$/.test(word)) {
    word = word.slice(0, -1);
  }
  for (const suffix of word.endsWith('eed') ? ['ing'] : ['ing', 'ed']) {
    if (word.length > suffix.length + 2 && word.endsWith(suffix)) {
      word = word.slice(0, -suffix.length);
      const last = word.at(-1)!;
      if (last === word.at(-2) && 'bdgmnprt'.includes(last)) word = word.slice(0, -1);
      break;
    }
  }
  return word.length > 3 && word.endsWith('e') ? word.slice(0, -1) : word;
}

/** Stemmed content words. */
export function tokenize(text: string): string[] {
  const words = normalise(text).match(/[a-z0-9]+/g) ?? [];
  return words.filter((w) => w.length > 1 && !STOP_WORDS.has(w)).map(stem);
}

/** Unique query tokens, plus guide vocabulary for any lay phrases found. */
export function expandQuery(query: string): string[] {
  const text = normalise(query);
  const extra = SYNONYMS.filter(([pattern]) => pattern.test(text)).map(
    ([, expansion]) => expansion,
  );
  return [...new Set(tokenize([text, ...extra].join(' ')))];
}

/** True if the text describes something that needs emergency services. Favours false alarms. */
export function isRedFlag(text: string): boolean {
  const normalised = normalise(text);
  return RED_FLAGS.some((flag) => flag.test(normalised));
}

export interface SearchSection {
  readonly id: string;
  readonly title: string;
  readonly text: string;
  readonly steps: readonly string[];
  readonly redFlags: readonly string[];
}

export interface Hit<S extends SearchSection = SearchSection> {
  readonly section: S;
  readonly score: number;
}

export interface Bm25Options {
  readonly useSynonyms?: boolean;
  readonly minScore?: number;
  readonly minCoverage?: number;
}

function documentTerms(section: SearchSection): Map<string, number> {
  const counts = new Map<string, number>();
  const fields: [text: string, weight: number][] = [
    [section.title, TITLE_WEIGHT],
    [section.redFlags.join(' '), RED_FLAG_WEIGHT],
    [section.text, 1],
    [section.steps.join(' '), 1],
  ];
  for (const [text, weight] of fields) {
    for (const term of tokenize(text)) counts.set(term, (counts.get(term) ?? 0) + weight);
  }
  return counts;
}

export class Bm25Index<S extends SearchSection = SearchSection> {
  readonly sections: readonly S[];
  private readonly useSynonyms: boolean;
  private readonly minScore: number;
  private readonly minCoverage: number;
  private readonly termCounts: Map<string, number>[];
  private readonly lengths: number[];
  private readonly avgLength: number;
  private readonly idf = new Map<string, number>();
  private readonly unknownIdf: number;

  constructor(sections: readonly S[], options: Bm25Options = {}) {
    if (sections.length === 0) throw new RangeError('cannot index an empty guide');
    this.sections = [...sections];
    this.useSynonyms = options.useSynonyms ?? true;
    this.minScore = options.minScore ?? MIN_SCORE;
    this.minCoverage = options.minCoverage ?? MIN_COVERAGE;
    this.termCounts = this.sections.map(documentTerms);
    this.lengths = this.termCounts.map((counts) => {
      let sum = 0;
      for (const n of counts.values()) sum += n;
      return sum;
    });
    const total = this.sections.length;
    this.avgLength = this.lengths.reduce((sum, n) => sum + n, 0) / total;
    const docFreq = new Map<string, number>();
    for (const counts of this.termCounts) {
      for (const term of counts.keys()) docFreq.set(term, (docFreq.get(term) ?? 0) + 1);
    }
    for (const [term, n] of docFreq) {
      this.idf.set(term, Math.log(1 + (total - n + 0.5) / (n + 0.5)));
    }
    this.unknownIdf = Math.log(1 + (total + 0.5) / 0.5);
  }

  queryTokens(query: string): string[] {
    return this.useSynonyms ? expandQuery(query) : [...new Set(tokenize(query))];
  }

  /** BM25 score of section number `doc` for unique query tokens. */
  score(tokens: readonly string[], doc: number): number {
    const counts = this.termCounts[doc]!;
    const lengthNorm = K1 * (1 - B + (B * this.lengths[doc]!) / this.avgLength);
    let sum = 0;
    for (const token of tokens) {
      const tf = counts.get(token);
      if (tf !== undefined) sum += (this.idf.get(token)! * tf * (K1 + 1)) / (tf + lengthNorm);
    }
    return sum;
  }

  /** Idf-weighted share of the unique query tokens found in section number `doc`. */
  coverage(tokens: readonly string[], doc: number): number {
    let found = 0;
    let total = 0;
    for (const token of tokens) {
      const weight = this.idf.get(token) ?? this.unknownIdf;
      total += weight;
      if (this.termCounts[doc]!.has(token)) found += weight;
    }
    return found / total;
  }

  /** Best sections first, or [] when the query does not look covered by the guide. */
  search(query: string, k = 3): Hit<S>[] {
    const tokens = this.queryTokens(query);
    if (tokens.length === 0 || k < 1) return [];
    const scored = this.sections
      .map((section, doc) => ({ section, doc, score: this.score(tokens, doc) }))
      .sort((a, b) => b.score - a.score || a.doc - b.doc);
    const top = scored[0]!;
    const coverage = this.coverage(tokens, top.doc);
    const fullMatch = coverage === 1 && top.score >= Math.min(FULL_MATCH_MIN_SCORE, this.minScore);
    if (!fullMatch && (top.score < this.minScore || coverage < this.minCoverage)) return [];
    return scored
      .slice(0, k)
      .filter((hit) => hit.score >= RELATIVE_CUTOFF * top.score)
      .map(({ section, score }) => ({ section, score }));
  }
}
