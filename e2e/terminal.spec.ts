// The Terminal app's panel (panel/terminal.js): opened from a new tab's page, in its directory -- the user's own shell,
// the keys its own at once, `echo hi` typed and its answer drawn; its panel closed and opened again, or the page
// reloaded, drawing what the shell printed; out of sight a while, then shown, drawing what came meanwhile; its colours
// the theme's, light and dark; the page's own keys passed back to it and the shell's kept, and keys that come to its
// frame with nothing in it focused (as WebKit opens it) the terminal's; a failed exit shown, a clean one closing it.
import { appOrigin, closePanel, expect, test } from "./galaxia/test";
import { GATHERER } from "./galaxia/home";
import { pickTheme } from "./galaxia/app-panels";
import {
  clickIn,
  folder,
  frameOf,
  isOpen,
  list,
  listed,
  openTerminal,
  pane,
  panel,
  screen,
  settled,
  shows,
} from "./terminal-home";

test("a Terminal opened from the new-tab page: the user's shell in its directory, typed into at once", async ({ page }) => {
  const dir = folder();
  const { frame, instance, where } = await openTerminal(page, dir);
  expect(dir.endsWith(where.replace(/^…/, ""))).toBe(true); // the tab's own directory (its tail shown)
  expect(await listed(page, instance)).toMatchObject({ app: "terminal", folder: dir }); // opened there, in its group
  await expect(panel(page).locator("#path")).toHaveText(dir);
  await settled(frame);
  await page.keyboard.type("echo hi"); // no click: the panel took the keys as it opened (Firefox's, as the page gave them)
  await page.keyboard.press("Enter");
  await shows(frame, "hi");
  await page.keyboard.type("pwd");
  await page.keyboard.press("Enter");
  await shows(frame, dir);
});

test("its panel closed and opened again, or the page reloaded, draws what the shell printed", async ({ page }) => {
  const { frame, instance } = await openTerminal(page, folder());
  await settled(frame);
  await page.keyboard.type("echo kept-$((6*7))");
  await page.keyboard.press("Enter");
  await shows(frame, "kept-42");
  await closePanel(page, pane(page));
  await expect(pane(page)).toHaveCount(0);
  const rows = await list(page);
  const row = rows.locator(`#agents [data-instance="${instance}"]`).first();
  if (await row.count()) await row.click();
  else await rows.locator("#agents .agent.task", { hasText: "Terminal" }).first().click();
  await expect(panel(page).locator("body[data-ready='1']")).toHaveCount(1);
  await shows(frameOf(page), "kept-42");
  await page.reload();
  await expect(panel(page).locator("body[data-ready='1']")).toHaveCount(1, { timeout: 15_000 });
  await shows(frameOf(page), "kept-42");
  await clickIn(page);
  await page.keyboard.type("echo again-$((1+1))");
  await page.keyboard.press("Enter");
  await shows(frameOf(page), "again-2"); // the same shell, typed into on
});

test("out of sight, its stream let go of; shown again, what the shell printed meanwhile is drawn", async ({ page }) => {
  const { frame, instance } = await openTerminal(page, folder());
  await settled(frame);
  const body = panel(page).locator("body");
  await expect(body).toHaveAttribute("data-stream", "on");
  await pane(page).evaluate((n) => ((n as HTMLElement).hidden = true)); // held out of sight, as a tab not shown holds it
  await expect(body).toHaveAttribute("data-stream", "off", { timeout: 10_000 });
  const q = new URLSearchParams({ gatherer: GATHERER, instance }).toString();
  const typed = await page.request.post(`${appOrigin("terminal")}/api/in?${q}`, {
    data: Buffer.from("echo meanwhile-$((5*5))\r"),
    headers: { "Content-Type": "application/octet-stream", Origin: appOrigin("terminal") },
  });
  expect(typed.ok()).toBe(true);
  await pane(page).evaluate((n) => ((n as HTMLElement).hidden = false));
  await expect(body).toHaveAttribute("data-stream", "on");
  await shows(frame, "meanwhile-25");
});

