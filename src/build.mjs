// Bundles what the Terminal panel imports into panel/vendor/: entry.mjs (xterm.js and its add-ons, package.json's
// dependencies) into xterm.js, an ES module; xterm.js's own stylesheet beside it, as xterm.css; and the licenses of every
// package in them, xterm.LICENSE. Its output is committed, as the panel is served as it is: run `pnpm build` (here, the
// repository's root) after changing a dependency, and commit what changed. CI builds it again and checks nothing did.
import * as esbuild from "esbuild";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const root = path.resolve(import.meta.dirname, "..");
const vendor = path.join(root, "panel", "vendor");
const require = createRequire(path.join(root, "package.json"));
fs.mkdirSync(vendor, { recursive: true });

const built = await esbuild.build({
  entryPoints: [path.join(import.meta.dirname, "entry.mjs")],
  bundle: true,
  minify: true,
  format: "esm",
  target: "es2020",
  outfile: path.join(vendor, "xterm.js"),
  metafile: true,
  legalComments: "none",
  banner: { js: "/* The Terminal panel's terminal: xterm.js and its add-ons, bundled by src/build.mjs. Licenses: xterm.LICENSE */" },
});

const css = require.resolve("@xterm/xterm/css/xterm.css");
fs.writeFileSync(
  path.join(vendor, "xterm.css"),
  "/* xterm.js's own stylesheet (@xterm/xterm/css/xterm.css), copied by src/build.mjs. License: xterm.LICENSE */\n" +
    fs.readFileSync(css, "utf8"),
);

const packages = new Set();
for (const file of Object.keys(built.metafile.inputs)) {
  const at = file.lastIndexOf("node_modules/");
  if (at < 0) continue;
  const parts = file.slice(at + "node_modules/".length).split("/");
  packages.add(file.slice(0, at) + "node_modules/" + (parts[0].startsWith("@") ? parts.slice(0, 2) : parts.slice(0, 1)).join("/"));
}
const notices = [...packages]
  .map((dir) => path.resolve(root, dir))
  .sort()
  .map((dir) => {
    const pkg = JSON.parse(fs.readFileSync(path.join(dir, "package.json"), "utf8"));
    const file = fs.readdirSync(dir).find((n) => /^(licen[cs]e|copying)/i.test(n));
    const text = file ? fs.readFileSync(path.join(dir, file), "utf8").trim() : `License: ${pkg.license}`;
    return `${pkg.name} ${pkg.version} (${pkg.license})\n\n${text}\n`;
  });
fs.writeFileSync(path.join(vendor, "xterm.LICENSE"), notices.join("\n" + "-".repeat(72) + "\n\n"));
const size = fs.statSync(path.join(vendor, "xterm.js")).size;
console.log(`panel/vendor/xterm.js: ${(size / 1024).toFixed(0)} KB, ${packages.size} packages`);
