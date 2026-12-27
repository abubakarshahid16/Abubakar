# Moving the app to another Mac (the server)

Written 25 Dec 2026 for the move from the owner's MacBook to the Mac that becomes the server. **Not yet carried out**: correct every step that turns
out different. The Windows text that stood here is in the git history of this file. `SETUP.md` is the guide for a developer's clone.

OLD = the Mac the app runs on now. NEW = the Mac that becomes the server. LIVE = the app's folder. The folder layout under the home folder is the
same on both, and so is the user name: stored e-mails carry their full path (`gmail_worker.py`), as do some start files. Client papers go directly from OLD to NEW, never through a cloud, a mail or GitHub.

## Five rules

1. **One live app.** Never two copies that read the mailbox or write replies.
2. **OLD stays as it is** for two weeks after the switch: app stopped, data untouched. It is the way back.
3. **Nobody reads or prints `backend/.env`.** It is copied as a file between the two Macs, or by the owner.
4. **No Migration Assistant.** It can copy the Keychain, and with it the Gmail token, to a second Mac.
5. The move is one change: NEW runs **the same commit** as OLD. Updates come before or after, never on the same day.

## How it is made sure that only one Mac reads the mailbox

- The Gmail token is in OLD's Keychain (`backend/app/gmail_credentials.py`), not in the data folder. A copy of the data cannot read or send mail.
- The trial on NEW has no token. The app notices that at its first look: it marks the copied mailbox "not connected on this computer" and stops looking.
  **Nobody presses "Connect Gmail again" in the trial.** Its other switches: section 2, step 4.
- On the day, in this order: the app on OLD is stopped, its launch agents are unloaded and their files moved aside, so a restart does not bring it
  back; the last copy is made; **only then** Gmail is connected on NEW. The app keeps the mailbox's label and its place in the mail, so what came in
  meanwhile is still fetched.
- After NEW has read its first mail, the owner removes OLD's Gmail entry from OLD's Keychain. Until then the way back needs no new sign-in.

## 1. Prepare NEW (any day; the live app is not touched)

Only what the present code uses (checked in the code on 27 Dec 2026). A program that is not in this table does not go on NEW.

| Needed | What the app uses it for | Version on OLD, 25 Dec 2026 |
|---|---|---|
| macOS 14 or newer | `onnxruntime`; the microphone needs macOS 26 | 26.5.1 |
| Free disk | 28 GB data + backups. The daily retention keeps up to 18 sets (7 days, 12 months): 600 GB free, on each of the two disks | |
| Python 3.12 exactly | the server | 3.12.15 |
| Node 24 with npm | the pages | 24.22.0 / 11.19.1 |
| Apple's Command Line Tools | `git`, and `swiftc` for the microphone (`heard.py`) | |
| LibreOffice | draws the pages of Word files and filled reply forms (`vector_convert.py`, `word_render.py`) | 26.8.3 |
| Claude's command line program | writes replies, chat and reviews (`claude_session.py`). Signed in by the owner, not before the switch | 2.1.348 |
| gitleaks | only where code is written: the check for secrets before a push | 8.30.1 |

**Left out on purpose**

| Not on NEW | Why |
|---|---|
| Ollama and every local writing model | Since 16 Dec 2026 all reasoning runs on the connected Claude app; `claude_only.py` refuses the local model and no setting brings it back. The small search and page-reading models of `scripts/fetch_models.py` are something else and stay |
| Microsoft Word | The app never starts it: it makes Word files itself. Useful for a person who opens them, on any computer |
| 7-Zip | No code calls it: ZIP files are opened by Python |
| The proof folder of OLD (`mirror/proof`), with its start and update scripts | Grown over many orders, tied to OLD's folders. NEW gets one short start file and one short update file, tried in the trial |
| Old backups, test copies, old databases, other clones | Not used by the app |

