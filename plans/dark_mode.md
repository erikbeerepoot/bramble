# Dashboard Dark Mode

## Goal
Dark theme for the dashboard that follows the OS setting by default, with a
manual override (System / Light / Dark) remembered per browser.

## Current state
- No dark mode: Tailwind 3, no `darkMode` config, zero `dark:` classes.
- ~720 colour classes across 26 components; ~440 are neutrals
  (`gray-*`, `white`, `surface-*`), the rest accent tints (`red-50`,
  `emerald-600`, ...). 28 inline hex values, 2 Plotly charts with
  hardcoded grid colours.

## Approach: theme tokens, not `dark:` everywhere
Adding `dark:` variants to ~720 classes is noisy and drifts as new UI is
added. Instead, make the palette itself theme-aware:

- `darkMode: 'class'`; a `dark` class on `<html>` switches themes.
- Tailwind colours that carry the theme (`gray`, `surface`, and the light
  tint levels of accent colours) are defined as CSS variables
  (`rgb(var(--gray-100) / <alpha-value>)`). `:root` holds light values,
  `.dark` holds dark values. Existing classes keep working unchanged.
- `white`/`black` stay literal (e.g. `text-white` on green buttons must stay
  white). The 24 `bg-white` panels move to `bg-surface-card`.
- New code needs no special care: use the normal classes, both themes work.

## Increments (each shippable)
1. **Infrastructure + neutrals + toggle** — CSS variables for `gray` and
   `surface`, `bg-white` → `bg-surface-card`, theme toggle in header,
   `localStorage` persistence, inline script in `index.html` to avoid a
   flash of the wrong theme. Most of the UI becomes usable in dark.
2. **Accent tints** — theme the 50–200 levels and 600–700 text levels of the
   accent colours in use (red, green, emerald, amber, blue, yellow) so
   alerts and badges read well on dark.
3. **Charts + inline hex** — `useTheme()` hook feeds Plotly grid/font/hover
   colours; replace remaining inline hex with tokens.

## Out of scope
- Per-user theme stored on the hub (browser `localStorage` is enough).
- iOS app.
