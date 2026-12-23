/** The way-back switch of the new look (owner, 26 Nov 2026). The new look is the app's one look: on in EVERY copy of the app (live,
 *  preview, a test run) unless the web page is started with VITE_UI_NEW_LOOK=false. It was off by default until 23 Dec 2026, so a copy
 *  started without the setting drew the old look beside a live app in the new one. One home:
 *  App stamps `data-look` from it, and the few parts whose ORDER or folding changes with the look read it here (look only; the same
 *  words, numbers and actions either way). */
export const NEW_LOOK = import.meta.env.VITE_UI_NEW_LOOK !== "false";