1. Clone the repository; the running copy stays on the branch `main` and is moved to OLD's commit with `git reset --hard <commit>`; then
   `git rev-parse HEAD` must show that commit. Not `git checkout <commit>`: with `core.hooksPath` set, a hook tries to put the
   copy back on `main` (where there is no `python` command it only fails). `reset --hard` drops uncommitted changes, so `git status` first. In every clone run `bash scripts/session_hooks.sh` once instead of setting `core.hooksPath`: it leaves that hook out.
2. `python3.12 -m venv .venv`, then `backend/requirements.txt`. Compare with `pip freeze` of OLD: packages that come in through others are not
   pinned there, so take OLD's version wherever one differs, except packages the app no longer uses. Both Macs then run the same.
   Then the private files that sit beside the code and are in no clone. `git status --ignored --short` on OLD names them; needed are every
   `*.local.json` under `backend/app/reference` and `.githooks/client-identifiers.local` (without it the client-name check before a commit is
   skipped), and `scripts/register_facilities.local.json` (the register import reads it). Not the rest of that list.
3. `python scripts/fetch_models.py`, then `--verify-only`. In `frontend`: `npm ci`.
4. Folders on NEW, side by side in `~/project`: `Abubakar` (the running app, its one data folder is `backend/data`), `server` (start file, update file,
   logs), `backups`, `dev` (a second clone for development and tests, never with client data), `trial-data`. Nothing else.
5. The update file is new and short, and it is called **`install_live.sh`**: the keeper knows an update only by the names in `INSTALLERS`
   (`scripts/server_keeper.py`); under any other name it would start the app again in the middle of the update. Its steps: checked backup, stop, `git reset --hard` to the wanted commit and compare, packages, start, health check, and back to the old commit if that
   fails. One update is tried on NEW before NEW is called ready.

## 2. Trial (the live app keeps running on OLD)

1. OLD: `python scripts/backup_data.py backup LIVE/backend/data <folder>`. It proves itself and writes `MANIFEST.json`. The sets the installer makes have
   no manifest and hold the settings file: do not send those.
2. Copy the set directly to NEW (`rsync -a` over Remote Login).
3. NEW: `python scripts/backup_data.py restore <set> <empty folder>`. It checks every file's checksum and every table's row count.
4. `mkdir -p <folder>/mcp_host && touch <folder>/mcp_host/disconnect` (no Claude host for the copy). Start with **all three** of `DATA_DIR`,
   `DB_PATH` and `UPLOAD_DIR` pointing into that folder: with `DATA_DIR` alone the database would be the one in `backend/data`. Also
   `AIM_MCP_HOST_ENABLED=false` (no reply is written), `TECHNICAL_QUERY_CHECK_MAIL_ENABLED=false`, `TECHNICAL_QUERY_TEST_SEND_ENABLED=false`,
   `SMTP_ENABLED=false`, `WATCH_FOLDER=` (empty), and `CLAUDE_SPEND_LOG` pointing at a file in that folder. The vector index is not in a backup; the first start builds it again. **Measure that.**
5. Compare the counts on both sides: documents, pages, chunks, technical queries, users, review runs. Open all 11 menu pages, one paper with its
   page picture, one query, one search. Write down the time of each step: that is the estimate for the day.
6. Stop the trial. Its folder stays where it is; it never becomes the live one.

## 3. The day of the switch

Only when the owner's list is done (all papers in, TQ and CFC, letters and the assistant live), and with nothing being installed or loaded.

| Step | Where |
|---|---|
| 1. Write down commit and counts. Wait until no paper is being read and no reply is being written | OLD |
| 2. Stop app, pages and Claude host; unload the launch agents. **The app is away from here** | OLD |
| 3. Last backup | OLD |
| 4. Copy it; unchanged files are taken from the trial set (`rsync --link-dest`) | both |
| 5. Restore into a new empty folder, with its check. Check that no `backend/data` is there yet (else move that one aside); move the restored folder into place as `backend/data`; compare the counts. None of the trial's switches is set, and there is no `mcp_host/disconnect` unless OLD had one | NEW |
| 6. Start, health check, sign in, open the 11 pages. **The app is back** | NEW |
| 7. Claude check, then press "Connect Gmail again" and see one new mail arrive. This gives reading only: where the app sends finished replies to COMPANY's own engineer, give the send permission again too | NEW, owner |
| 8. Keeper and nightly backup on (section 4); restart NEW once and see the app come back by itself | NEW |

