---
description: Pick agents from a roster of 100 (or let Claude pick), and they work on one request together.
---

# Team: a few people from a big roster

Request: `$ARGUMENTS`

`CH` means `python3 "${CLAUDE_PLUGIN_ROOT}/champon.py"`, or `python3 champon/champon.py` inside the TatsukiDesk repository.

## 1. Who works

- Empty, `list` or `名簿`: run `CH roster`, show the departments with their roles in short, ask what the owner wants done, stop.
- `id, id, id :: request`: the owner picked these. Use exactly them.
- Only a request: run `CH roster` and pick the **fewest** that can do it well, usually 2 or 3, never more than 5. Say in one line who and why, then start. Do not wait for an OK to read, think and draft.
- The request is to make a tool or an app: follow `build.md` instead; it stops for an OK before building.
- If the request is missing something only the owner knows and the work would be useless without it, ask that one question first.

## 2. Work

1. `CH role <id>` for each. Give the agent that text, the request, and the exact files or facts it needs.
2. Jobs that do not need each other run at the same time. Jobs that build on each other run one after another: many agents on one chain of steps makes it worse.
3. A job you can do in a minute yourself does not need an agent: follow the role's text yourself.
4. Read every result yourself. Where two disagree, check the facts; do not average them.
5. If the result will leave the owner's hands (a proposal, a post, a report), run `reviewer` last, unless it is already in the team.

## 3. Hand over

- One joined result, not a pile of reports. First the answer, then what is unsure, then the one next step for the owner.
- `CH used <id> ...` for the roles that really worked.
- Sending, posting, paying, booking and deleting stay with the owner.
