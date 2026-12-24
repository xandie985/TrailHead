/**
 * Runs the golden fixtures in spec/fixtures, which the Python reference generated.
 *
 * Fixtures use snake_case names and the app uses camelCase, so keys are converted before they
 * are compared. Tolerances are looked up by the original key, as the spec describes.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

export type Json = null | boolean | number | string | Json[] | { [key: string]: Json };

interface Case {
  name: string;
  function: string;
  input: never;
  expected: Json;
}

export interface Fixture {
  tolerances: Record<string, number>;
  constants: Record<string, Json>;
  shared: never;
  cases: Case[];
}

/** Takes a case's input and the fixture's shared data, returns a value shaped like `expected`. */
// biome-ignore lint/suspicious/noExplicitAny: each adapter narrows its own fixture input
export type Evaluator = (input: any, shared: any) => unknown;

/** Reads a file by its path from the repository root. */
export const readRepoFile = (path: string) =>
  readFileSync(join(import.meta.dirname, '../../..', path));

export function loadFixture(area: string): Fixture {
  return JSON.parse(readRepoFile(`spec/fixtures/${area}.json`).toString('utf8')) as Fixture;
}

const camel = (key: string): string =>
  key.replace(/_([a-z0-9])/g, (_, letter: string) => letter.toUpperCase());

function toleranceFor(key: string, tolerances: Record<string, number>): number {
  if (key in tolerances) return tolerances[key]!;
  const suffix = Object.keys(tolerances).find((k) => k.startsWith('_') && key.endsWith(k));
  return tolerances[suffix ?? 'default']!;
}

function compare(
  actual: unknown,
  expected: Json,
  tolerances: Record<string, number>,
  key: string,
  where: string,
): void {
  if (Array.isArray(expected)) {
    expect(Array.isArray(actual), `${where} is an array`).toBe(true);
    const items = actual as unknown[];
    expect(items.length, `${where}.length`).toBe(expected.length);
    for (const [i, e] of expected.entries()) {
      compare(items[i], e, tolerances, key, `${where}[${i}]`);
    }
  } else if (expected !== null && typeof expected === 'object') {
    expect(actual !== null && typeof actual === 'object', `${where} is an object`).toBe(true);
    const fields = actual as Record<string, unknown>;
    expect(Object.keys(fields).sort(), where).toEqual(Object.keys(expected).map(camel).sort());
    for (const [name, value] of Object.entries(expected)) {
      compare(fields[camel(name)], value, tolerances, name, `${where}.${name}`);
    }
  } else if (typeof expected === 'number') {
    expect(typeof actual, where).toBe('number');
    const limit =
      Number.isInteger(expected) && Number.isInteger(actual) ? 0 : toleranceFor(key, tolerances);
    const error = Math.abs((actual as number) - expected);
    expect(error <= limit, `${where}: got ${actual}, expected ${expected} ± ${limit}`).toBe(true);
  } else {
    expect(actual, where).toBe(expected);
  }
}

/** Declares one test per fixture case, plus one that checks the constants. */
export function goldenSuite(
  area: string,
  constants: Record<string, unknown>,
  evaluators: Record<string, Evaluator>,
): void {
  const fixture = loadFixture(area);
  describe(`golden: ${area}`, () => {
    it('uses the same constants', () => {
      expect(constants).toEqual(fixture.constants);
    });
    it.each(fixture.cases.map((c) => [c.name, c] as const))('%s', (_, c) => {
      const evaluate = evaluators[c.function];
      if (!evaluate) throw new Error(`no evaluator for ${c.function}`);
      const actual = evaluate(c.input, fixture.shared);
      compare(actual, c.expected, fixture.tolerances, 'default', c.name);
    });
  });
}
