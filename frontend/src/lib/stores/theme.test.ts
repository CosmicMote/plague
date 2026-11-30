import { beforeEach, describe, expect, it } from "vitest";
import { THEME_KEY, ThemeStore } from "./theme.svelte";

describe("ThemeStore", () => {
  beforeEach(() => {
    localStorage.clear();
    delete document.documentElement.dataset.theme;
  });

  it("defaults to light when nothing is saved and the OS preference is unknown", () => {
    const t = new ThemeStore();
    expect(t.current).toBe("light");
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  it("toggle applies the theme and remembers it", () => {
    new ThemeStore().toggle();
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(localStorage.getItem(THEME_KEY)).toBe("dark");
    expect(new ThemeStore().current).toBe("dark"); // e.g. after a reload
  });

  it("ignores junk in storage", () => {
    localStorage.setItem(THEME_KEY, "purple");
    expect(new ThemeStore().current).toBe("light");
  });
});
