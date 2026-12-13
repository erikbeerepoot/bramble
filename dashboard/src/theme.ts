import { useSyncExternalStore } from 'react';

/**
 * Theme preference store.
 *
 * The preference ('system' | 'light' | 'dark') is kept in localStorage; the
 * resolved theme is applied as a `dark` class on <html>. index.html runs the
 * same resolution inline before first paint so there's no flash of the wrong
 * theme. Keep THEME_STORAGE_KEY in sync with that script.
 */
export type ThemePreference = 'system' | 'light' | 'dark';
export type ResolvedTheme = 'light' | 'dark';

export const THEME_STORAGE_KEY: string = 'bramble-theme';

const darkQuery: MediaQueryList = window.matchMedia('(prefers-color-scheme: dark)');
const listeners: Set<() => void> = new Set();

function readPreference(): ThemePreference {
  const stored: string | null = localStorage.getItem(THEME_STORAGE_KEY);
  return stored === 'light' || stored === 'dark' ? stored : 'system';
}

let preference: ThemePreference = readPreference();

function resolve(themePreference: ThemePreference): ResolvedTheme {
  if (themePreference === 'system') {
    return darkQuery.matches ? 'dark' : 'light';
  }
  return themePreference;
}

let resolvedTheme: ResolvedTheme = resolve(preference);

function apply(): void {
  resolvedTheme = resolve(preference);
  document.documentElement.classList.toggle('dark', resolvedTheme === 'dark');
  listeners.forEach((listener) => listener());
}

darkQuery.addEventListener('change', () => {
  if (preference === 'system') {
    apply();
  }
});

export function setThemePreference(next: ThemePreference): void {
  preference = next;
  if (next === 'system') {
    localStorage.removeItem(THEME_STORAGE_KEY);
  } else {
    localStorage.setItem(THEME_STORAGE_KEY, next);
  }
  apply();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useThemePreference(): ThemePreference {
  return useSyncExternalStore(subscribe, () => preference);
}

export function useResolvedTheme(): ResolvedTheme {
  return useSyncExternalStore(subscribe, () => resolvedTheme);
}

// Make sure the class matches the store even if the inline script didn't run.
apply();
