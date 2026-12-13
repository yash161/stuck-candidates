# Raw agent session logs

These are the full transcripts of the AI agent sessions used to build this project.
They are copied byte for byte from where each agent saved them. Nothing was edited,
trimmed or redacted. Each file is JSON Lines: one event per line (my messages, the
agent's replies, tool calls and tool results).

| File | Agent | Time (UTC) | What it covers |
|---|---|---|---|
| `claude-code/16a67248-526f-41f8-b5ce-84df65eb75f2.jsonl` | Claude Code | 12 Dec 22:38 to 13 Dec 04:49 | The main session: definition, design and plan, the build, tests, web page, CLI and email feature, the folder restructure, the fixes after the audit, the demo rehearsal and the GitHub repo. It was compacted twice when it ran out of context; the summaries are inside the file. |
| `claude-code/16a67248-526f-41f8-b5ce-84df65eb75f2.compact-call.jsonl` | Claude Code | 12 Dec | The model call that wrote one of those compaction summaries, saved by Claude Code next to the main session. |
| `claude-code/c6cb861c-bb10-4b37-a55b-5fbb008da5e6.jsonl` | Claude Code | 12 Dec 23:06 to 23:10 | A separate session that wrote the messy test files in `fixtures/`, the 20,000-row generator and the golden answers in `tests/golden/`, without touching the tool's code. |
| `codex/rollout-2026-12-12T19-13-19-01a26d63-fe02-7733-af86-c294ba3a7ac3.jsonl` | Codex | 13 Dec 03:13 to 03:22 | An independent audit of the finished project against the brief, with no permission to change files. Its findings, including a broken quote mark that could hide a candidate, were then fixed in the main session. |

The main session was still running when it was copied, so its copy ends at
13 Dec 04:49 UTC, while the logs were being added.

## Checksums (SHA-256)

```
7c8cf67a1a02b822b138f0041f5ee6493e3c4013688d7c2316c6f4317531821c  claude-code/16a67248-526f-41f8-b5ce-84df65eb75f2.jsonl
0e2a6d8162701958b90e7186c77258bc5ab50bdaf56eb6e8bcce50ac46a3f1e5  claude-code/16a67248-526f-41f8-b5ce-84df65eb75f2.compact-call.jsonl
4f0598a7da7f45fa1b0fdd08e822527b507dd284fb62c3f6ee51949762032362  claude-code/c6cb861c-bb10-4b37-a55b-5fbb008da5e6.jsonl
4fe6fa65d17e9e4e3eae48133eedba5b0721c59b866140e8baf271c44f3d40be  codex/rollout-2026-12-12T19-13-19-01a26d63-fe02-7733-af86-c294ba3a7ac3.jsonl
```

Check them with `cd logs && shasum -a 256 -c` and paste the block above.
