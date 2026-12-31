# EdgeMech recovery of 2026-11-25: counts and checksums

This is the public record of the source that ran during the recovery for
[EdgeMech issue 228](https://github.com/CultureBotAI/EdgeMech/issues/228).
It holds counts, sizes, times and SHA-256 checksums only. The source itself, and
the messages and prompts inside it, are kept privately and are not published.

| File | What it holds |
| --- | --- |
| `archive/MANIFEST.json` | For each of the 89 source files: size and SHA-256 of the private original, and of the redacted copy made on 2026-11-26. Unchanged since then. |
| `PROVENANCE.json` | Scope, cut-off time, counts, and the checksums of the inventory, the manifest and five files that came from outside. |
| `VALIDATION.json` | The checks run on 2026-11-26 against the private originals. Its 16 tests belong to the tools as they were at `1553bda1`. |

## Scope

- The inventory ends at 2026-11-26T04:34:24.017Z and covers four local sessions.
  Other hosts and sessions were not searched.
- 63 root calls were classified: 24 changed something and are included, 39 only
  read and are left out. With three metadata writers, two review writers and two
  recovery-state writers the total is 31 calls: 31 wrappers, 31 shell commands
  and 27 Python scripts.
- Nothing in the record was run again to make it.

## What this record can and cannot show

Someone who holds a private original can prove that it is the file listed here.
Nobody can rebuild the source or check it line by line from this folder.

Until 2026-12-31 this pull request also carried the 89 redacted source files, an
extraction tool, a checker and their tests. The redaction replaced identifiers and
home folders but left free text, so the files were removed. The tool was removed
with them: it let free text through, and a new one must leave it out by design.
The checksums under `public` in the manifest belong to those removed copies.
