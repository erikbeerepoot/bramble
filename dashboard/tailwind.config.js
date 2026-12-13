/**
 * Theme-aware colours are CSS variables (see src/index.css), so existing
 * classes like `text-gray-700` switch automatically when `<html>` has the
 * `dark` class. Values are space-separated RGB so opacity modifiers work.
 */
const themed = (name) => `rgb(var(--${name}) / <alpha-value>)`;
const grayScale = Object.fromEntries(
  [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950].map((shade) => [
    shade,
    themed(`gray-${shade}`),
  ])
);

/**
 * Accent shades themed per utility: tints used as backgrounds and borders
 * darken in dark mode, text shades lighten. Solid button colours
 * (e.g. bg-red-600) are deliberately left alone.
 */
const ACCENTS = ['red', 'amber', 'emerald', 'green', 'blue', 'yellow'];
const themedShades = (utility, colors, shades) =>
  Object.fromEntries(
    colors.map((color) => [
      color,
      Object.fromEntries(shades.map((shade) => [shade, themed(`${utility}-${color}-${shade}`)])),
    ])
  );

/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      backgroundColor: themedShades('bg', ACCENTS, [50, 100, 200]),
      borderColor: themedShades('border', ACCENTS, [200, 300]),
      textColor: themedShades('text', [...ACCENTS, 'bramble'], [600, 700, 800]),
      colors: {
        gray: grayScale,
        bramble: {
          50: '#f0fdf4',
          100: '#dcfce7',
          200: '#bbf7d0',
          300: '#86efac',
          400: '#4ade80',
          500: '#22c55e',
          600: '#16a34a',
          700: '#15803d',
          800: '#166534',
          900: '#14532d',
        },
        brand: {
          DEFAULT: '#4a7c59',
          light: '#5a9c6d',
          dark: '#3d6849',
        },
        status: {
          online: '#22c55e',
          offline: '#9ca3af',
          error: '#ef4444',
          warning: '#f59e0b',
          degraded: '#f97316',
        },
        surface: {
          DEFAULT: themed('surface'),
          card: themed('surface-card'),
          muted: themed('surface-muted'),
        },
      },
    },
  },
  plugins: [],
};
