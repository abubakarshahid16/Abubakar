import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { plainText } from "./AnswerActions";
import { Markdown, parseCitation } from "./Markdown";

// Parity with the server's quote check (backend/tests/test_o14_quote_forms.py reads the same file). Invented examples only.
const fixture = JSON.parse(
  readFileSync(resolve(process.cwd(), "../backend/tests/fixtures/quote_citation_forms.json"), "utf8"),
) as { forms: { text: string; n: number[]; quote: string | null; lifted?: boolean }[] };

describe("every quote form the server reads is read the same on the screen", () => {
  for (const f of fixture.forms.filter((x) => !x.lifted)) {
    it(`reads ${f.text}`, () => {
      const token = f.text.slice(f.text.indexOf("[S"));
      expect(parseCitation(token)).toEqual({ numbers: f.n, quote: f.quote });
    });
    it(`shows no raw bracket and the checked words for ${f.text}`, () => {
      const text = f.text.replace("The relief valve is set at 10 bar", "The relief valve is");
      render(<Markdown text={text} onCite={() => {}} verified={f.quote ? [{ n: f.n[0], quote: f.quote }] : []} />);
      const page = document.body.textContent ?? "";
      expect(page).not.toMatch(/\[S|\]/);
      if (f.quote) expect(page).toContain(f.quote);
      expect(screen.getByRole("button", { name: `Source ${f.n[0]}` })).toBeInTheDocument();
    });
  }

  it("shows a checked quote that stands alone as the sentence", () => {
    render(<Markdown text={'[S4 "shall be hydrotested at 1.5 times"]'} onCite={() => {}} verified={[{ n: 4, quote: "shall be hydrotested at 1.5 times" }]} />);
    expect(document.body.textContent).toContain("shall be hydrotested at 1.5 times");
  });

  it("still hides a quote nobody checked", () => {
    render(<Markdown text={'It is [S4: "Class 900 RTJ ring joint"]'} onCite={() => {}} />);
    expect(document.body.textContent).not.toContain("Class 900");
    expect(document.body.textContent).not.toMatch(/\[S|\]/);
  });
});

describe("the citation readers stay fast on long runs", () => {
  const blobs = ["[S1" + " ".repeat(50000) + "x", "[S1" + " ".repeat(50000) + '"' + "a".repeat(50000), " ".repeat(50000) + "x"];
  it("takes under 50 ms for the screen's reader and the copy text", () => {
    for (const blob of blobs) {
      const t = performance.now();
      parseCitation(blob);
      plainText(blob);
      expect(performance.now() - t).toBeLessThan(50);
    }
  });
  it("renders the text with the token pattern in well under a second", () => {
    for (const blob of blobs) {
      const t = performance.now();
      render(<Markdown text={blob} onCite={() => {}} />);
      expect(performance.now() - t).toBeLessThan(1000);
    }
  });
});
