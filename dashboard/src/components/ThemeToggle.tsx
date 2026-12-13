import { Monitor, Moon, Sun } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { setThemePreference, useThemePreference } from '../theme';
import type { ThemePreference } from '../theme';

const NEXT_PREFERENCE: Record<ThemePreference, ThemePreference> = {
  system: 'light',
  light: 'dark',
  dark: 'system',
};

const PREFERENCE_ICON: Record<ThemePreference, LucideIcon> = {
  system: Monitor,
  light: Sun,
  dark: Moon,
};

const PREFERENCE_LABEL: Record<ThemePreference, string> = {
  system: 'System theme',
  light: 'Light theme',
  dark: 'Dark theme',
};

/** Header button cycling System → Light → Dark. */
function ThemeToggle() {
  const preference: ThemePreference = useThemePreference();
  const Icon: LucideIcon = PREFERENCE_ICON[preference];
  const nextLabel: string = PREFERENCE_LABEL[NEXT_PREFERENCE[preference]];

  return (
    <button
      type="button"
      onClick={() => setThemePreference(NEXT_PREFERENCE[preference])}
      className="p-1.5 rounded hover:bg-white/10 transition-colors"
      title={`${PREFERENCE_LABEL[preference]} (click for ${nextLabel.toLowerCase()})`}
      aria-label={`${PREFERENCE_LABEL[preference]}. Switch to ${nextLabel.toLowerCase()}`}
    >
      <Icon className="w-4 h-4" />
    </button>
  );
}

export default ThemeToggle;
