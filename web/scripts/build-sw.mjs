// Bundles the service worker with the list of every file the app needs offline.
import { build } from "esbuild";
import { getManifest } from "workbox-build";

const { manifestEntries, count, size, warnings } = await getManifest({
  globDirectory: "out",
  // Pages, code, styles, fonts, icons. The .txt files are what Next loads when moving between pages.
  globPatterns: ["**/*.{html,js,css,woff2,txt,svg,png,ico,webmanifest}"],
  globIgnores: ["og-image.png", "preview/**", "pay/**", "sw.js"],
  dontCacheBustURLsMatching: /_next\/static\//,
});
if (warnings.length) throw new Error(warnings.join("\n"));
await build({
  entryPoints: ["src/sw.ts"],
  outfile: "out/sw.js",
  bundle: true,
  minify: true,
  format: "iife",
  target: "es2022",
  tsconfig: "tsconfig.json",
  define: { "self.__WB_MANIFEST": JSON.stringify(manifestEntries), "process.env.NODE_ENV": '"production"' },
});
console.log(`service worker: ${count} files, ${Math.round(size / 1024)} KB kept on the device`);
