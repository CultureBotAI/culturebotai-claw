# EdgeMech coordinator restart archive

[prepare_coordinator.py.txt](prepare_coordinator.py.txt) preserves the public
source of `prepare_coordinator.py` at `5ff012d4897a` as plain text (6,953 bytes).
Its SHA-256 is `dabae0b27257a796f6d1cd5715b0e683843b1bd357e68566641787070ec06754`.
The Python module and the test file that imported it have been removed.
The November run used the private version identified below.

## November run

The private helpers supported the 2026-11-20 restart for EdgeMech issue 228.
The bootstrap prepared an isolated coordinator checkout from a selected
revision and recorded a private checkout receipt. The original source,
authorization, receipts and startup observations remain private. The owner
handles checkout trust manually. The automated responder was removed because
the visible panel could change between observation and input.

## Historical helper hashes

The first hash in each row identifies the private version used in November.
The second identifies the later parameterized source at `ff1c879b4c14`.
Those public successors did not run the restart. The published archive has
different bytes.

| Helper | SHA-256 of private version used on 2026-11-20 | SHA-256 at `ff1c879b4c14` |
| --- | --- | --- |
| `prepare_coordinator.py` | `03fbb3e2eaf51b5a09d4358030b5d30100263af5bbf0ed389772ca8f33a926b4` | `1362dd9503cab472a761bd49e64ef39f41fa6d0ff5e779a9bf6e798b17d3b040` |
| `answer_exact_trust_once.py` | `df9d1c84d45776fa5bcb69eb0127d32ff68fd5e148bbf451a5b4a08764ec39cb` | `b1163ce31a8860ad182942190423158688d043dfd64ebf083830dd18a72ca03f` |

`PROVENANCE.json` records the original hashes and their later association with
the parameterized files. The original receipts were left unchanged.
`VALIDATION.json` records the tests of the earlier public revision.

## Limits of the later checks

The checks at `9b7cebc8c63f` could leave a private receipt in the new checkout
or another repository (#1568). Git could also create intermediate directories
inside the canonical tree while resolving a destination outside it (#1569).
The later command-line exit still allowed callers to import those operations.
The text archive supplies no command or importable module.
