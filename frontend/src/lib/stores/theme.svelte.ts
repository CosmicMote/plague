/** Light/dark theme. An explicit choice is saved in localStorage; with no saved choice the OS
 * preference is used. index.html applies the same rule before first paint to avoid a flash. */

export type Theme = "light" | "dark";

export const THEME_KEY = "plague.theme";

function saved(): Theme | null {
  try {
    const v = localStorage.getItem(THEME_KEY);
    return v === "light" || v === "dark" ? v : null;
  } catch {
    return null;
  }
}

function systemTheme(): Theme {
  return typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function apply(t: Theme) {
  if (typeof document !== "undefined") document.documentElement.dataset.theme = t;
}

export class ThemeStore {
  current = $state<Theme>(saved() ?? systemTheme());

  constructor() {
    apply(this.current);
    // Follow OS changes only while the user hasn't picked a theme.
    if (typeof matchMedia === "function") {
      matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", () => {
        if (saved() === null) this.set(systemTheme(), false);
      });
    }
  }

  set(t: Theme, remember = true) {
    this.current = t;
    apply(t);
    if (remember) {
      try {
        localStorage.setItem(THEME_KEY, t);
      } catch {
        // storage unavailable (private mode etc.): the choice lasts for this page only
      }
    }
  }

  toggle() {
    this.set(this.current === "dark" ? "light" : "dark");
  }
}

export const theme = new ThemeStore();
