import { afterEach, expect, it } from "vitest";
import { keepOutsideWritersOut } from "./noOutsideWriters";

let stop = () => {};
afterEach(() => { stop(); document.body.innerHTML = ""; });

it("marks every text box, also one drawn later or made editable later", async () => {
  document.body.innerHTML = "<div><textarea></textarea></div>";
  stop = keepOutsideWritersOut();
  document.body.insertAdjacentHTML("beforeend", "<section><p><input type='text'></p><div id='later'></div></section>");
  await Promise.resolve();
  document.getElementById("later")!.setAttribute("contenteditable", "true");
  await Promise.resolve();
  for (const box of ["textarea", "input", "#later"]) {
    for (const name of ["data-gramm", "data-gramm_editor", "data-enable-grammarly"]) expect(document.querySelector(box)!.getAttribute(name)).toBe("false");
  }
});
