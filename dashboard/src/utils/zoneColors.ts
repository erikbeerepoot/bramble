/**
 * Curated zone colour palette.
 *
 * Every colour has at least 3:1 contrast against both a white background and
 * a near-black (gray-900) background, so zone markers stay visible in light
 * mode and a future dark mode. Zone colours are used for markers (dots,
 * borders, tints) only, never as text colour.
 */
export interface ZoneColor {
  name: string;
  hex: string;
}

export const ZONE_COLORS: ZoneColor[] = [
  { name: 'Green', hex: '#16a34a' },
  { name: 'Teal', hex: '#0d9488' },
  { name: 'Sky', hex: '#0284c7' },
  { name: 'Blue', hex: '#2563eb' },
  { name: 'Purple', hex: '#9333ea' },
  { name: 'Pink', hex: '#db2777' },
  { name: 'Red', hex: '#dc2626' },
  { name: 'Orange', hex: '#ea580c' },
  { name: 'Gold', hex: '#a16207' },
  { name: 'Slate', hex: '#64748b' },
];

export const DEFAULT_ZONE_COLOR: string = ZONE_COLORS[0].hex;
