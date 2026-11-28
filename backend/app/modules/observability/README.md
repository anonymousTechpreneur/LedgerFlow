# Observability Module

- **Purpose**: Hash-chained `audit_log`, `pipeline_run` trace recording, `llm_call` logging, and debug API endpoints.
- **Public Service**: `AuditService`, `RunRecorder`, `LlmCallRecorder`, `verify_business_audit_chain`.
- **Ports Used**: None.
- **Extend**: Add OpenTelemetry span export inside `core/tracing.py` (D13).
