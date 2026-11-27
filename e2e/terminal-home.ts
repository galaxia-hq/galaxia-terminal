// What the Terminal app's browser tests share: a Terminal opened from the new-tab page (its "Or open" row: the app's
// button, its own mark -- not the page's own Terminal button beside it, while the page still has one), in a folder the
// test makes -- the test home's actors work in a folder that is not there, which the new-tab page would open it in, so
// the page's open is given the test's folder, and what it asked kept --; its pane and panel; what its terminal shows
// (xterm's buffer, read in the panel: the panel keeps its terminal at window.terminal); and keys typed once the shell
// has settled (its prompt drawn, nothing more coming).
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import type { Frame, Locator, Page } from "@playwright/test";
import { appFrame, expect } from "./galaxia/test";
import { CLAUDE, GATHERER, open } from "./galaxia/home";

export const pane = (page: Page) => page.locator("#top-row > .app-pane[data-app=terminal]");
export const panel = (page: Page) => pane(page).frameLocator("iframe");
export const newTab = (page: Page) => page.locator(".work > .lay-empty.nt:not([hidden])");

/** A folder of the test's own, its real path (macOS's /var is /private/var: the shell's pwd says the real one). */
export const folder = (): string => fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "galaxia-terminal-")));

/** The page's opens of the Terminal (POST /api/apps/open) given `dir` as the folder; each body as the page asked it,
 * kept. Another app's left as it is: Galaxia's own the page opens as it starts (the Monitor's, its overlay slot's). */
export async function openIn(page: Page, dir: string): Promise<Record<string, unknown>[]> {
  const asked: Record<string, unknown>[] = [];
  await page.route("**/api/apps/open", async (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    if (body.app !== "terminal") return route.continue();
    asked.push(body);
    await route.continue({ postData: JSON.stringify({ ...body, folder: dir }) });
  });
  return asked;
}

/** A Terminal opened from a new tab's page, in `dir`: its panel ready (its first frame drawn) -> its frame and its
 * instance's id, what the page asked to open, and the directory the new tab's page showed. */
export async function openTerminal(page: Page, dir: string) {
  const asked = await openIn(page, dir);
  await open(page);
  await page.locator("#agents .agent", { hasText: CLAUDE }).click();
  await page.locator(".lay-tab-add").click();
  const where = (await newTab(page).locator('.nt-chip[data-pop="nt:dir"] .val').textContent()) || "";
  const button = newTab(page).locator(".nt-app", { has: page.locator("img.app-mark"), hasText: "Terminal" });
  await expect(button).toHaveCount(1);
  await button.click();
  await expect(pane(page)).toHaveCount(1);
  await expect(panel(page).locator("body[data-ready='1']")).toHaveCount(1, { timeout: 15_000 });
  const src = (await pane(page).locator("iframe").getAttribute("src")) || "";
  return { frame: frameOf(page), instance: new URL(src).searchParams.get("instance") || "", asked, where };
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
