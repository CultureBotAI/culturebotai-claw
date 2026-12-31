"""CLAW #1507, 2026-12-28. Integrate the installed bundle with GapMech QC.
Input is the isolated installation from gapmech_install_20261228. Without
--apply print only the planned native paths. Never write governed artifacts.
"""
from hashlib import md5
from pathlib import Path
import os
import sys
import tempfile

from gapmech_install_20261228 import LockManager, WORK, PIN, git, verify

if sys.argv[1:] not in ([], ["--apply"], ["--followup"], ["--followup", "--apply"]):
    raise SystemExit("Use --followup for an existing installation and --apply to write")


def change(path, old, new):
    before = (WORK / path).read_text()
    assert before.count(old) == 1
    result[path] = before.replace(old, new)


with LockManager().lock("gapmech", "native-contract-integration", timeout=120):
    verify(WORK)
    assert git(WORK, "branch", "--show-current") == "admit-1507"
    assert (WORK / "scripts/.vendored_canon_ref").read_text().strip() == PIN
    result = {}
    schema_digest = md5((WORK / "src/gapmech/schema/mech_shared.yaml").read_bytes()).hexdigest()
    assert schema_digest == "fcc5db95893a7e29201f98254c548178"
    change("src/gapmech/schema/gapmech.yaml", """    slots:
      - timestamp
      - curator""", """    attributes:
      timestamp:
        range: datetime
        required: true
        pattern: '^20[0-9]{2}-'
        description: ISO-8601 time of the change, in the years 2000 through 2099.
    slots:
      - curator""")
    result["src/gapmech/schema/gapmech.yaml"] = result["src/gapmech/schema/gapmech.yaml"].replace(
        "  timestamp:\n    range: datetime\n    required: true\n    description: ISO-8601 time of the change.\n", "")
    if "--followup" in sys.argv:
        change("docs/record-review-profile.md", "[review-record](../.claude/skills/review-record/SKILL.md)",
               "the `review-record` skill")
        for path, contents in result.items():
            print(path)
            if "--apply" in sys.argv:
                temp = (WORK / path).with_suffix(".tmp-gap-admission")
                with temp.open("x") as stream:
                    stream.write(contents)
                os.replace(temp, WORK / path)
                assert (WORK / path).read_text() == contents
        sys.exit()
    change("tests/test_schema.py", "afbf1a48493e88e086294aa5df03b556", schema_digest)
    change("pyproject.toml", '[tool.ruff]\n', '''[tool.ruff]
# CLAW checks these exact bytes. Local formatting would invalidate the pin.
extend-exclude = [
    "scripts/auto_merge_ready_prs.py",
    "scripts/check_vendored_sync.py",
    "scripts/chem_formula.py",
    "scripts/record_review.py",
    "scripts/validate_id_label_correspondence.py",
    "scripts/verify_merge_integrity.py",
]
''')
    change(".claude/skills/review-record/SKILL.md", "# Review a record", """# Review a record

Use [the native review profile](../../../docs/record-review-profile.md) and
[the common output contract](../../../docs/record-reviews.md) for structured
findings. A read-only review returns the report without saving a bundle.""")
    claude = (WORK / "CLAUDE.md").read_text()
    start = claude.index("Until it is in claw's")
    end = claude.index("## Workflows", start)
    result["CLAUDE.md"] = claude[:start] + """The admission branch pins the governed files to the CLAW registration
commit in `scripts/.vendored_canon_ref`. Run `just vendored-sync` to verify
their content and modes. This check is separate from native scientific
review. See [the admission tracker](https://github.com/CultureBotAI/culturebotai-claw/issues/1507)
for the current status of the coordinated rollout.

""" + claude[end:]
    change("justfile", "# The authoritative offline gate.", """# Verify the published CLAW commit and every governed file over HTTPS.
vendored-sync:
    bash scripts/check_vendored_sync.sh --repository gapmech

# The authoritative offline gate.""")
    for path, contents in {
        "conf/record_review.yaml": """version: 1
repository: CultureBotAI/GapMech
skills:
  - .claude/skills/review-record/SKILL.md
rubrics:
  - docs/DOMAIN.md
  - docs/CURATION.md
""",
        "docs/record-review-profile.md": """# Reviewing a knowledge gap

Use the `review-record` skill to assess one
native question. Apply [the domain rules](DOMAIN.md) and [the curation
rubric](CURATION.md). Check the question, cited evidence, scope, proposed
answers and the resolution criteria independently. A question listed in the
cross-project browser is not by itself a native question record.

Run `just validate data/knowledge_gaps/<stem>.yaml` on each reviewed file.
Report the checks actually performed, including unavailable evidence. Follow
[the common output contract](record-reviews.md) for structured findings.
Keep reviews read-only. A separate authorized step can save a review.
Only a person can approve a record or advance it beyond proposed status.
""",
        ".github/workflows/vendored-sync.yaml": """name: CLAW governed files
on:
  pull_request:
  merge_group:
  push:
    branches: [main]
permissions:
  contents: read
jobs:
  vendored-sync:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          persist-credentials: false
      - run: bash scripts/check_vendored_sync.sh --repository gapmech
"""
    }.items():
        assert not (WORK / path).exists()
        result[path] = contents
    assert all(contents.strip() and not (WORK / path).is_symlink() for path, contents in result.items())
    for path, contents in result.items():
        print(path)
        if "--apply" in sys.argv:
            dest = WORK / path
            with tempfile.NamedTemporaryFile(dir=dest.parent, mode="w", delete=False) as f:
                f.write(contents)
            os.chmod(f.name, 0o644)
            os.replace(f.name, dest)
            assert dest.read_text() == contents
