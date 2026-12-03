# iPhone side — "Screen Time Snapshot" shortcut + automations

Capture point for [proposal 017](../../../../docs/proposals/017-screentime-ingest.md).
Built by hand on the phone (Shortcuts can't be exported to a file). It reads
Screen Time with the iOS 26 action **Get App & Website Activity** and POSTs a
plain-text body to the Cloudflare inbox. Nothing on the phone talks to the lab.

## The shortcut (accepts Text input: empty = snapshot, `final` = yesterday)

1. **If** Shortcut Input **is** `final` → Adjust Date (Current Date − 1 day) →
   *Set Variable* `Day`; Text `final` → *Set Variable* `Kind`.
   **Otherwise** → Current Date → `Day`; Text `snapshot` → `Kind`.
2. **Get App & Website Activity** for `Day`.
3. **Repeat with Each** activity item:
   - **If** Repeat Item › *App* has any value → **Round Number** (Repeat Item ›
     *Duration*, in **seconds**, Normal) → Text `App: [App] = [Rounded Number]`
   - **Otherwise** → same rounding → Text `Web: [Website] = [Rounded Number]`
4. **Combine Text** (Repeat Results, New Lines).
5. **Format Date** `Day` → Custom `yyyy-MM-dd`. **Format Date** Current Date →
   ISO 8601 with *Include ISO 8601 Time*.
6. **Text** — the body:
   ```
   Format: 1
   Kind: [Kind]
   Date: [Formatted Day]
   Sent: [Formatted Current Date]
   [Combined Text]
   ```
7. **Get Contents of URL** `https://ingest.kaermorhen.fyi/push` — POST;
   headers `Authorization: Bearer <SCREENTIME_PUSH_TOKEN>`,
   `Content-Type: text/plain; charset=utf-8`; Request Body **File** = the Text.
8. **If** Contents of URL **contains** `"id"` → nothing; **Otherwise** →
   **Show Notification** `Screen Time push failed: [Contents of URL]`.
   (Get Contents of URL only *errors* without a network; a 401/507 from the
   Worker counts as success to Shortcuts, so this check is what surfaces it.)

Observed output quirks (2026-12-03, iOS 26): iOS capitalises `Kind: Final`;
websites come with `http://`; without Round Number the duration renders as
`7,224.582 secs` (locale-dependent — keep the rounding).

**The push token lives inside this shortcut — never share it.** A shared
shortcut exports its headers. If it leaks: rotate (Worker README → Operate)
and update step 7.

## Automations (Shortcuts → Automation → Time of Day, Run Immediately, notify off)

As built 2026-12-03 (the user's schedule):

| Time | Action |
|---|---|
| 06:00, 07:00 … 23:00 | Run Shortcut "Screen Time Snapshot" (no input) |
| 00:05 | same, with input `final` — yesterday's complete day |
| 01:00, 02:00 | Run Shortcut "Screen Time Snapshot" (no input) — the new day so far |
| 02:01 – 06:00 | nothing |

The 00:05 `final` is the only send that covers yesterday's 23:00–24:00. If it
fails (phone offline at midnight), run the shortcut by hand with `final` the
next morning — the phone keeps ~4 weeks, and respawn lets a later final win.
Longest normal gap between sends: 02:00 → 06:00, inside the 6 h Kuma heartbeat.

One shortcut, many triggers: change the logic once, every automation follows.
