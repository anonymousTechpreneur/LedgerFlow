# Ledger Module

- **Purpose**: Atomic commit of READY drafts (`CommitService`), append-only reversal (`ReversalService`), and balance/statement/inventory reads (`LedgerReadService`).
- **Public Service**: `CommitService`, `ReversalService`, `LedgerReadService`.
- **Ports Used**: None.
- **Extend**: Add `TxnKind.RETURN` or GST/Tally export adapters (D6, D15).
