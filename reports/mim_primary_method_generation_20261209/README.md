# Stable MIM primary mapping method rehearsal

The ordinary Claw generator at `ce1892be1249f919d058dfba29c8c765ba10adda` produced 2,300 diagnostic SSSOM rows from 2,144 permanent owners. The complete registered prefix through `MIM:0002144` supplied unchanged owner YAML. The compatibility input held the three original generated rows for that subject. The KG input was the original unified file `f1314a41ede9b143c595399ada5178e52306364e69b467810cf71e7cdc4be23d`. The two provider label functions replayed the recorded label resolution in native generation `98039a72d330009ce2de60b2562720d0f4d70b06c28dcf99426e15f4c5f05963`.

The Claw canary reconstructed the archived primary row, checked both scientific reviews with the captured Claw review parser, and reopened the three-row result. Both adjacent assertions retained their payloads. [Single-owner canary](owner-canary.json)

The complete comparison checked all 2,144 individual owner hashes. The 2,299 other mapping rows and the alias-suppression table retained their exact bytes. The selected row changed `mapping_justification` from `semapv:ManualMappingCuration` to `semapv:CompositeMatching`, and `confidence` from `0.99` to empty. [Physical comparison](comparison.json)

| Artifact | SHA-256 |
| --- | --- |
| SSSOM before enrollment | `3120e359fadec9afeb54a7e922961ebcbd3f3f08b5a8fd9b1a47966743a8ab62` |
| SSSOM with enrollment | `c67e2215182841083ab16d42ca2ebd0fa71955da37e4537d29833fdc44ec7911` |
| Alias suppressions at the enrolled input path | `853c9366c56d606a216e9760ff755560afd84bdca8a5f61e14944d00dcd39f59` |
| Enrolled generation manifest on M1 | `a48fffcc1e71d02ecafd3a29112ee45cb6643fc467837f50161ff1b0e0e72dc1` |

The row comparison uses the baseline generated at the same physical MIM path, since suppressions retain source paths. A separate baseline at pre-enrollment MIM commit `39ff4329e0c48574d48fd2f1fb4184334508ee63` reproduced the baseline SSSOM checksum under the authenticated Claw producer. The enrolled MIM commit was `18297546da359b66503d2579a0b5256780096c0d`. MIM's independent reconstruction matched all three native files in both scoped generations.

To reproduce, stage the owner prefix in a fresh detached MIM worktree using `scripts/adhoc/stage_reviewed_primary_scope.py`. On the enrolled source also stage the two reviewed bundles with its `--reviewed` option. Run `scripts/adhoc/run_reviewed_primary_generation.py` for each selection with the same historical KG source and recorded label generation. Its `--compare-to` option checks an enrolled run against the complete native baseline. The separate `scripts/adhoc/check_reviewed_primary_method.py` checks the first owner against the original archived TSV.

The unrestricted 9,980-owner trial encountered the existing invalid-CAS check for `MIM:0000862` before writing a candidate. The complete historical generation requires its separately reviewed CAS dispositions and registry retirement evidence. The scoped result supplies no change to release decisions. [Scientific review](https://github.com/CultureBotAI/MediaIngredientMech/pull/1851) · [MIM contract](https://github.com/CultureBotAI/MediaIngredientMech/issues/1856)
