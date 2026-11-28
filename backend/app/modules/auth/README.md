# Auth Module

- **Purpose**: Owner setup, password login (argon2id), multi-device server-side sessions, double-submit CSRF, and per-IP/user rate limiting.
- **Public Service**: `AuthService` (`setup_owner`, `login`, `authenticate`, `logout`, `list_devices`, `revoke_device`).
- **Ports Used**: None.
- **Extend**: Add staff roles by checking `principal.role` in service methods (D9).
