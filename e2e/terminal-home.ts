// What the Terminal app's browser tests share: a Terminal opened from the new-tab page (its "Or open" row: the app's
// button, its own mark) -- the Launcher's, in its frame (Galaxia's own app of the new_tab slot), or, a Galaxia from before
// it, the page's own -- in a folder the test makes, given as its directory there (its Directory box: the test home's
// actors work in a folder that is not there, which it would open the Terminal in); its pane and panel; what its terminal
// shows (xterm's buffer, read in the panel: the panel keeps its terminal at window.terminal); and keys typed once the
// shell has settled (its prompt drawn, nothing more coming).
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import type { Frame, FrameLocator, Locator, Page } from "@playwright/test";
import { appFrame, expect } from "./galaxia/test";
import { CLAUDE, GATHERER, open } from "./galaxia/home";

export const pane = (page: Page) => page.locator("#top-row > .app-pane[data-app=terminal]");
export const panel = (page: Page) => pane(page).frameLocator("iframe");
/** The new tab's page in sight: the Launcher's frame, or the page's own (a Galaxia from before the Launcher). */
export async function newTab(page: Page): Promise<FrameLocator | Locator> {
  const launcher = page.locator(".work > .lay-empty.slotted:not([hidden]) > .app-pane[data-app=launcher]:not([hidden])");
  const own = page.locator(".work > .lay-empty.nt:not([hidden])");
  await expect(launcher.or(own)).toHaveCount(1);
  return (await launcher.count()) ? launcher.frameLocator("iframe") : own;
}

/** The list of actors where Galaxia draws it: the Sidebar's frame, in the list's column -- or, a Galaxia from before it,
 * the page itself. */
export async function list(page: Page): Promise<Page | FrameLocator> {
  const sidebar = "#slot-side > .app-pane[data-app=sidebar] > iframe";
  return (await page.locator(sidebar).count()) ? page.frameLocator(sidebar) : page;
}

/** A folder of the test's own, its real path (macOS's /var is /private/var: the shell's pwd says the real one). */
export const folder = (): string => fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "galaxia-terminal-")));

/** A Terminal opened from a new tab's page, in `dir` (its directory typed in the page's Directory box): its panel ready
 * (its first frame drawn) -> its frame and its instance's id, and the directory the new tab's page showed. */
export async function openTerminal(page: Page, dir: string) {
  await open(page);
  await (await list(page)).locator("#agents .agent", { hasText: CLAUDE }).click();
  await page.locator(".lay-tab-add").click();
  const tab = await newTab(page);
  await tab.locator('.nt-chip[data-pop="nt:dir"]').click();
  const box = tab.getByRole("textbox", { name: "Working directory" });
  await box.fill(dir);
  await box.press("Enter");
  const where = (await tab.locator('.nt-chip[data-pop="nt:dir"] .val').textContent()) || "";
  const button = tab.locator(".nt-app", { has: tab.locator("img.app-mark"), hasText: "Terminal" });
  await expect(button).toHaveCount(1);
  await button.click();
  await expect(pane(page)).toHaveCount(1);
  await expect(panel(page).locator("body[data-ready='1']")).toHaveCount(1, { timeout: 15_000 });
  const src = (await pane(page).locator("iframe").getAttribute("src")) || "";
  return { frame: frameOf(page), instance: new URL(src).searchParams.get("instance") || "", where };
}

/** The Terminal's instance as the dashboard lists it in the test home's group (null: not open). */
export async function listed(page: Page, instance: string): Promise<{ id: string; app: string; folder: string } | null> {
  const got = (await (await page.request.get(`/api/apps?gatherer=${GATHERER}`)).json()) as {
    instances: { id: string; app: string; folder: string }[];
  };
  return got.instances.find((i) => i.id === instance) || null;
}

/** Whether the Terminal's instance is open: listed by the dashboard. */
export async function isOpen(page: Page, instance: string): Promise<boolean> {
  const got = (await (await page.request.get(`/api/apps?gatherer=${GATHERER}`)).json()) as {
    instances: { id: string }[];
  };
  return got.instances.some((i) => i.id === instance);
}

/** The Terminal panel's frame (the one open). */
export function frameOf(page: Page): Frame {
  const f = appFrame(page, "terminal");
  if (!f) throw new Error("no Terminal panel open");
  return f;
}

/** What the terminal shows: its lines (scrollback and screen), each trimmed at its end. */
export const screen = (frame: Frame): Promise<string[]> =>
  frame.evaluate(() => {
    const t = (window as unknown as { terminal: XTermLike }).terminal;
    const b = t.buffer.active,
      out: string[] = [];
    for (let i = 0; i < b.length; i++) out.push(b.getLine(i)?.translateToString(true) ?? "");
    while (out.length && !out[out.length - 1]) out.pop();
    return out;
  });
type XTermLike = {
  buffer: { active: { length: number; getLine(i: number): { translateToString(trim: boolean): string } | undefined } };
};

/** Once the shell has drawn its prompt and printed nothing more for a while: keys typed now are its line's. */
export async function settled(frame: Frame) {
  let was = "",
    since = Date.now();
  await expect
    .poll(
      async () => {
        const now = (await screen(frame)).join("\n");
        if (now !== was) {
          was = now;
          since = Date.now();
        }
        return now.trim().length > 0 && Date.now() - since > 700;
      },
      { timeout: 20_000, intervals: [100] },
    )
    .toBe(true);
}

/** A line the terminal shows, exactly `line`, within `timeout` ms. */
export async function shows(frame: Frame, line: string, timeout = 10_000) {
  await expect.poll(async () => (await screen(frame)).includes(line), { timeout }).toBe(true);
}

/** The panel's terminal given the keys (clicked in: as the reader gives it them). */
export async function clickIn(page: Page): Promise<Locator> {
  const host = panel(page).locator("#term");
  await host.click();
  return host;
}
