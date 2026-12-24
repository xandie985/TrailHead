import { describe, expect, it } from 'vitest';
import {
  B,
  Bm25Index,
  expandQuery,
  FULL_MATCH_MIN_SCORE,
  isRedFlag,
  K1,
  MIN_COVERAGE,
  MIN_SCORE,
  normalise,
  RED_FLAG_WEIGHT,
  RELATIVE_CUTOFF,
  stem,
  TITLE_WEIGHT,
  tokenize,
} from '../../src/core/retrieval';
import data from '../../src/core/retrieval-data.json';
import { goldenSuite, loadFixture } from './golden';

interface Row {
  id: string;
  title: string;
  text: string;
  steps: string[];
  red_flags: string[];
}

const index = new Bm25Index(
  (loadFixture('retrieval').shared as { sections: Row[] }).sections.map(
    ({ red_flags, ...section }) => ({ ...section, redFlags: red_flags }),
  ),
);

goldenSuite(
  'retrieval',
  {
    K1,
    B,
    MIN_SCORE,
    MIN_COVERAGE,
    FULL_MATCH_MIN_SCORE,
    RELATIVE_CUTOFF,
    TITLE_WEIGHT,
    RED_FLAG_WEIGHT,
    ...data,
  },
  {
    stem: ({ words }: { words: string[] }) => ({ stems: words.map(stem) }),
    tokenize: ({ text }: { text: string }) => ({
      normalised: normalise(text),
      tokens: tokenize(text),
      expanded: expandQuery(text),
    }),
    search: ({ query }: { query: string }) => {
      const tokens = index.queryTokens(query);
      const scores = index.sections.map((_, i) => index.score(tokens, i));
      const top = scores.indexOf(Math.max(...scores));
      return {
        tokens,
        scores,
        topCoverage: tokens.length ? index.coverage(tokens, top) : 0,
        hits: index.search(query).map((h) => ({ id: h.section.id, score: h.score })),
        redFlag: isRedFlag(query),
      };
    },
  },
);

describe('retrieval beyond the fixtures', () => {
  it('rejects an empty guide', () => {
    expect(() => new Bm25Index([])).toThrow(RangeError);
  });

  it('limits hits and can switch synonyms off', () => {
    expect(index.search('tourniquet', 0)).toEqual([]);
    expect(index.search('deep cut bleeding a lot', 1)).toHaveLength(1);
    const plain = new Bm25Index(index.sections, { useSynonyms: false });
    expect(plain.queryTokens('adder')).toEqual(['adder']);
  });

  it('treats word boundaries and digits as Python does', () => {
    // In JavaScript's ASCII \b there would be a boundary between an accented letter and "bee".
    expect(expandQuery('ébee')).not.toContain('sting');
    expect(expandQuery('éshock')).toEqual(['shock']);
    expect(isRedFlag('éshock')).toBe(false);
    expect(normalise('٣,500 m')).toBe('٣500 m');
    expect(expandQuery('heat stroke')).not.toContain('speech');
  });
});
