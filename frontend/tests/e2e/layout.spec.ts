/**
 * THE PAGES AS THEY ARE DRAWN (owner, 25 Dec 2026: the dark menu stopped halfway down every page and lines stood over one another, and every
 * other test was green). No test that reads the page's words can see that, so this one measures it: on all 11 pages and the letters, at three window sizes
 * and at 80 and 125 % zoom, from the top to the bottom, the menu reaches the bottom of the window, nothing is wider than the window, no
 * text is drawn over other text or cut off without a mark, and the "Ask" tab covers none; the same with the assistant's panel open beside the page. The three longest lists get invented rows, so an empty app is measured too.
 */
import { expect, test, type Page } from "@playwright/test";

const PAGES = ["dashboard", "review", "documents", "standards", "analysis", "chat", "reports", "deliverables", "ingestion", "technicalQueries", "technicalQueries?kind=LETTER", "admin"];
const SIZES: Array<[string, number, number]> = [
  ["large", 1694, 977],
  ["laptop", 1290, 740],
  ["laptop at 80 %", 1612, 925],
  ["laptop at 125 %", 1032, 592],
  ["small", 800, 560],
];

/** Everything wrong with the page as it stands in the window, scrolled from top to bottom. */
async function faults(page: Page): Promise<string[]> {
  return page.evaluate(async () => {
    type Box = { left: number; top: number; right: number; bottom: number; node: Text; layer: Element | null };
    const found = new Set<string>();
    const words = (n: Text) => n.data.trim().slice(0, 40);
    // the part of a line that is really seen: cut by every box around it that hides what sticks out
    const seen = (node: Text, r: DOMRect): Omit<Box, "node" | "layer"> | null => {
      const b = { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
      for (let e = node.parentElement; e && e !== document.body; e = e.parentElement) {
        const s = getComputedStyle(e);
        if (s.visibility === "hidden" || s.opacity === "0" || s.clipPath !== "none" || s.clip !== "auto") return null;
        if (s.overflowX !== "visible" || s.overflowY !== "visible") {
          const q = e.getBoundingClientRect();
          b.left = Math.max(b.left, q.left); b.right = Math.min(b.right, q.right); b.top = Math.max(b.top, q.top); b.bottom = Math.min(b.bottom, q.bottom);
        }
        if (s.position === "fixed") break;
      }
      return b.right - b.left > 2 && b.bottom - b.top > 2 && b.bottom > 0 && b.top < innerHeight ? b : null;
    };
    // words cut by their own box with nothing that says so (no "…", no scroll bar)
    const cut = () => {
      for (const e of document.querySelectorAll<HTMLElement>("main *, nav *")) {
        if (e.scrollWidth <= e.clientWidth + 2 || e.clientWidth < 8 || !e.textContent?.trim()) continue;
        const s = getComputedStyle(e);
        if (!["hidden", "clip"].includes(s.overflowX) || s.textOverflow === "ellipsis" || s.webkitLineClamp !== "none" || s.clipPath !== "none" || s.clip !== "auto" || s.visibility === "hidden") continue;
        found.add(`"${e.textContent.trim().slice(0, 40)}" is cut at the side`);
      }
    };
    const lines = (): Box[] => {
      const out: Box[] = [];
      const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      while (walk.nextNode()) {
        const node = walk.currentNode as Text;
        if (!node.data.trim() || !node.parentElement || node.parentElement.closest("script,style,option,svg title")) continue;
        let layer: Element | null = null; // what floats over the page on purpose is measured only against its own layer
        for (let e: Element | null = node.parentElement; e && !layer; e = e.parentElement) if (["fixed", "sticky"].includes(getComputedStyle(e).position)) layer = e;
        const range = document.createRange();
        range.selectNodeContents(node);
        for (const r of range.getClientRects()) { const b = seen(node, r); if (b) out.push({ ...b, node, layer }); }
      }
      return out;
    };
    const menu = [...document.querySelectorAll("nav")].find((e) => { const r = e.getBoundingClientRect(); return r.height > 200 && r.left < 10 && r.width < 340; });
    if (!menu) found.add("the menu is not there");
    // the menu shows all its lines and its foot at once; only Chat's saved chats may be longer than the window
    const more = menu && location.pathname !== "/chat" ? menu.scrollHeight - menu.clientHeight : 0;
    if (more > 1) found.add(`the menu is ${more} px longer than the window`);
    cut();
    const wide = document.documentElement.scrollWidth - innerWidth;
    if (wide > 0) found.add(`${wide} px wider than the window`);
    const end = document.documentElement.scrollHeight - innerHeight;
    for (let y = 0; ; y += Math.round(innerHeight * 0.8)) {
      scrollTo(0, Math.min(y, end));
      await new Promise((r) => setTimeout(r, 60));
      const m = menu?.getBoundingClientRect();
      if (m && (m.top > 1 || m.bottom < innerHeight - 1)) found.add(`the menu stands from ${Math.round(m.top)} to ${Math.round(m.bottom)} of ${innerHeight}`);
      const all = lines();
      all.forEach((a, i) => all.slice(i + 1).forEach((b) => {
        if (a.node === b.node || a.layer !== b.layer) return;
        const across = Math.min(a.right, b.right) - Math.max(a.left, b.left), down = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (across > 3 && down > 0.35 * Math.min(a.bottom - a.top, b.bottom - b.top)) found.add(`"${words(a.node)}" is drawn over "${words(b.node)}"`);
      }));
      const ask = document.querySelector(".assistant-icon")?.getBoundingClientRect();
      if (ask) for (const a of all) if (!a.node.parentElement!.closest(".assistant-icon") && a.right > ask.left + 1 && a.left < ask.right && a.bottom > ask.top && a.top < ask.bottom) found.add(`"Ask" covers "${words(a.node)}"`);
      if (y >= end) break;
    }
    scrollTo(0, 0);
    return [...found];
  });
}

const TITLES = ["DEMO-ABCDE-XYZ-L-00040", "Pump datasheet", "Hazard and operability study procedure for the gas compression train and its utilities", "Line list"];
// the longest names a type can have, and a long single word: it once ran into the date beside it
const TYPES: Array<[string, string]> = [["correspondence", "Letters and messages"], ["specification", "Specification"], ["company", "Company procedures and regulations"], ["requisition", "Requisition"], ["correspondence", "Correspondence"], ["study", "Studies and reports"], ["correspondence", "Technical query (TQ)"]];
const paper = (i: number) => ({
  document_id: `d${i}`, name: `DEMO-10-DS-${i}.pdf`, uploaded_at: "2026-12-14T05:51:35Z", role: null, number: `DEMO-10-DS-${1000 + i}`, title: i % 5 === 4 ? null : TITLES[i % 4], revision: i % 2 ? "2" : null,
  type: "datasheet", type_words: TYPES[i % 7][1], discipline: null, originator: null, status: null, date: "2026-11-30", state: null, state_words: null, superseded_by: null, duplicate_of: [], same_number: [],
  needs: ["role"], role_suggestion: null, teams: [], button: TYPES[i % 7][0], where: {}, flags: { revision: { state: "not_found", words: "", why: "", seen: null }, date: { state: "not_yet", words: "", why: "", seen: null } },
});
const query = (i: number) => ({
  id: `q${i}`, subject: `CFC-${900 + i}`, status: "drafting", can_review: null, priority: "normal", contractor_name: null, department: null, assignee_user_id: null, received_at: "2026-12-06T16:43:50Z",
  due_at: null, routing_source: null, confirmed_question_at: null, ref_type: "CFC", ref_number: String(900 + i), discipline_code: null, title_short: TITLES[i % 4], needs_person: 0, contractor_code: null,
  waiting_on_person: true, reply_by: null, about: null, ref_display: `DEMO-CFC-00${900 + i}`,
  inbox: { received_at: "2026-12-06T16:43:50Z", follow_up_at: null, latest_at: "2026-12-06T16:43:50Z", day: "2026-12-06", status: "In progress", deadline: "2026-12-22", deadline_state: "form", deadline_note: null, days_left: -2, next_action: "Write the reply", on_record: null, test: false },
});
const letter = (i: number) => ({
  letter: `99001-ABCDE-XYZ-L-${i + 1}`, reference: `99001-ABCDE-XYZ-L-${String(i + 1).padStart(5, "0")}`, side: "in", subject: TITLES[i % 4], dated: `2026-12-${String(1 + (i % 20)).padStart(2, "0")}`, date_doubt: false, unread: false, with_question: false,
  kind: ["contract", "technical", "admin", "staff"][i % 4], kind_by_person: false, signs: [], person: i % 5 ? null : "A. Person", state: i === 7 ? "Reply found, to confirm" : i % 4 === 2 ? "Reply written, not sent" : i % 4 === 3 ? "Answered" : "No reply yet", soon: false, due: i % 2 ? "2026-12-15" : null, due_from: i % 2 ? "your log" : null,
  due_doubt: false, days_late: i % 2 ? 9 : 0, replies: [], document_id: `l${i}`, attachments: 0, in_log: true, log_status: "Open", mails: [], asks: null,
});
const thirty = <T,>(make: (i: number) => T) => Array.from({ length: 30 }, (_, i) => make(i));

/** Rows for the lists that are empty in an empty app; every other answer is the server's own. */
async function fill(page: Page) {
  // the feature on: the menu has its longest list, with the letters' own line and their number
  await page.route(/\/api\/auth\/me$/, async (route) => {
    const answer = await route.fetch();
    return answer.ok() ? route.fulfill({ json: { ...(await answer.json()), technical_queries: true } }) : route.fulfill({ response: answer });
  });
  await page.route(/\/api\/letters$/, (route) => route.fulfill({ json: {
    rows: thirty(letter), counts: { "No reply yet": 30 }, late: 15, hidden: 0, problems: {}, waiting: 0, log_loaded_at: "2026-12-20T00:00:00Z", may_change: true, asks_left: 30, asks_busy: false, asks_failed: null } }));
  await page.route(/\/api\/register(\?.*)?$/, async (route) => {
    const answer = await route.fetch();
    const got = answer.ok() ? await answer.json().catch(() => null) : null;
    if (!got?.rows) return route.fulfill({ response: answer });
    return route.fulfill({ json: { ...got, total: 30, rows: thirty(paper) } });
  });
  await page.route(/\/api\/technical-queries(\?.*)?$/, async (route) => {
    const answer = await route.fetch();
    const got = answer.ok() ? await answer.json().catch(() => null) : null;
    if (!got?.items) return route.fulfill({ response: answer });
    return route.fulfill({ json: got.items.length ? got : { ...got, items: thirty(query) } });
  });
}

/** The page's own figures and lists are here, and the bars have grown. */
async function settled(page: Page) {
  await page.waitForTimeout(1_000);
  await expect(page.locator("main").getByText(/^(Loading|Reading) (your papers|the register)/)).toHaveCount(0, { timeout: 20_000 });
  await page.waitForTimeout(1_000);
}

for (const [name, width, height] of SIZES) {
  test(`all 11 pages are whole: ${name}`, async ({ page }) => {
    test.setTimeout(180_000);
    await page.setViewportSize({ width, height });
    await fill(page);
    for (const at of PAGES) {
      await page.goto(`/${at}`);
      await expect(page.getByText("Connected", { exact: true })).toBeAttached({ timeout: 20_000 });
      await settled(page);
      expect.soft(await faults(page), `${at}, ${name}`).toEqual([]);
    }
  });
}

// single sizes missed it: a word ran into the next column at 1100 to 1340 and again at 1580 to 1700, not between (25 Dec 2026)
const WIDTHS = Array.from({ length: 16 }, (_, i) => 1020 + 60 * i);
for (const part of [0, 1, 2, 3]) {
  test(`the pages stay whole beside the open assistant at every width, part ${part + 1}`, async ({ page }) => {
    test.setTimeout(240_000);
    await fill(page);
    for (const at of PAGES.filter((p, i) => p !== "chat" && i % 4 === part)) {
      await page.setViewportSize({ width: 1286, height: 900 });
      await page.goto(`/${at}`);
      await page.getByRole("button", { name: "Ask the assistant" }).click({ timeout: 20_000 });
      await settled(page);
      for (const width of [...WIDTHS, 800]) {
        await page.setViewportSize({ width, height: 900 });
        await page.waitForTimeout(250);
        expect.soft(await faults(page), `${at}, assistant open, ${width}`).toEqual([]);
        // the names under a bar's parts keep a space between them (owner, 25 Dec 2026: "Reply to confirm" ran into "Reply written")
        expect.soft(await page.locator(".kit-open-bar__share > span").evaluateAll((all) => all.map((e) => { const r = document.createRange(); r.selectNodeContents(e); return r.getBoundingClientRect(); })
          .flatMap((a, i, b) => (b[i + 1] && b[i + 1].top < a.bottom && b[i + 1].left - a.right < 10 ? [`${Math.round(b[i + 1].left - a.right)} px`] : []))), `${at}, names of the bar, ${width}`).toEqual([]);
      }
    }
  });
}

const work = (id: string, label: string, parts: number[], search: string | null) => ({
  id, label, one: label, many: label, sign: "contract", total: parts.reduce((a, b) => a + b, 0), page: "technicalQueries", search, late: 7, late_to_send: 7, dated: 15, stopped: 0, soon: null, since: "2026-11-17", not_timed: 7, items: [],
  stages: { app: parts[0], engineer: parts[1], send: parts[2], done: parts[3], record: parts[4] },
});

test("the Dashboard's bars show every figure at any width, beside the assistant too", async ({ page }) => {
  test.setTimeout(120_000);
  await page.route(/\/api\/dashboard\/brief(\?.*)?$/, async (route) => {
    const answer = await route.fetch();
    const got = await answer.json();
    return route.fulfill({ json: { ...got, work: { ...got.work, kinds: [work("CFC", "CFCs", [15, 10, 20, 13, 26], "?kind=CFC"), work("TQ", "Technical queries", [0, 144, 0, 0, 21], "?kind=TQ")] } } });
  });
  await page.setViewportSize({ width: 1290, height: 740 });
  await page.goto("/dashboard");
  await page.getByText("Show every step of every kind of work").click();
  await expect(page.locator(".kit-figure__value")).toHaveCount(4);
  await expect(page.locator(".kit-work__bar .kit-portion")).toHaveCount(7, { timeout: 20_000 });
  const cut = () => page.locator(".kit-work__bar, .kit-figure").evaluateAll((bars) => bars.flatMap((bar) => {
    const end = bar.getBoundingClientRect().right;
    return [...bar.querySelectorAll<HTMLElement>(".kit-portion, .kit-figure > span:not(.kit-figure__share), .kit-figure > strong")].filter((e) => e.scrollWidth > e.clientWidth || e.getBoundingClientRect().right > end + 1).map((e) => e.textContent);
  }));
  const at = async (width: number, panel: string | null) => {
    await page.setViewportSize({ width, height: 740 });
    await page.evaluate((w) => { if (w) document.documentElement.style.setProperty("--assistant-width", w); }, panel);
    await page.waitForTimeout(900);
    expect.soft(await cut(), `figures cut at ${width}, panel ${panel}`).toEqual([]);
    if (width >= 768) expect.soft(await faults(page), `${width}, panel ${panel}`).toEqual([]);
  };
  for (const width of [390, 800, 1032, 1240, 1290, 1694]) await at(width, null);
  await page.getByRole("button", { name: "Ask the assistant" }).click();
  for (const width of [1286, 1600, 1920]) await at(width, null);
  for (const width of [1500, 1600, 1920]) await at(width, "560px"); // the wider panel of a long answer
});

test("the measure sees the fault it was written for", async ({ page }) => {
  await page.setViewportSize({ width: 1290, height: 740 });
  await page.goto("/dashboard");
  await expect(page.getByText("Connected", { exact: true })).toBeAttached({ timeout: 20_000 });
  await page.waitForTimeout(2_000);
  await page.addStyleTag({ content: "main { max-height: 340px } main > * { min-height: 2000px } main p, main h3 { margin-top: -16px !important }" });
  const got = (await faults(page)).join("\n");
  expect(got).toContain("the menu stands from");
  expect(got).toContain("is drawn over");
});
