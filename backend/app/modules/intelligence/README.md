# Intelligence Module

- **Purpose**: Cost-aware utterance pipeline (`fast_path` -> `shortlist` -> `AgentRuntime` -> `grounding` -> `translator` -> `SessionService`/`CommitService`).
- **Public Service**: `UtterancePipeline`.
- **Ports Used**: `AgentRuntime`, `QueryExecutorPort`.
- **Extend**: Add specialist agents behind `AgentRuntime` (D19) or switch context policy in `context.py` (D17).