**Way back.** Never two live apps, so NEW is closed first, completely, whichever step was reached:

1. NEW: `touch LIVE/backend/data/server_keeper/PAUSED`; `launchctl bootout` the keeper, the backup and the Claude host, and move their files out of
   `~/Library/LaunchAgents`; stop the app; check that nothing listens on ports 8000 and 5173.
2. NEW, if Gmail was connected there: the owner removes its Gmail entry from the Keychain.
3. If NEW had been the live app (step 6 was reached): back up NEW and restore it on OLD the same way, OLD's own data folder moved aside, not deleted. On its
   older data OLD would miss the replies written since the switch. If step 6 was not reached, OLD starts on its own data.
4. Start OLD, load its launch agents. If its Gmail entry was already removed, connect Gmail there again.

## 4. Always on

- `scripts/server_keeper.py install --data-dir LIVE/backend/data --backups <folder> --second <folder on another disk> --start "bash <start script>"`
  writes two launch agents and prints the lines that load them. The app is started at sign-in and whenever it is down (looked at every minute),
  never into an update; every night at 02:30 a proven backup is made and copied to the second disk.
  `scripts/server_keeper.py status --data-dir ... --backups ...` says in one look whether all is well.
- **What the nightly backup does not hold:** `backend/.env`, the private files of section 1 step 2, and the start and update files. The owner keeps a protected copy of them. The second disk
  holds client papers: it is encrypted (Disk Utility, APFS Encrypted) and stays in the locked room.
- macOS may refuse a background program an external disk until somebody allows it once. So the first backup is started by hand, as the agent:
  `launchctl kickstart gui/$(id -u)/com.rag-intelligence.backup`, and `status` is read afterwards.
- The Claude connection has its own agent: `scripts/mcp_host_launch_agent.py install`, then the lines it prints.
- To stop the app on purpose (also before `library_transfer.py --write`): `touch LIVE/backend/data/server_keeper/PAUSED` first, or the keeper starts
  it again within a minute. Remove the file afterwards.
- The start file must also start the pages when only the pages are down. OLD's own start script stops early in that case; `scripts/start-system.sh` is
  written to do it, but it opens a browser window at every start and still looks for Ollama (step 1 of the tidying plan in `architecture.md`).
- No sleep, and on again after a power cut (asks for the Mac's password): `sudo pmset -a sleep 0 disksleep 0 autorestart 1 womp 1`.
- **Sign-in after a restart.** Claude's sign-in and the Gmail token open only when the user is signed in. So the owner chooses:
  automatic sign-in (the app comes back by itself, the disk is then not encrypted by FileVault, the Mac must stand in a locked room), or FileVault on
  (safer if the Mac is stolen, but somebody must type the password after every restart). A UPS (battery against power cuts) helps in both cases.

## 5. Access for other people: a separate step

Today the app answers only on the Mac itself (`HOST=127.0.0.1`), and that does not change with the move. Opening it needs its own security review and
the owner's word, and never the open internet. The plan for that step:

- The app and the pages stay on `127.0.0.1`. One program in front (a reverse proxy) serves the **built** pages and passes `/api` on, over HTTPS with a
  certificate of the company. The development page server is never opened to a network.
- `AUTH_MODE=demo_required`, `ALLOWED_HOSTS` = the one name people type, secure cookies, one account for each person with their own rights, no shared one.
- macOS firewall on, only the HTTPS port, only from the network range the company's IT names. Remote Login only for the owner's key, or off.
- Questions for IT: a fixed address and a name for the Mac; who issues the certificate; which network range; whether a Mac with client papers may stand in
  that network; whether outgoing access to Google and Anthropic is allowed there.

## 6. What only the owner can do

Claude sign-in, Gmail connection, Mac password prompts, the choice about sign-in after a restart, a second disk, the questions to IT.
