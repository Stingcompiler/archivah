import { readdirSync, readFileSync } from "node:fs";
import { expect, test } from "vitest";

// R19: no colour or size is written outside design/tokens.css.
test("components use design tokens only", () => {
  const found: string[] = [];
  for (const file of readdirSync("src", { recursive: true, encoding: "utf8" })) {
    if (!file.endsWith(".tsx")) continue;
    // themeColor is the one exception: a meta tag cannot read a variable (B5).
    const text = readFileSync(`src/${file}`, "utf8").replace(/themeColor: "#0F2B2D"/, "");
    for (const match of text.matchAll(/#[0-9a-f]{3,8}\b|\brgba?\(|\b\w+-\[[^\]]+\]|style=\{/gi)) found.push(`${file}: ${match[0]}`);
  }
  expect(found).toEqual([]);
});
