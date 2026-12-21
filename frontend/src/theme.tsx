import {
  createDarkTheme,
  createLightTheme,
  FluentProvider,
} from "@fluentui/react-components";
import type { BrandVariants, Theme } from "@fluentui/react-components";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

const brand: BrandVariants = {
  10: "#080300", 20: "#2b1409", 30: "#451f0f", 40: "#5a2813", 50: "#703117",
  60: "#873b1b", 70: "#9f451f", 80: "#b4532a", 90: "#c26238", 100: "#cd7248",
  110: "#d8835a", 120: "#e1946e", 130: "#e9a684", 140: "#f0b99d", 150: "#f6ccb7", 160: "#fbe0d2",
};

const light: Theme = {
  ...createLightTheme(brand),
  fontFamilyBase: 'Inter, "Segoe UI Variable", "Segoe UI", system-ui, sans-serif',
};
const dark: Theme = {
  ...createDarkTheme(brand),
  fontFamilyBase: 'Inter, "Segoe UI Variable", "Segoe UI", system-ui, sans-serif',
};

export type ThemeMode = "light" | "dark";

interface ThemeContextValue {
  mode: ThemeMode;
  setMode: (mode: ThemeMode) => void;
  toggle: () => void;
}

const ThemeContext = createContext<ThemeContextValue>({
  mode: "light",
  setMode: () => undefined,
  toggle: () => undefined,
});

export const useThemeMode = () => useContext(ThemeContext);

function initialMode(): ThemeMode {
  const saved = window.localStorage.getItem("coworker-theme");
  if (saved === "light" || saved === "dark") return saved;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function ThemeRoot({ children }: { children: ReactNode }) {
  const [mode, setModeState] = useState<ThemeMode>(initialMode);

  useEffect(() => {
    document.documentElement.dataset.theme = mode;
    window.localStorage.setItem("coworker-theme", mode);
  }, [mode]);

  const setMode = useCallback((next: ThemeMode) => setModeState(next), []);
  const toggle = useCallback(() => setModeState((m) => (m === "dark" ? "light" : "dark")), []);
  const value = useMemo(() => ({ mode, setMode, toggle }), [mode, setMode, toggle]);

  return (
    <ThemeContext.Provider value={value}>
      <FluentProvider theme={mode === "dark" ? dark : light} style={{ height: "100%", background: "transparent" }}>
        {children}
      </FluentProvider>
    </ThemeContext.Provider>
  );
}
