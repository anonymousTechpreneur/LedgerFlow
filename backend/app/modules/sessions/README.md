# Sessions Module

- **Purpose**: Manage parallel interruptible draft sessions (`DRAFT`, `PAUSED`, `READY`, `COMMITTED`, `CANCELLED`), event logs (`draft_event`), optimistic concurrency, and open clarifications.
- **Public Service**: `SessionService`.
- **Ports Used**: None.
- **Extend**: Add real-time SSE push on session mutation (D11).
