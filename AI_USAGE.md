# AI usage

**Tool:** Claude (Anthropic). It wrote the code, the tests and the first draft of these documents.

**Key prompt:** the challenge page, with the instruction to complete the task (originally in Hindi: "is task ko pura kro").

**Problems found and corrected while building**
- The first version recalculated a client's full balance for every outgoing row. In a benchmark, a 1,000-row upload took 3.05 s once the client had 100k entries. Balances are now read once per batch (0.07 s).
- Very large ids in the URL would have been too big for SQLite and caused a server error. They now return 422, with a test.
- A test helper was dropping query parameters, so one isolation test failed for the wrong reason. The helper was fixed.
- The tests were checked by breaking the code on purpose: weaker locking, a missing firm filter in two places, and a wrong sign on reversals. Tests failed each time.

**My review**
- TODO (Ravi): what I checked, changed or rejected myself.
