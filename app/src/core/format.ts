/** Up to six significant digits without trailing zeros: 8, 7.5, 0.25. */
export const shortNumber = (value: number): string => String(Number(value.toPrecision(6)));
