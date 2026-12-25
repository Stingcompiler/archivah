// The payer's page: one HTML file with its code inside, two small fonts, and its own service worker (ARCHITECTURE 5.3, 5.5).
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { build } from "esbuild";
import subsetFont from "subset-font";

const LIMIT_KB = 70;
const out = "out/pay";
mkdirSync(out, { recursive: true });
const common = { bundle: true, minify: true, write: false, target: "es2022", tsconfig: "tsconfig.json", charset: "utf8" };

// 5.4: only the letters in use. Names of organisations may have any Arabic letter, so the whole alphabet stays.
const span = (from, to) => Array.from({ length: to - from + 1 }, (_, i) => String.fromCodePoint(from + i)).join("");
const letters = { arabic: "،؛؟ـ" + span(0x621, 0x652) + span(0x660, 0x66c) + "ٱپچڤگ", latin: span(0x20, 0x7e) + "·×،…«»–" };
const files = {};
for (const [name, weight] of [["text", 400], ["strong", 600]])
  for (const [script, chars] of Object.entries(letters))
    files[`${name}-${script}.woff2`] = await subsetFont(
      readFileSync(`node_modules/@fontsource/ibm-plex-sans-arabic/files/ibm-plex-sans-arabic-${script}-${weight}-normal.woff2`), chars, { targetFormat: "woff2" });
const faces = Object.keys(files).map((f) => `@font-face{font-family:"IBM Plex Sans Arabic";font-weight:${f.startsWith("text") ? 400 : 600};font-display:swap;src:url("/pay/${f}") format("woff2");unicode-range:${f.includes("arabic") ? "U+600-6FF" : "U+20-7E,U+AB,U+B7,U+BB,U+D7,U+2013,U+2026"}}`).join("");

const [style] = (await build({ ...common, entryPoints: ["src/pay/style.css"], outdir: out, external: ["/pay/*"] })).outputFiles;
const [script] = (await build({ ...common, entryPoints: ["src/pay/main.ts"], format: "iife" })).outputFiles;
const code = script.text.replaceAll("</script", "<\\/script");
const html = readFileSync("src/pay/page.html", "utf8")
  .replace("<!--style-->", () => `<style>${faces}${style.text}</style>`).replace("<!--script-->", () => `<script>${code}</script>`);
files["page.html"] = Buffer.from(html);
for (const [name, body] of Object.entries(files)) writeFileSync(`${out}/${name}`, body);

const logos = ["/brand/archivah-logo-horizontal.svg", "/brand/archivah-logo-horizontal-reversed.svg"];
const version = createHash("sha256").update(Buffer.concat(Object.values(files))).digest("hex").slice(0, 12);
await build({ ...common, write: true, entryPoints: ["src/pay/sw.ts"], outfile: `${out}/sw.js`, format: "iife",
  define: { __FILES__: JSON.stringify([...Object.keys(files).map((f) => `/pay/${f}`), ...logos]), __VERSION__: JSON.stringify(version) } });

const weigh = (name, body) => (name.endsWith(".woff2") ? body.length : gzipSync(body).length);
const kb = (Object.entries(files).reduce((sum, [n, b]) => sum + weigh(n, b), 0)
  + ["/favicon.svg", logos[0]].reduce((sum, f) => sum + gzipSync(readFileSync(`out${f}`)).length, 0) + gzipSync(readFileSync(`${out}/sw.js`)).length) / 1024;
console.log(`payer page: ${kb.toFixed(1)} KB in all, limit ${LIMIT_KB}`, Object.fromEntries(Object.entries(files).map(([n, b]) => [n, (weigh(n, b) / 1024).toFixed(1)])));
if (kb > LIMIT_KB) throw new Error("the payer page is too heavy");
