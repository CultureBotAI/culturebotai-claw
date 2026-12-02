# Shared SKOS snapshot qualification resources — validation

Prepared from closed receipts on 2026-12-02 for source commit `f9d36d9d7e4316b36fab79ffe3a1de3d84d036dc`, parent `ba2d2b20f056acae000e4183272e2779bd542de3`. This separately named publication candidate leaves the earlier RO-union validation record and its provenance bytes unchanged.

The source adds a SKOS snapshot qualification module, schema and tests. The existing union packaging test now compares the complete canonical baseline and fixed union-resource hashes instead of hardcoded inventory counts. The maintained baseline refresh preserves the 71-entry beforeimage and generates 73 entries with source_ref equal to this source commit; no baseline was hand-edited. Exact source count is 2060, with 2056 prior members unchanged.

The complete suite passed 12,044 tests with 542 skips, 394 warnings and 104 subtests in 1,692.92 seconds. Child and supervisor both exited 0, postguards matched, and no timeout, cleanup error, signal or remaining owned group was recorded. Aggregate coverage 87.78% exceeded 70%. The separately required core report displayed 78% against 60%, using the full suite's coverage data; aggregate coverage was not substituted for that check.

Seven short modes passed with matching guards: baseline check, focused 17 tests / 100 subtests, the fresh old-inventory contrast, full/helper lint, and listed 138-file/targeted 1-file type checking. The contrast wrapper passed after catching the exact obsolete 69 assertion against the authenticated 73-entry baseline (removing the two union paths leaves 71); it does not claim the old test passed.

The offline build used an exact 2060-file snapshot with only the actual maintained-baseline overlay. The wheel has 314 members with 290 source-equal members; the source distribution has 686 members with 593 source-equal members. The reader checked 13 named resources, every included source member, actual wheel imports/schema loading and baseline 73. This does not claim every 73 authority path is packaged, nor that a runtime was installed.

Prior failures remain retained: initial candidate lint discovered I001 under the orchestration working directory; the identical candidate passed after running lint in its own root. The first inventory-contrast draft had an expected-statement whitespace mismatch found before use; its separately named correction supplied the successful contrast. Root's reported outer focused-name collision occurred before child dispatch. The previous RO-union full child 0 / supervisor 1 and later dated absence/core observations remain in the unchanged historical record, not rewritten by this successful SKOS run.

The provenance companion records exact source, receipt, stream, producer and independent-readback hashes. It contains no private operational paths, source bodies, credentials or native identities. Historical executed producers remain privately retained; hash references neither publish those sources nor close all issue 228 provenance work. This new narrative/provenance pair was authored after validation and was not part of the tested or built snapshot.

| Check | Child / supervisor | State | Receipt SHA256 |
| --- | --- | --- | --- |
| baseline-check | 0 / 0 | MATCH | 79eb093c0b429db3978f2063e44f4f9836bec2567caa8f7ec134c9fdb48bc054 |
| inventory-contrast | 0 / 0 | MATCH | 70b0ca7e0edb6cc022613127d1806ef103309a9012ed01d8f90e3f97ad04560d |
| focused | 0 / 0 | MATCH | f826a4d3a5ce8f258e70cf3ed81bb5b506f1fe73e611665e7c88c775c7ac4c34 |
| full-lint | 0 / 0 | MATCH | d31b21de829620e4138ee4bf9b2e67cb740ec5e486f737d5ba53757cc9ebee93 |
| helper-lint | 0 / 0 | MATCH | 406172c4cb43dbb9e28caa88bc3e6d3a52c7004d5fb75f88b0766d280bc17137 |
| listed-mypy | 0 / 0 | MATCH | 2698d959b354b01096310f218b2d32deb0ccac89d74d3ca8e86f08ab9795d061 |
| targeted-mypy | 0 / 0 | MATCH | 8cc945615e240d9d66ba283f98ecda959481e46271b15b47def397aa13b58d7b |
| snapshot | 0 / 0 | MATCH | 0c992cdd963817dd15e654a15cbeb3544abc955a76a5796f3525a563c10bf150 |
| build | 0 / 0 | MATCH | ab65981729b2fe6d345ba0c2c578051ae31c01e2a419d48b789864c6b729cef6 |
| readback | 0 / 0 | MATCH | 457a3c7528a87e308d96035d38a69e3e9ccbcee908b6e57ecfe5d0859d7f4488 |
| full | 0 / 0 | MATCH | 2ebebaef123301c81488c3e013557afed79714d4c1d6b75099db686a3f56bf74 |
| core | 0 / 0 | MATCH | c1d2d720a12e841564b5f0e7a2942ba141ed4c741b063a2efeb0b1c8932dc20b |

Source and test hashes are enumerated in `../../scripts/adhoc/provenance/skos-snapshot-shared-qualification-20261202/executions.json`; baseline SHA256 is `c1c9bcf07f21e26d748a061da8934c11170c5ed66e21867798a661049d2b398b`.

No qualification, native admission, scientific approval or calibration/production credit follows from these engineering checks. Publication commit, remote head and hosted CI remain unissued in this candidate. Existing source-wide quotation and permission limits are unchanged.
