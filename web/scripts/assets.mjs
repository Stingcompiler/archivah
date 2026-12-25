// Copies design tokens and brand files into place (B1, B4). The originals are never edited here.
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";

const root = new URL("../../", import.meta.url).pathname;
const web = `${root}web/`;

rmSync(`${web}src/generated`, { recursive: true, force: true });
rmSync(`${web}public`, { recursive: true, force: true });
mkdirSync(`${web}src/generated`, { recursive: true });
mkdirSync(`${web}public/icons`, { recursive: true });

cpSync(`${root}design/tokens.css`, `${web}src/generated/tokens.css`);
for (const name of ["favicon.ico", "favicon.svg", "apple-touch-icon.png", "og-image.png"])
  cpSync(`${root}brand/app/${name}`, `${web}public/${name}`);
for (const name of ["icon-192.png", "icon-512.png", "icon-maskable-192.png", "icon-maskable-512.png"])
  cpSync(`${root}brand/app/${name}`, `${web}public/icons/${name}`);
cpSync(`${root}brand/logo`, `${web}public/brand`, { recursive: true });

const brand = JSON.parse(readFileSync(`${root}brand/app/manifest-icons.json`, "utf8"));
writeFileSync(
  `${web}public/manifest.webmanifest`,
  JSON.stringify({ id: "/", start_url: "/", scope: "/", display: "standalone", ...brand }, null, 2),
);
