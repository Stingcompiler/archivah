// ARCHITECTURE 5.3: JavaScript of the first opening under 200 KB compressed. 5.4: nothing from other hosts.
import { readdirSync, readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";

const LIMIT_KB = 200;
const html = readFileSync("out/index.html", "utf8");
const scripts = [...new Set([...html.matchAll(/<script[^>]+src="([^"]+)"[^>]*>/g)]
  .filter(([tag]) => !/nomodule/i.test(tag)).map(([, src]) => src))];
const kb = scripts.reduce((sum, src) => sum + gzipSync(readFileSync(`out${src}`)).length, 0) / 1024;
console.log(`first opening: ${kb.toFixed(1)} KB of JavaScript, limit ${LIMIT_KB}`);
if (!scripts.length || kb > LIMIT_KB) throw new Error("JavaScript budget exceeded");

for (const file of readdirSync("out", { recursive: true })) {
  if (!/\.(html|css)$/.test(file)) continue;
  const outside = readFileSync(`out/${file}`, "utf8").match(/(?:src|href)="https?:\/\/[^"]+|url\(["']?https?:[^)]+/g);
  if (outside) throw new Error(`${file} loads from another host: ${outside[0]}`);
}
