"""Select the two genuine signed primary proposals in a private Claw #1396 diagnostic, 2026-12-09."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path, PurePosixPath

from stage_historical_primary_comparison import CANONICAL, ORIGINAL, digest, git, persist

INDEX = "mappings/reviewed_primary_mapping_methods.json"
READER = "src/mediaingredientmech/primary_mapping_methods.py"
SCHEMA = "schema/record_review.yaml"
SCOPES = {
    "MIM:0002144": "mapping_method",
    "MIM:0002202": "chemical_scope_comment_without_confidence",
}


def relative(name):
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or path.as_posix() != name:
        raise ValueError("Invalid relative review path")
    return name


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for key in ("evidence", "stage", "stage-receipt", "receipt"):
        ap.add_argument("--" + key, type=Path, required=True)
    for key in ("revision", "mixed-index", "index-sha256"):
        ap.add_argument("--" + key, required=True)
    args = ap.parse_args()
    root, stage = args.evidence.resolve(strict=True), args.stage.resolve(strict=True)
    if (
        root == stage
        or root.is_relative_to(stage)
        or stage.is_relative_to(root)
        or git(stage, "rev-parse", "HEAD") != ORIGINAL
        or not (stage / ".git").is_dir()
        or Path(git(stage, "rev-parse", "--absolute-git-dir")) != stage / ".git"
    ):
        raise ValueError("A separate private historical source is required")
    staged = json.loads(args.stage_receipt.read_bytes())
    if (
        staged["owners"] != 3368
        or staged["original_canonical_rows"] != 3014
        or staged["diagnostic_canonical_rows"] != 3004
        or staged["diagnostic_canonical_sha256"] != digest((stage / CANONICAL).read_bytes())
        or staged["diagnostic_canonical_sha256"]
        != "e7600046572c0b8ed51c208419bf03c032087202d6371939b79f15cde1b9dd6e"
    ):
        raise ValueError("Not the previously staged full diagnostic source")
    if (
        not relative(args.mixed_index).startswith("reports/")
        or git(root, "rev-parse", args.revision + "^{commit}") != args.revision
    ):
        raise ValueError("Expected a commit-pinned, separately named rehearsal roster")

    def blob(name):
        return subprocess.check_output(
            [
                "git",
                "--no-replace-objects",
                "-C",
                str(root),
                "cat-file",
                "blob",
                args.revision + ":" + relative(name),
            ]
        )

    index = blob(args.mixed_index)
    original_index = blob(INDEX)
    if digest(index) != args.index_sha256 or json.loads(original_index)["schema_version"] != 1:
        raise ValueError("The rehearsal index or preserved ordinary historical enrollment differs")
    doc = json.loads(index)
    if (
        doc["schema_version"] != 3
        or len(doc["entries"]) != 2
        or {e["subject_id"]: e["correction_scope"] for e in doc["entries"]} != SCOPES
    ):
        raise ValueError("Expected exactly both reviewed primary subjects and scopes")
    files = {INDEX: index, READER: blob(READER), SCHEMA: blob(SCHEMA)}
    for item in doc["entries"]:
        owner = item["owner"]
        if (
            hashlib.sha256((stage / relative(owner["path"])).read_bytes()).hexdigest()
            != owner["sha256"]
        ):
            raise ValueError("Reviewed owner differs from the private historical original")
        for role in ("proposal", "primary", "skeptic"):
            name, pin = item[role]["path"], item[role]["sha256"]
            names = {name: pin}
            if role != "proposal":
                names[str(PurePosixPath(name).with_name("review.md"))] = item[role][
                    "markdown_sha256"
                ]
            for name, pin in names.items():
                raw = blob(name)
                if name in files or digest(raw) != pin:
                    raise ValueError("Repeated or changed review/proposal evidence")
                files[name] = raw
    pending = set(git(stage, "diff", "--cached", "--name-only").splitlines())
    if pending - files.keys():
        raise ValueError("Private stage has pending Git inputs outside the selected evidence")
    # The original historical source is a partial clone. Its read-only local
    # object store supplies older blobs during the private diagnostic commit.
    alternate = stage / ".git/objects/info/alternates"
    object_store = git(root, "rev-parse", "--path-format=absolute", "--git-path", "objects")
    expected = (object_store + "\n").encode()
    if not alternate.exists():
        persist(alternate, expected)
    elif alternate.is_symlink() or alternate.read_bytes() != expected:
        raise ValueError("Unexpected private Git object source")
    for name, raw in files.items():
        path = stage / relative(name)
        if not path.exists():
            persist(path, raw)
        elif path.resolve() != path or path.read_bytes() != raw:
            raise ValueError("Private selection path contains different bytes")
    git(stage, "add", "--sparse", "--force", "--", *sorted(files))
    changes = set(git(stage, "diff", "--cached", "--name-only").splitlines())
    if not {INDEX, READER} <= changes or changes - set(files):
        raise ValueError("Unexpected staged files in private rehearsal")
    # The frozen acquisition is a partial clone and preserves corrected owners
    # as working files. Their pre-correction Git blobs need not exist locally.
    # Carry those original tree entries through verbatim and physically reopen
    # every newly selected blob before making the private diagnostic child.
    tree = git(stage, "write-tree", "--missing-ok")
    inherited_changes = set(
        git(stage, "diff-tree", "-r", "--no-renames", "--name-only", ORIGINAL, tree).splitlines()
    )
    if changes != inherited_changes:
        raise ValueError("Private tree differs outside the selected overlay")
    for name, raw in files.items():
        if (
            subprocess.check_output(
                [
                    "git",
                    "--no-replace-objects",
                    "--no-lazy-fetch",
                    "-C",
                    str(stage),
                    "cat-file",
                    "blob",
                    tree + ":" + name,
                ]
            )
            != raw
        ):
            raise ValueError("Selected private tree did not retain the authenticated blob")
    child = git(
        stage,
        "-c",
        "user.name=Historical generation rehearsal",
        "-c",
        "user.email=local@invalid",
        "commit-tree",
        tree,
        "-p",
        ORIGINAL,
        "-m",
        "Select two signed proposals for a private diagnostic",
    )
    git(stage, "update-ref", "--no-deref", "HEAD", child, ORIGINAL)
    receipt = {
        "scope": "Private historical generator selection",
        "upstream_mim_revision": args.revision,
        "historical_mim_revision": ORIGINAL,
        "private_mim_revision": git(stage, "rev-parse", "HEAD"),
        "upstream_v1_index_sha256": digest(original_index),
        "rehearsal_v3_index_sha256": digest(index),
        "native_consumer_sha256": digest(files[READER]),
        "selected_subjects": SCOPES,
        "selected_evidence_files": {name: digest(raw) for name, raw in files.items()},
        "source_owners_modified": 0,
        "original_cas_votes_applied": 0,
        "release_decisions_added": 0,
    }
    persist(
        args.receipt.absolute(), (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode()
    )


if __name__ == "__main__":
    main()
