# AI phase specs

These are the phase specs produced by the Planner agent, as relayed to the Implementer and Tester agents by the
coordinating Claude Code session (see [../AI_COLLABORATION.md](../AI_COLLABORATION.md#implementation-sessions)).
The coordinator condensed the Planner's output into these files and occasionally added clarifications, which are
marked (e.g. `[COORD]`) or noted inline. They are **not** the Planner's verbatim text.

They are kept as relayed, apart from redaction: local absolute paths were made repo-relative or replaced with
placeholders such as `<temp-dir>`, and the local username was removed. `phase-1.md` also holds the overall phase
breakdown. From phase 2 on, section A holds the fix-ups from the previous phase's review, section B the new work, and
section C the Tester's checklist. `phase-7.1.md` is a short final fix-up round after acceptance.
