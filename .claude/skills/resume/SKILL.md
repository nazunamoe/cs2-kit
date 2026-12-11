---
name: resume
description: Resume the active CS2 project from its saved machine state
---

1. Get the project with `python tools/project.py where`.
2. Run `python tools/agent.py resume --project <name> --json` using the explicit folder name.
3. If `unanswered_requests` is not empty, that prompt was cut off mid-turn (power cut, crash) and comes before the gate status, even when the status is PASS: work out how far it got (generator hash, files, its session transcript), finish it, then run `agent.py resume --project <name> --ack`. Its `project` may differ from the active one.
4. Read `STATUS.md` and only the referenced current generator, gate, or observation files needed for the next action.
5. Execute the returned `next_action`; do not restart the build or replay old photo analysis.
6. If there is no state, run `agent.py doctor`, read `TASK.md`, and start the remaining workflow rather than guessing a generator.
