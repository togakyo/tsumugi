# Multiple projects and handoffs

[← tsumugi](../README.md) · **English** | [日本語](projects.ja.md)

```bash
tsumugi dashboard --all-projects
tsumugi status --all-projects [--json]
```

The overview reads saved data only and never ingests. A broken project does not hide the others. The dashboard lists up to five actions across projects (see [Today's improvements](review.md#todays-improvements)); `status --all-projects` lists up to five Recommended proposals and up to five pending Review proposals with related sessions.

## Reusing a deployment in another project

1. Find deployments with `tsumugi examples` or `tsumugi dashboard --all-projects`. The CLI list and previews support `--json`.
2. In the **destination** registered repository, run the listed `tsumugi examples --from <source key> --id <proposal ID>`. Check the text, scope, target and possible duplicates or contradictions with existing rules. Project-specific names or commands may remain.
3. Only if you want it, run the command ending in `--add` from the preview. It adds a pending, medium-risk proposal to the destination's `.tsumugi/proposals.json`. The original evidence, approval and conversation history are not copied. Adjust it, then approve and apply it as usual.

Listed are low-risk instructions, skills and prompts in the current proposals whose approved revision is deployed and whose output files still match. When the signal behind a proposal was recorded at deployment, its trend is that signal's recurrence, the same figures as in the history view and Recent results. Otherwise, for the latest single deployment, the verification rate is compared when there are at least three editing sessions on each side, and the failure rate when there are at least ten tool calls on each side. "Improving" is shown when at least one comparable metric improved and none got worse. Causation is not determined.

## Feeding improvement trends into new proposals

When the latest single deployment meets the conditions above, analysis in `tsumugi analyze`, `distill` and `run` attaches a "deployment history (reference)" note to related signals in the same project. See it in the terminal and in `.tsumugi/digest.md`.

- A case for the same signal is preferred; otherwise the latest case sharing a dimension such as verification or tools is used. Related candidates are generated first, for both rules and LLMs. Approval and deployment are never automated.
- The VS Code digest and the LLM input get the proposal type, ID, before/after counts and a caveat. Past proposal text and conversations are never copied in, and nothing is shared with other projects automatically.
- Up to 50 mappings and measurements, including the one being measured, are kept in local SQLite. A case is dropped when it no longer shows improvement, and on the next analysis after an undo, a revoked approval or a change to the target file.

## Handing off to another agent

```bash
tsumugi handoff --goal "Compare option 2" --decision "No paid plans" --result "Option 2 on hold" --next "Re-measure the baseline" --stdout
tsumugi handoff --goal …   # saves to .tsumugi/HANDOFF.md (a timestamped name if it exists)
```

- Goal, decisions, results and next steps contain only what you pass (nothing is inferred from conversations). Decisions and the like can be given several times. Text is masked and URLs are hidden.
- Added automatically: the Git HEAD and the number of changes in the project folder (no file names), collection status, proposal counts, the latest proposal generation by source and up to five proposals to review.
- An existing `HANDOFF.md` is never overwritten and symlinks are not followed. The file mode is 600 (owner only). Do not pass secrets as arguments, and review the content before sharing it.

## Keeping one handoff file for every agent

Run this once in the project folder. The setting is stored per project on this machine.

```bash
tsumugi handoff --auto --goal "Stabilize verification" --decision "Stay within the free tier" --next "Review the comparison"
```

Tell the next agent: "Read `.tsumugi/HANDOFF.live.md` before you start."

- You can edit the notes section at the top directly. Handwritten notes are not masked, so keep secrets out. Do not edit below the automatic-update marker.
- Git state, event and prompt counts, collection status, proposal and deployment status and items to review are updated after CLI analysis, generation, review, deployment and undo, after successful dashboard actions, and on each daemon cycle. Nothing is written when nothing changed.
- `tsumugi handoff --auto` updates immediately; `tsumugi handoff --stop-auto` stops updates and keeps the file.
- If the generated part was modified, tsumugi warns instead of overwriting. Save what you need elsewhere, then run `--auto` again. A failed update never reverses an approval or deployment.
