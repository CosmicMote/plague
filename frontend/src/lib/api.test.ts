import { afterEach, describe, expect, it } from "vitest";
import { appUrl, basePath } from "./api";

function setBase(href: string | null): void {
  document.head.querySelector("base")?.remove();
  if (href === null) return;
  const b = document.createElement("base");
  b.href = href;
  document.head.prepend(b);
}

describe("base path", () => {
  afterEach(() => setBase(null));

  it("is empty at the root (no <base>, as on the Vite dev server)", () => {
    expect(basePath()).toBe("");
    expect(appUrl("/api/meta")).toBe("/api/meta");
  });

  it("follows the <base href> the server injects behind a proxy prefix", () => {
    setBase("/plague/");
    expect(basePath()).toBe("/plague");
    expect(appUrl("/ws/sim")).toBe("/plague/ws/sim");
    setBase("/");
    expect(appUrl("/api/meta")).toBe("/api/meta");
  });
});
