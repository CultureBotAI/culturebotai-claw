# Native MIM SSSOM generator scratch footprint

The stable generator now writes only the compressed KG mapping to scratch for its two path-based readers. In legacy mode it also stages each distinct, present validation-stamp input. The complete captured inputs still enter native source validation, publication drift checks and the generation manifest. Source-binding validation uses its own existing workspace when selected.

| Selected native generation | Captured paths | Present files | Source bytes captured | Source bytes needed in scratch |
| --- | ---: | ---: | ---: | ---: |
| December diagnostic with 2,144 registered owners | 2,177 | 2,176 | 23,813,128 | 13,377,975 |
| November historical generation, reconstructed input snapshot | 29,126 | 29,125 | 4,340,454,384 | 13,377,975 |

The December run executed the ordinary stable generator and SSSOM validator on M1 at `cf734cef86144703f1f7a43378f128bdb55c2a5c`. All 2,300 rows and the complete suppression table matched the prior validated run at `ce1892be1249f919d058dfba29c8c765ba10adda` byte for byte. The separate comparison reopened all original and candidate source digests and every generation-manifest field, accounting for the changed Claw operator, captured source code and output locations. Both manifests identify the same MIM and KG revisions. [Physical comparison](stable-diagnostic.json)

For the November input measurement on M5, the archived generation selected MIM `7bcc5a5b156b4117970b76ed6cb617e7b3c89a6e`. The subsequently published canonical file has a different digest. The read-only reconstruction took its exact beforeimage from the recorded Git revision. Every other source digest and the recorded absent file were checked in place. The resulting 4,327,076,409-byte reduction concerns temporary input copies. Candidate outputs, native transaction space and in-memory validation have separate requirements. [Original snapshot measurement](historical-snapshot.json)

Use `scripts/adhoc/check_mim_sssom_staging_1389.py --help` for the readback. Specify both trusted manifest digests and both operator checkouts for a product comparison. To measure the original November manifest, pass its SHA-256 `98039a72d330009ce2de60b2562720d0f4d70b06c28dcf99426e15f4c5f05963` and `--archived-mim-root` for its original checkout. The historical input measurement and the December scoped native run have their own evidence. The complete December source and its scientific reviews remain required for release.

## Full historical replay on December 9

The November 27 generation and the December 9 M1 replay both used the historical MIM commit `7bcc5a5b1` and KG-Microbe commit `f10fb3909`. The original Claw producer was `7070392fc`. The replay ran `7da4dd7b33`, with native external SSSOM validation enabled. The November mapping set's recorded date was November 16. [Original archive readback](historical-original-products.json)

All 3,543 rows and the complete SSSOM file matched byte for byte at SHA-256 `a8928a885c5dd9f0cd3620c28bd502bdf41ae2e826e5aa83b0767f27f25de670`. Both runs cover 3,368 historical owners. The five mandatory CAS holds and the two retired CAS claims have matching complete reviewed requests, input evidence and physical dispositions. The 21 alias suppressions contain 25 file references. Replacing only their verified native source roots in the original records reproduced the entire replay suppression file, including its ordering, field values and TSV formatting. The original and relocated suppression SHA-256 values are `e952e44bbbb710e44f54ee02a9a018ac2369e686a49709895b38e78cfd25a4ff` and `60c3040b7eb1dba370cc67318c98962e96b42e2c497e64ce7bc55b4554e2fbbd`.

The replay staged 13,377,975 bytes from a 4,341,230,776-byte captured snapshot. Its manifest tracked the same KG input and all 29,109 original MIM inputs. The current Claw code additionally checked two absent MIM method-selection inputs and expanded its own tracked input list from 16 to 19. Each changed producer file and captured digest is identified in the comparison. The replay manifest SHA-256 is `86754be99eaf3b0d6f2f74c4e1720c842a8a2d6bbad631fb7b5c0bde057ce0e6`. [Complete physical replay comparison](historical-replay.json)

Run `scripts/adhoc/compare_historical_mim_generation_1389.py ORIGINAL/generation.json --replay REPLAY/candidate.sssom.tsv.manifest.json --replay-sha256 DIGEST` with both physical TSVs beside each manifest. The full December registry has its own input and approval requirements.
