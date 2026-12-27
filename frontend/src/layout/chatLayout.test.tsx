/**
 * W19 Chat layout: the app is one window tall on the Chat screen with ONE conversation scroller; the menu folds and resizes and
 * remembers both; the thread follows new content only near the bottom; a visual block opens full screen and Esc closes it.
 * jsdom has no layout engine, so structure and classes are asserted (the measured heights are in the PR).
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { FullscreenDialog } from "../components/chat/FullscreenDialog";
import { WideBlock } from "../components/chat/WideBlock";
import { Shell, type Connection } from "../components/Shell";
import {
  clampWidth, isNearBottom, SIDEBAR_DEFAULT, SIDEBAR_MAX, SIDEBAR_MIN, SIDEBAR_OPEN_KEY, SIDEBAR_WIDTH_KEY,
} from "./layoutPrefs";
import { VisualBlock } from "../components/chat/visual/VisualBlock";
import { VisualFitContext } from "../components/chat/visual/fit";
import { blockTitle } from "../components/chat/blockTitle";
import CASE from "../components/chat/visual/ganttServerCase.json";
import { SCROLL_START, useFollowScroll } from "./useFollowScroll";

const online: Connection = { state: "connecting" };
const shell = (view: "chat" | "documents") => render(
  <Shell view={view} onNavigate={() => {}} connection={online} theme="light" onThemeChange={() => {}}>
    <p>body</p>
  </Shell>,
);

beforeEach(() => localStorage.clear());

describe("scroll-follow rule", () => {
  it("is near the bottom within 80 px and not beyond", () => {
    expect(isNearBottom({ scrollHeight: 1000, scrollTop: 520, clientHeight: 400 })).toBe(true);   // 80 away
    expect(isNearBottom({ scrollHeight: 1000, scrollTop: 519, clientHeight: 400 })).toBe(false);  // 81 away
    expect(isNearBottom({ scrollHeight: 400, scrollTop: 0, clientHeight: 400 })).toBe(true);
  });

  function Harness({ k, force = false, conv = 1 }: { k: number; force?: boolean; conv?: number }) {
    const f = useFollowScroll(k, force, conv);
    return (
      <div>
        <div ref={f.scroller} data-testid="s" onScroll={f.onScroll} onWheel={f.onWheel}><div ref={f.content} /></div>
        {f.away && <button onClick={f.jump}>jump</button>}
      </div>
    );
  }
  const geometry = (el: HTMLElement, top: number) => {
    Object.defineProperty(el, "scrollHeight", { configurable: true, value: 2000 });
    Object.defineProperty(el, "clientHeight", { configurable: true, value: 500 });
    el.scrollTop = top;
  };

  it("follows new content while near the bottom", () => {
    const { rerender } = render(<Harness k={1} />);
    const s = screen.getByTestId("s");
    geometry(s, 1450); fireEvent.scroll(s);          // 50 px from the bottom
    s.scrollTop = 1450;
    rerender(<Harness k={2} />);
    expect(s.scrollTop).toBe(2000);
    expect(screen.queryByText("jump")).toBeNull();
  });

  it("keeps the reader's place when scrolled up, shows Jump to latest, and the button returns to the bottom", () => {
    const { rerender } = render(<Harness k={1} />);
    const s = screen.getByTestId("s");
    geometry(s, 300); fireEvent.scroll(s);
    rerender(<Harness k={2} />);
    expect(s.scrollTop).toBe(300);
    fireEvent.click(screen.getByText("jump"));
    expect(s.scrollTop).toBe(2000);
    expect(screen.queryByText("jump")).toBeNull();
  });

  it("an answer that is read from its first line is shown from there, not from its end", () => {
    function Answered({ k, fromTop }: { k: number; fromTop: boolean }) {
      const f = useFollowScroll(k, false, 1, fromTop);
      return <div ref={f.scroller} data-testid="s"><div ref={f.content}><p {...{ [SCROLL_START]: "" }} data-testid="a" /></div></div>;
    }
    const { rerender } = render(<Answered k={1} fromTop={false} />);
    const s = screen.getByTestId("s");
    geometry(s, 100);
    screen.getByTestId("a").getBoundingClientRect = () => ({ top: 712 - s.scrollTop }) as DOMRect;
    rerender(<Answered k={2} fromTop />);
    expect(s.scrollTop).toBe(700);
  });

  it("a wheel-up gesture ends following at once, before any scroll event", () => {
    const { rerender } = render(<Harness k={1} />);
    const s = screen.getByTestId("s");
    geometry(s, 1450); fireEvent.scroll(s);          // near the bottom: following
    fireEvent.wheel(s, { deltaY: -20 });
    rerender(<Harness k={2} />);
    expect(s.scrollTop).toBe(1450);
  });

  it("switching conversation goes to the bottom", () => {
    const { rerender } = render(<Harness k={1} conv={1} />);
    const s = screen.getByTestId("s");
    geometry(s, 100); fireEvent.scroll(s);
    rerender(<Harness k={1} conv={2} />);
    expect(s.scrollTop).toBe(2000);
  });

  it("a new question (force) goes back to the bottom even from far up", () => {
    const { rerender } = render(<Harness k={1} />);
    const s = screen.getByTestId("s");
    geometry(s, 100); fireEvent.scroll(s);
    rerender(<Harness k={2} force />);
    expect(s.scrollTop).toBe(2000);
  });
});

describe("menu width and folding", () => {
  it("clamps to the minimum and maximum", () => {
    expect(clampWidth(10)).toBe(SIDEBAR_MIN);
    expect(clampWidth(9999)).toBe(SIDEBAR_MAX);
    expect(clampWidth(Number.NaN)).toBe(SIDEBAR_DEFAULT);
  });

  it("the arrow keys resize the menu and the width is remembered", () => {
    shell("chat");
    const handle = screen.getByTestId("sidebar-handle");
    expect(handle).toHaveAttribute("aria-valuenow", String(SIDEBAR_DEFAULT));
    fireEvent.keyDown(handle, { key: "ArrowRight" });
    expect(screen.getByTestId("sidebar-handle")).toHaveAttribute("aria-valuenow", String(SIDEBAR_DEFAULT + 16));
    expect(localStorage.getItem(SIDEBAR_WIDTH_KEY)).toBe(String(SIDEBAR_DEFAULT + 16));
    fireEvent.keyDown(handle, { key: "Home" });
    expect(handle).toHaveAttribute("aria-valuenow", String(SIDEBAR_MIN));
  });

  it("a remembered fold never hides the menu on a phone: the Menu button still opens it", () => {
    localStorage.setItem(SIDEBAR_OPEN_KEY, "false");
    shell("chat");
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(nav.className).toMatch(/(^|\s)hidden(\s|$)/);               // closed below md until asked
    fireEvent.click(screen.getByRole("button", { name: "Menu" }));
    expect(nav.className).toMatch(/(^|\s)flex(\s|$)/);                 // opened below md even though folded=false is stored
    expect(nav.className).not.toMatch(/(^|\s)hidden(\s|$)/);
    expect(nav.className).toContain("min-[48rem]:hidden");                       // the fold only applies from md up
  });

  it("folds and unfolds, and remembers it", () => {
    const { unmount } = shell("chat");
    fireEvent.click(screen.getByRole("button", { name: "Hide the menu" }));
    expect(localStorage.getItem(SIDEBAR_OPEN_KEY)).toBe("false");
    expect(screen.getByRole("navigation", { name: "Main" }).className).toContain("min-[48rem]:hidden");
    unmount();
    shell("chat");                                    // a new visit starts folded
    expect(screen.getByRole("navigation", { name: "Main" }).className).toContain("min-[48rem]:hidden");
    fireEvent.click(screen.getByRole("button", { name: "Show the menu" }));
    expect(localStorage.getItem(SIDEBAR_OPEN_KEY)).toBe("true");
  });
});

describe("one scroller, no page overflow", () => {
  it("Chat: the shell is one window tall and clips the page; main is a clipped flex column", () => {
    const { container } = shell("chat");
    const root = container.firstElementChild as HTMLElement;
    expect(root.className).toContain("min-[48rem]:h-dvh");
    expect(root.className).toContain("min-[48rem]:overflow-hidden");
    const main = document.getElementById("main")!;
    expect(main.className).toContain("min-[48rem]:overflow-hidden");
    expect(main.className).toContain("flex-col");
    expect(main.className).not.toContain("overflow-y-auto");
  });

  it("other screens keep the scrolling page", () => {
    const { container } = shell("documents");
    expect((container.firstElementChild as HTMLElement).className).not.toContain("min-[48rem]:h-dvh");
    expect(screen.queryByTestId("sidebar-handle")).toBeNull();
  });
});

describe("full-screen workspace", () => {
  it("opens the block full screen, Esc closes it, focus returns to the button", () => {
    render(<WideBlock label="chart" render={() => <p>the chart</p>} />);
    const open = screen.getByRole("button", { name: "Open chart full screen" });
    open.focus();
    fireEvent.click(open);
    const dialog = screen.getByRole("dialog", { name: "chart" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(screen.getAllByText("the chart")).toHaveLength(1);   // drawn once: in the dialog only while open
    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(open);
  });

  it("makes the page behind inert while open and restores it", () => {
    const bg = document.createElement("div"); document.body.appendChild(bg);
    const { unmount } = render(<FullscreenDialog title="t" onClose={() => {}}><p>x</p></FullscreenDialog>);
    expect(bg).toHaveAttribute("inert"); expect(bg).toHaveAttribute("aria-hidden", "true");
    unmount();
    expect(bg).not.toHaveAttribute("inert"); expect(bg).not.toHaveAttribute("aria-hidden");
    bg.remove();
  });

  it("keeps Tab inside the dialog", () => {
    render(<FullscreenDialog title="t" onClose={() => {}}><button>inner</button></FullscreenDialog>);
    const close = screen.getByRole("button", { name: /Close/ });
    const inner = screen.getByRole("button", { name: "inner" });
    expect(document.activeElement).toBe(close);
    inner.focus();
    fireEvent.keyDown(inner, { key: "Tab" });
    expect(document.activeElement).toBe(close);
    fireEvent.keyDown(close, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(inner);
  });
});


describe("names and room for a full-screen block", () => {
  it("names a block by its own title, else by the plain word of its kind", () => {
    expect(blockTitle("chart", JSON.stringify({ title: "Valve counts" }))).toBe("Valve counts");
    expect(blockTitle("chart", "{}")).toBe("Chart");
    expect(blockTitle("gantt", "not json")).toBe("Programme chart");
    expect(blockTitle("timeline", "{}")).toBe("Timeline");
    expect(blockTitle("diagram", "{}")).toBe("Diagram");
    expect(blockTitle("table", "| a | b |")).toBe("Table");
  });

  it("a Gantt given room draws wider and taller; without a host it keeps its ordinary size", () => {
    const size = () => {
      const svg = document.querySelector('[data-testid="gantt-svg"]')!;
      return [Number(svg.getAttribute("width")), Number(svg.getAttribute("height"))];
    };
    const { unmount } = render(<VisualBlock kind="gantt" raw={CASE.computed.raw} passages={[]} checks={[]} />);
    const [w0, h0] = size();
    unmount();
    render(
      <VisualFitContext.Provider value={{ width: 1400, height: 800 }}>
        <VisualBlock kind="gantt" raw={CASE.computed.raw} passages={[]} checks={[]} />
      </VisualFitContext.Provider>,
    );
    const [w1, h1] = size();
    expect(w1).toBeGreaterThan(w0);
    expect(h1).toBeGreaterThan(h0);
  });
});