test("its colours are the theme's, light and dark", async ({ page }) => {
  const { frame } = await openTerminal(page, folder());
  type Colours = { background: string; foreground: string; red: string };
  const colours = () =>
    frame.evaluate(() => {
      const t = (window as unknown as { terminal: { options: { theme: Colours } } }).terminal.options.theme;
      return {
        theme: document.documentElement.dataset.agTheme || "light",
        background: t.background,
        foreground: t.foreground,
        red: t.red,
        body: getComputedStyle(document.body).backgroundColor,
      };
    });
  const pick = (theme: string) => pickTheme(page, theme); // as the user picks it: in Settings
  const DARK = { theme: "dark", background: "#1f1f1d", foreground: "#e8e6e0", red: "#ff6b80", body: "rgb(31, 31, 29)" };
  await expect.poll(colours).toEqual(DARK); // the page's own until one is picked
  await pick("light");
  await expect
    .poll(colours)
    .toEqual({ theme: "light", background: "#fcfcfb", foreground: "#2b2a27", red: "#cf3a50", body: "rgb(252, 252, 251)" });
  await pick("dark");
  await expect.poll(colours).toEqual(DARK);
});

test("the page's own keys go to the page; Esc and ⌃C stay the shell's", async ({ page }) => {
  const { frame } = await openTerminal(page, folder());
  await settled(frame);
  await page.evaluate(() => {
    const w = window as unknown as { keysHeard: string[] };
    w.keysHeard = [];
    document.addEventListener("keydown", (ev) =>
      w.keysHeard.push(`${ev.ctrlKey ? "Ctrl+" : ""}${ev.metaKey ? "Meta+" : ""}${ev.key}`),
    );
  });
  const heard = () => page.evaluate(() => (window as unknown as { keysHeard: string[] }).keysHeard);
  await clickIn(page);
  await page.keyboard.type("sleep 30");
  await page.keyboard.press("Enter");
  await settled(frame); // the sleep running (keys typed before it runs are the shell's line editor's)
  await page.keyboard.press("Escape");
  await page.keyboard.press("Control+c"); // the sleep stopped: the shell's
  await expect.poll(async () => (await screen(frame)).some((l) => l.includes("^C"))).toBe(true);
  await settled(frame); // (what is typed before its prompt is back, a shell may drop: zsh does)
  await page.keyboard.type("echo back-$((2+3))");
  await page.keyboard.press("Enter");
  await shows(frame, "back-5");
  await page.keyboard.press("Control+Tab"); // the next screen tab, in the desktop app: the page's
  await page.keyboard.press("Meta+k"); // a ⌘ key the terminal leaves alone
  await expect.poll(heard).toEqual(["Ctrl+Tab", "Meta+k"]);
});

test("keys that come to its frame while nothing in it is focused, as WebKit leaves it opened, are the terminal's", async ({
  page,
}) => {
  // (WebKit won't let the panel focus its terminal until the user has used its frame; the page focuses the frame)
  const { frame } = await openTerminal(page, folder());
  await settled(frame);
  await clickIn(page);
  await page.keyboard.type("echo body-1x");
  const unfocused = async () => {
    await frame.evaluate(() => (document.activeElement as HTMLElement).blur());
    expect(await frame.evaluate(() => document.hasFocus() && document.activeElement === document.body)).toBe(true);
  };
  await unfocused();
  await page.keyboard.press("Backspace"); // a key with no text: the terminal's from its keydown alone
  await unfocused();
  await page.keyboard.type("6"); // one with text: typed once
  await page.keyboard.press("Enter");
  await shows(frame, "body-16");
});

test("a failed exit is shown, the Terminal kept, and Start again starts the shell anew", async ({ page }) => {
  const { frame, instance } = await openTerminal(page, folder());
  await settled(frame);
  await page.keyboard.type("exit 3");
  await page.keyboard.press("Enter");
  const cover = panel(page).locator("#cover");
  await expect(cover).toContainText("The shell exited (status 3).");
  await expect(panel(page).locator("#state")).toHaveText("Exited (status 3)");
  await panel(page).getByRole("button", { name: "Start again" }).click();
  await expect(cover).toBeHidden();
  await expect.poll(async () => (await screen(frame)).some((l) => l.includes("exit 3"))).toBe(false); // drawn anew
  await settled(frame);
  await page.keyboard.type("echo anew-$((3+4))"); // the keys given it again
  await page.keyboard.press("Enter");
  await shows(frame, "anew-7");
  expect(await isOpen(page, instance)).toBe(true); // kept all along, as a terminal window is on a failed exit
});

test("a clean exit closes the Terminal", async ({ page }) => {
  // (as a terminal window closes on one; where the dashboard lets an app close its instance, protocol 1.3: this does)
  const { frame, instance } = await openTerminal(page, folder());
  await settled(frame);
  await page.keyboard.type("exit 0");
  await page.keyboard.press("Enter");
  await expect.poll(() => isOpen(page, instance)).toBe(false);
  await expect(pane(page)).toHaveCount(0);
});
