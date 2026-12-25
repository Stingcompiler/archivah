// ARCHITECTURE 5.3: JavaScript of the first opening under 200 KB compressed. 5.4: nothing from other hosts.
import { readdirSync, readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";

const LIMIT_KB = 200;
const sizes = readdirSync("out", { recursive: true, encoding: "utf8" })
  .filter((f) => f.endsWith("index.html") && !f.startsWith("preview")).map((page) => {
    const html = readFileSync(`out/${page}`, "utf8");
    const scripts = [...new Set([...html.matchAll(/<script[^>]+src="([^"]+)"[^>]*>/g)]
      .filter(([tag]) => !/nomodule/i.test(tag)).map(([, src]) => src))];
    if (!scripts.length) throw new Error(`${page} has no scripts`);
    return [scripts.reduce((sum, src) => sum + gzipSync(readFileSync(`out${src}`)).length, 0) / 1024, page];
  }).sort(([a], [b]) => b - a);
console.log(`heaviest screens: ${sizes.slice(0, 3).map(([kb, page]) => `${page} ${kb.toFixed(1)} KB`).join(", ")}, limit ${LIMIT_KB}`);
if (sizes[0][0] > LIMIT_KB) throw new Error("JavaScript budget exceeded");

for (const file of readdirSync("out", { recursive: true })) {
  if (!/\.(html|css)$/.test(file)) continue;
  const outside = readFileSync(`out/${file}`, "utf8").replace(/<a [^>]*>/g, "").match(/(?:src|href)="https?:\/\/[^"]+|url\(["']?https?:[^)]+/g);
  if (outside) throw new Error(`${file} loads from another host: ${outside[0]}`);
}
