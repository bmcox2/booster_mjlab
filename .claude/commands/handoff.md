---
description: Save where this task stands to its plan file so I can /clear and continue in a fresh session
---

I'm about to `/clear` (or switch tasks). Save the state of the current task so a fresh session can pick it up from the files alone. Be quick and cheap: don't reread files you already know, don't run anything.

1. Pick the file: the plan in `notes/plans/` this work belongs to (ask me in one line only if it's truly unclear). $ARGUMENTS may name it.
2. In that plan, replace the `## Handoff` section (create it at the end if missing; there is only ever one) with:
   - `Updated: YYYY-MM-DD`, one line on what we were doing.
   - **Done this session:** short bullets, with exact commands, run IDs, files changed.
   - **In flight:** anything running (where: laptop / club PC tmux name / W&B run), and how to check on it.
   - **Decided:** decisions and why, in a line each (things a new session would otherwise re-debate).
   - **Next:** the very next 1–3 steps, concrete enough to start without rereading this chat.
   - **Gotchas:** dead ends or traps hit this session, if any.
   Keep it under ~25 lines. Facts only, don't invent results.
   Also make the **Status** lines at the top of that plan true: replace them (done / open / not started per step), never append; results belong in the step's section or the log.
3. If "Current focus" in `CLAUDE.md` is now wrong, fix that one line. Don't touch `notes/log.md` (that's `/log-session`, at the end of the day).
4. Reply with the file path and a one-line starter prompt for the next session, e.g. `Continue <task>: read the Handoff in notes/plans/<file>.md`. Don't commit.
