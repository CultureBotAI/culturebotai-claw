# Native MIM SSSOM generator scratch footprint

The stable generator now writes only the compressed KG mapping to scratch for its two path-based readers. In legacy mode it also stages each distinct, present validation-stamp input. The complete captured inputs still enter native source validation, publication drift checks and the generation manifest. Source-binding validation uses its own existing workspace when selected.

| Selected native generation | Captured paths | Present files | Source bytes captured | Source bytes needed in scratch |
| --- | ---: | ---: | ---: | ---: |
| December diagnostic with 2,144 registered owners | 2,177 | 2,176 | 23,813,128 | 13,377,975 |
| November historical generation, reconstructed input snapshot | 29,126 | 29,125 | 4,340,454,384 | 13,377,975 |

The December run executed the ordinary stable generator and SSSOM validator on M1 at `cf734cef86144703f1f7a43378f128bdb55c2a5c`. All 2,300 rows and the complete suppression table matched the prior validated run at `ce1892be1249f919d058dfba29c8c765ba10adda` byte for byte. The separate comparison reopened all original and candidate source digests and every generation-manifest field, accounting for the changed Claw operator, captured source code and output locations. Both manifests identify the same MIM and KG revisions. [Physical comparison](stable-diagnostic.json)

For the November input measurement on M5, the archived generation selected MIM `7bcc5a5b156b4117970b76ed6cb617e7b3c89a6e`. The subsequently published canonical file has a different digest. The read-only reconstruction took its exact beforeimage from the recorded Git revision. Every other source digest and the recorded absent file were checked in place. The resulting 4,327,076,409-byte reduction concerns temporary input copies. Candidate outputs, native transaction space and in-memory validation have separate requirements. [Original snapshot measurement](historical-snapshot.json)

Use `scripts/adhoc/check_mim_sssom_staging_1389.py --help` for the readback. Specify both trusted manifest digests and both operator checkouts for a product comparison. To measure the original November manifest, pass its SHA-256 `98039a72d330009ce2de60b2562720d0f4d70b06c28dcf99426e15f4c5f05963` and `--archived-mim-root` for its original checkout. The historical input measurement and the December scoped native run have their own evidence. The complete December source and its scientific reviews remain required for release.
