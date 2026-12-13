import { useResolvedTheme } from '../theme';
import type { ResolvedTheme } from '../theme';

/**
 * Plotly can't read CSS variables, so chart colours come from the resolved
 * theme. Values mirror the gray tokens in index.css.
 */
export interface ChartTheme {
  gridColor: string;
  textColor: string;
  hoverTextColor: string;
  hoverBackground: string;
  hoverBorder: string;
}

const CHART_THEMES: Record<ResolvedTheme, ChartTheme> = {
  light: {
    gridColor: '#f3f4f6',
    textColor: '#444444',
    hoverTextColor: '#111827',
    hoverBackground: 'rgba(255, 255, 255, 0.95)',
    hoverBorder: '#e5e7eb',
  },
  dark: {
    gridColor: '#262f3b',
    textColor: '#c4cad3',
    hoverTextColor: '#edf0f4',
    hoverBackground: 'rgba(26, 33, 43, 0.95)',
    hoverBorder: '#333c4a',
  },
};

export function useChartTheme(): ChartTheme {
  return CHART_THEMES[useResolvedTheme()];
}
