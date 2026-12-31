# EdgeMech coordinator preparation

The owner handles every checkout trust prompt manually. A panel can change
between observation and input, even if the pane identity still matches.
The automated responder has been removed.

## Historical helper hashes

These SHA-256 values come from the 2026-11-20 provenance record for EdgeMech
issue 228. The second column identifies the private originals. The third
identifies the parameterized files at `ff1c879b4c14`, before the output checks
and the removal of the responder.

| Helper | Original SHA-256 | SHA-256 at `ff1c879b4c14` |
| --- | --- | --- |
| `prepare_coordinator.py` | `03fbb3e2eaf51b5a09d4358030b5d30100263af5bbf0ed389772ca8f33a926b4` | `1362dd9503cab472a761bd49e64ef39f41fa6d0ff5e779a9bf6e798b17d3b040` |
| `answer_exact_trust_once.py` | `df9d1c84d45776fa5bcb69eb0127d32ff68fd5e148bbf451a5b4a08764ec39cb` | `b1163ce31a8860ad182942190423158688d043dfd64ebf083830dd18a72ca03f` |

`PROVENANCE.json` and `VALIDATION.json` describe that historical revision.
Their file lists, hashes and test counts apply only to that revision.
The association was recorded during repair. Original execution receipts
remain private and unchanged. Current receipts record the executing helper's
own hash.

## prepare_coordinator.py

Purpose: create one isolated EdgeMech coordinator clone from exact selected PR
metadata, preserving the previously selected code commit and allowing only
Markdown changes between it and the selected head.

Inputs are an explicit CLAW root, request file, selected/prior PR JSON containing
headRefOid and headRefName, a fresh absolute destination and private receipt,
and a feature branch. The helper validates configuration, resolves EdgeMech
through RepositorySettings and checks its identity and clean state inside the
EdgeMech LockManager context. Before cloning it checks that both outputs
resolve outside the canonical checkout. It checks the receipt location again
before writing. It requires **an explicit absolute
OPENCLAW_WORKSPACE** in the merged selected CLAW .env/environment and uses that
workspace's locks directory. Exported values take precedence. Relative or absent
workspace settings are refused; the isolated helper checkout's default workspace
must not silently become a different coordination ledger.

Output is one private actual checkout receipt binding the helper, request and
selected/prior metadata hashes, canonical and isolated identities, selected
commit and observed changed paths. Input changes during cloning fail closed.
A partial clone is retained on failure; the helper does not delete it, retry,
launch a worker, write canonical records, merge or answer a prompt. The shared
clone depends on its source object store. This bootstrap is for the reviewed
documentation-only selection; it is not a generic code-adoption mechanism.

Use --help for required options. The invocation requires --apply in addition to
the caller's existing user authorization. Run it with the configured CLAW Python
environment. A new selection or failed attempt needs its own review and fresh
paths; do not rerun it to reproduce an old receipt.
