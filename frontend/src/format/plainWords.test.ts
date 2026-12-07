import { describe, expect, it } from "vitest";

import { cleanSubject, isTestRecord, looksUnreadable, shortTitle, subjectView, tidyChats } from "./plainWords";

describe("cleanSubject", () => {
  it("turns underscores into spaces without changing anything else", () => {
    expect(cleanSubject("PRO_GEN_ Hot Oil  Pump_Datasheet")).toBe("PRO GEN Hot Oil Pump Datasheet");
    expect(cleanSubject(null)).toBe("");
    expect(cleanSubject("  ")).toBe("");
  });
});

describe("a title of abbreviations and codes stays readable", () => {
  it("keeps invented code titles", () => {
    for (const t of ["Rv 3 Pg 5 Tbl 7 Sch 80 Wldng", "Rev 2 Sht 4 Dwg 12 Bom", "Pmp 101 Vlv 22 Ln 5"]) expect(looksUnreadable(t)).toBe(false);
  });
});

describe("looksUnreadable / subjectView", () => {
  it("never calls a plain title unreadable", () => {
    for (const t of ["Relief valve datasheet", "Pump P-101 data sheet rev 2", "PSV 4 inch", "ISO 9001", "Hot oil circulation pump"]) {
      expect(looksUnreadable(t)).toBe(false);
    }
  });
  it("calls scan noise unreadable", () => {
    expect(looksUnreadable("xqzt brpl wmnk vcsd gthr")).toBe(true);
    expect(looksUnreadable("xqzt brpl 3 wmnk vcsd gthr")).toBe(true); // one number among noise is still noise
    expect(looksUnreadable("ɘɒƨ ɿʁ test")).toBe(true);
    expect(looksUnreadable("#$%^&*()_+=<>~~|| \\ ## @@ !!")).toBe(true);
    expect(looksUnreadable("日本語のテキストだけの行です")).toBe(true);
  });
  it("says so in words instead of drawing the noise", () => {
    expect(subjectView("xqzt brpl wmnk vcsd gthr")).toEqual({ text: "Subject unreadable", unreadable: true });
    expect(subjectView("Hot_Oil_Pump")).toEqual({ text: "Hot Oil Pump", unreadable: false });
    expect(subjectView("")).toEqual({ text: "", unreadable: false });
  });
});

describe("shortTitle", () => {
  it("cuts at a word, with a visible ellipsis, never mid-word", () => {
    const t = shortTitle("Does the pump datasheet meet the hydrotest requirements of the standard", 30);
    expect(t.endsWith("…")).toBe(true);
    expect(t.length).toBeLessThanOrEqual(31);
    expect("Does the pump datasheet meet the hydrotest requirements of the standard").toContain(t.slice(0, -1));
    expect(t.slice(0, -1).endsWith(" ")).toBe(false);
  });
  it("keeps a short title whole", () => expect(shortTitle("Short one", 30)).toBe("Short one"));
});

describe("isTestRecord: by what a record is, never by one fixed name", () => {
  it("knows a reserved test e-mail domain", () => {
    for (const email of ["a@example.com", "a@x.example.org", "a@corp.test", "a@host.invalid", "a@localhost"]) {
      expect(isTestRecord({ email })).toBe(true);
    }
    expect(isTestRecord({ email: "dana@realcompany.com" })).toBe(false);
  });
  it("knows a name or title marked as test", () => {
    expect(isTestRecord({ name: "Test user" })).toBe(true);
    expect(isTestRecord({ title: "[test] something" })).toBe(true);
    expect(isTestRecord({ title: "Contest results" })).toBe(false);
    expect(isTestRecord({ title: "Latest datasheet" })).toBe(false);
  });
  it("does not call a real document or a person a test record", () => {
    for (const t of ["Test Procedure for valves", "Testing of pumps", "Demo plant layout", "Dummy load calc", "Tester Ali", "Testa Marco", "Demo Lead", "Contest Admin"]) {
      expect(isTestRecord({ name: t, title: t })).toBe(false);
    }
  });
  it("knows a name that is exactly a test marker", () => {
    for (const t of ["test", "Test", "Testing", "demo", "Dummy 2", "e2e", "Test user", "[test]", "Test file"]) expect(isTestRecord({ name: t, title: t })).toBe(true);
  });
  it("knows a chat that is only a greeting, but not a real question", () => {
    expect(isTestRecord({ title: "hi", isChat: true })).toBe(true);
    expect(isTestRecord({ title: "Hello!", isChat: true })).toBe(true);
    expect(isTestRecord({ title: "hi there, what does clause 5 say", isChat: true })).toBe(false);
    expect(isTestRecord({ title: "hi", isChat: false })).toBe(false);
    expect(isTestRecord({ title: "Test pressure for the hydrotest of line 4", isChat: true })).toBe(false); // a real question
    expect(isTestRecord({ title: "[test] try", isChat: true })).toBe(true);
  });
});

describe("tidyChats", () => {
  const c = (id: string, title: string) => ({ id, title });
  it("shows one chat per title (the newest), leaves out test chats, and keeps the order", () => {
    const list = [c("1", "P&ID question"), c("2", "hi"), c("3", "P&ID question"), c("4", "Hydrotest")];
    expect(tidyChats(list).map((x) => x.id)).toEqual(["1", "4"]);
  });
  it("keeps the chat that is open, and stops at max", () => {
    expect(tidyChats([c("1", "a"), c("2", "hi")], { keepId: "2" }).map((x) => x.id)).toEqual(["1", "2"]);
    expect(tidyChats([c("1", "a"), c("2", "b"), c("3", "c")], { max: 2 })).toHaveLength(2);
  });
});
