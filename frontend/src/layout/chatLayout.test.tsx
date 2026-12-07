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
import { useFollowScroll } from "./useFollowScroll";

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

  function Harness({ k, force = false }: { k: number; force?: boolean }) {
    const f = useFollowScroll(k, force);
    return (
      <div>
        <div ref={f.scroller} data-testid="s" onScroll={f.onScroll}><div ref={f.content} /></div>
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

  it("folds and unfolds, and remembers it", () => {
    const { unmount } = shell("chat");
    fireEvent.click(screen.getByRole("button", { name: "Hide the menu" }));
    expect(localStorage.getItem(SIDEBAR_OPEN_KEY)).toBe("false");
    expect(screen.getByRole("navigation", { name: "Main" }).className).toContain("md:hidden");
    unmount();
    shell("chat");                                    // a new visit starts folded
    expect(screen.getByRole("navigation", { name: "Main" }).className).toContain("md:hidden");
    fireEvent.click(screen.getByRole("button", { name: "Show the menu" }));
    expect(localStorage.getItem(SIDEBAR_OPEN_KEY)).toBe("true");
  });
});

describe("one scroller, no page overflow", () => {
  it("Chat: the shell is one window tall and clips the page; main is a clipped flex column", () => {
    const { container } = shell("chat");
    const root = container.firstElementChild as HTMLElement;
    expect(root.className).toContain("md:h-dvh");
    expect(root.className).toContain("md:overflow-hidden");
    const main = document.getElementById("main")!;
    expect(main.className).toContain("md:overflow-hidden");
    expect(main.className).toContain("flex-col");
    expect(main.className).not.toContain("overflow-y-auto");
  });

  it("other screens keep the scrolling page", () => {
    const { container } = shell("documents");
    expect((container.firstElementChild as HTMLElement).className).not.toContain("md:h-dvh");
    expect(screen.queryByTestId("sidebar-handle")).toBeNull();
  });
});

describe("full-screen workspace", () => {
  it("opens the block full screen, Esc closes it, focus returns to the button", () => {
    render(<WideBlock label="chart" render={() => <p>the chart</p>} />);
    const open = screen.getByRole("button", { name: "Open the chart full screen" });
    open.focus();
    fireEvent.click(open);
    const dialog = screen.getByRole("dialog", { name: "chart" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(screen.getAllByText("the chart")).toHaveLength(2);   // the same block, in the thread and in the dialog
    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(open);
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

