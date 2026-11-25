// What the Terminal panel (panel/terminal.js) uses of xterm.js: the terminal, and the add-ons the dashboard's page uses
// for its own terminals -- fit (sized to its frame), WebGL (drawn fast) -- and web links (an address it prints, clicked).
// Bundled by build.mjs into panel/vendor/xterm.js, an ES module the panel imports.
export { Terminal } from "@xterm/xterm";
export { FitAddon } from "@xterm/addon-fit";
export { WebglAddon } from "@xterm/addon-webgl";
export { WebLinksAddon } from "@xterm/addon-web-links";
