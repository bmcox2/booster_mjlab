---
description: Add a dated entry to notes/log.md for this work session and update CLAUDE.md
---

Help me log this work session.

1. Read the **last ~150 lines** of `notes/log.md` (the newest entries and the `## Next` section) to match the format. Don't read the whole file; older months are in `notes/archive/log_YYYY-MM.md`. If the newest dated entry is from an earlier month than today, first move that month's entries (everything above `## Next` except the header) to `notes/archive/log_YYYY-MM.md` (same header style as the existing archives) and update the "Older months" line at the top of `notes/log.md`.
2. Ask me (briefly, in one message) for anything you can't infer: what I ran (task, num-envs, iterations/time), WandB run ID(s), what the graphs showed, how it looked in `play` / sim2sim / on the robot, problems hit and how I fixed them, and what's next. Use anything I've already said in this conversation or in $ARGUMENTS instead of asking again.
3. Insert a new entry headed `## YYYY-MM-DD: <short title>` (today's date) **above `## Next`**, with subsections only where there's content (Setup / Runs / Results / Problems & fixes / Takeaways). Include exact commands and run IDs. Keep it factual and concise. Don't invent results.
4. Update `## Next`: remove items that are done (they now live in the entry), add new ones. Keep it a to-do list, not a diary.
5. Update `CLAUDE.md` only where the current state changed: "Current focus", "What to use now" (new best run, dataset, voice...). Keep it short: one line per fact, details go in `notes/` (new modules or tool flags → `notes/guides/code_map.md`). For a real milestone add one line to `notes/milestones.md`. For a real milestone also update the Status table / Highlights in `README.md` (the public showcase page). Replace outdated facts instead of appending history. Do the same for the **Status** lines at the top of the plan you worked on, and for `notes/README.md` / `notes/roadmap.md` if a plan or step started or finished.
6. Show me the diff, then suggest the git commands to commit and push to `gesture-tracking`. Don't push without my OK.
