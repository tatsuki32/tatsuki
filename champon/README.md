# Champon

Talk about a tool you want. Claude writes a one-page plan, waits for your OK, and then a small team builds, tests and checks it.

- On the Desk: `/champon <what you want>`, `/champon 録音` (reads the newest Transcribe recording), or "Talk and build" in the Desk's `/` list.
- On another computer: `claude --plugin-dir <this folder>`, then `/champon:build <what you want>`.

| Part | What it is |
|---|---|
| `commands/build.md` | the steps |
| `agents/` | six roles: planner, designer, builder, tester, breaker, screen |
| `roster.txt`, `commands/team.md` | 100 roles waiting for free; pick up to 5, or let Claude pick (`/team`, `/champon:team`) |
| `champon.py` | projects, the owner's OK, what may be sent outside, the last check |

## Outside AIs (all optional)

| AI | Free? (checked 2026-12-21) | Used here |
|---|---|---|
| Gemini API | free tier | yes, keychain `tatsuki-desk-gemini` |
| OpenRouter `:free` models (GLM, Nemotron, Gemma) | 50 requests a day | yes, keychain `tatsuki-desk-openrouter` (account `api`) |
| DeepSeek, Grok | no free model on OpenRouter | no |
| Codex CLI | reported to need a paid ChatGPT plan | no |

Free tiers may use what is sent to improve their products. Projects made with `--client` never send anything to an outside AI; for the others, keys, mail addresses, phone numbers and the words in `tools/banned-words.local.txt` are removed first.

Test: `python3 champon/tests/test_champon.py`
