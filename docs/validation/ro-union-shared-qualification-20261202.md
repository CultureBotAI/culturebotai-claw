# Shared RO union qualification resources — validation proposal

Prepared from retained evidence on 2026-12-02. This document and its hash companion are unissued publication proposals.

The shared candidate adds one union qualification module, its schema and packaging tests. The maintained baseline refresh retains all 69 previous entries and adds exactly two, recording source commit `6c3bbf7cdc9a34c880d5aa9189bf95af0501a062`. The baseline update remains distinct from that initial source commit.
The baseline check, full and helper lint, and two selected type-check commands passed. The full pytest child passed 12,026 tests with 542 skips, 394 warnings and four subtests in 1,642.56 seconds; aggregate coverage was 87.73% against a 70% threshold. The supervisor reported exit 1 because a process-group row remained in its final observation. That original receipt is preserved.
A later read-only observation established dated absence of that owned group, without rerunning the suite. A separate required core coverage check passed and displayed 78% against a 60% threshold. The later observations do not rewrite the original supervisor result.
The offline build used a 2,054-file snapshot. The wheel contains 312 members with 288 source-equal members; the source distribution contains 683 members with 590 source-equal members. The reader checked 11 named resources, every included source member, actual wheel imports and the 71-binding baseline. It did not independently require all 71 authority paths to be present in the wheel.
Final publication commit, remote head and hosted CI evidence are unbound in this proposal. Prior unrelated publication CI does not cover this candidate.

| Operation | Child exit | Supervisor exit | Preserved-state check | Receipt SHA256 |
| --- | ---: | ---: | --- | --- |
| baseline-check | 0 | 0 | MATCH | 28ff4175b5275123e61be729acb94e76d0cd76c99a45a2320ee8c4ff85af6079 |
| build | 0 | 0 | MATCH | 8e293e97c0e9c17d022c0cc52c0ae896b3154ddbb0fbc0862f3b4fb53fd5e847 |
| core | 0 | 0 | MATCH | c84c8f75b40b879512bef6073381ebea8c08cd94bcd7de55d46ffd460174164b |
| full | 0 | 1 | MATCH | 4dfb700cbb55c6a728bca80ad72010288453b6139b8e024f7484342e2fa173d4 |
| full-lint | 0 | 0 | MATCH | cc7f750deff2c8bd4e72e7285020635dced21c8defc47d173280a005e248fe62 |
| helper-lint | 0 | 0 | MATCH | db636253fcf4493c4e80b089a1564bea851a88d11abf2556e719d05d8d599c84 |
| listed-mypy | 0 | 0 | MATCH | 058281fd1f79f580075c33ecfc34f4402c71fa29a6e7f6b316706afc25cfda6a |
| readback | 0 | 0 | MATCH | 02ef393c8a5be50dc236b803cb6c77bb7ca96af3f7a89749d8f2cd5c2ece6b95 |
| snapshot | 0 | 0 | MATCH | 30176a4cf73aac6cb1188d73c56d74b5f27ffc5fc1c367a011c0af2a9346c0ff |
| targeted-mypy | 0 | 0 | MATCH | 1a434493a2936cc0db7a93bdd72d71dad1e39d37b159b283075d6291829a2a02 |

Exact candidate files:

| Repository path | SHA256 |
| --- | --- |
| src/kg_microbe_governance/artifacts/scripts/authority_role_union_witness_qualification.py | b39b646503b3b54274e659231a9b0344b64fd86196ce0d3d07d4757e9670b6dc |
| src/kg_microbe_governance/artifacts/schema/authority_role_union_witness_qualification.yaml | edcb3bbd616ef9e8d8af4a730c3e940b39c41312c164b9e2bcf18ea33dfdfca5 |
| tests/test_authority_role_union_packaging.py | 10133e3e10b1e5ee6938a40758dfe5fec70dd9bf2306fc5c50128cde196d7ff8 |
| src/kg_microbe_skills/template_baseline.json | 68f4e8845f8e8c3135426d10fc927398a02e00a3eb49f5d2960698132ff0a6f0 |

The adjacent `executions.json` records result, stream, review and historical producer hashes. Private paths, identities, commands and source bodies are omitted. Hashes identify retained records; they do not make those private records publicly accessible.

The parameterized rendering helper accompanies this proposal. It is newly authored publication tooling, not the source used to run the historical checks. The exact historical producer bytes remain privately retained; their hash mapping does not assert re-execution or satisfy any separate execution-helper publication requirement.

No scientific approval, native admission, calibration credit or production credit follows from this engineering evidence. Package freeze, exact action bindings and an excluded production-path canary remain separate requirements.
