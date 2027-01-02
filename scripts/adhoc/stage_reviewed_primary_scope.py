"""Stage an owner-prefix diagnostic source without changing original bytes, MIM #1856, 2026-12-09."""

import argparse
import hashlib
import json
import re
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("mim", "stage", "historical"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--subject", required=True)
    parser.add_argument("--reviewed", action="store_true")
    args = parser.parse_args()
    root, stage = args.mim.resolve(), args.stage.resolve()

    def copy(rel):
        dest = stage / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as writer:
            writer.write((root / rel).read_bytes())

    index = "mappings/reviewed_primary_mapping_methods.json"
    doc = json.loads((root / index).read_bytes())
    entries = doc["entries"]
    if len(entries) != 1 or entries[0]["subject_id"] != args.subject:
        raise ValueError("Expected exactly the named subject in the candidate index")
    if args.reviewed:
        entry = entries[0]
        for role in ("primary", "skeptic"):
            path = Path(entry[role]["path"])
            copy(path)
            copy(path.with_suffix(".md"))
        copy(entry["proposal"]["path"])
        copy("schema/record_review.yaml")
        copy("src/mediaingredientmech/primary_mapping_methods.py")
        copy(index)
        return
    if not (stage / ".git").exists() or any(path.name != ".git" for path in stage.iterdir()):
        raise ValueError("Expected a fresh detached worktree with no checked-out files")
    copy("src/mediaingredientmech/stable_ids.py")
    copy("src/mediaingredientmech/additional_mappings.py")
    copy("data/ids/mim_id_lifecycle.tsv")
    mint = Path("data/ids/mim_id_registry.tsv")
    registry = (root / mint).read_bytes().splitlines(keepends=True)
    threshold = int(args.subject.split(":")[1])
    if registry[threshold].split(b"\t", 1)[0].decode() != args.subject:
        raise ValueError("Registry prefix endpoint differs")
    (stage / mint).write_bytes(b"".join(registry[:threshold + 1]))
    included = set()
    for folder in ("mapped", "unmapped"):
        parent = Path("data/ingredients") / folder
        (stage / parent).mkdir(parents=True)
        for path in (root / parent).glob("*.yaml"):
            raw = path.read_bytes()
            match = re.search(rb"^mim_id: (MIM:[0-9]{7})$", raw, re.MULTILINE)
            if not match:
                raise ValueError(f"Missing explicit permanent owner ID: {path}")
            identifier = match[1].decode()
            if identifier <= args.subject:
                (stage / parent / path.name).write_bytes(raw)
                included.add(identifier)
    if len(included) != threshold:
        raise ValueError("Native owner inventory prefix incomplete")
    raw = args.historical.read_bytes()
    lines = raw.splitlines(keepends=True)
    historical_rows = [line for line in lines if line.startswith((args.subject + "\t").encode())]
    if not historical_rows:
        raise ValueError("No authentic compatibility history for this owner")
    canonical = stage / "mappings/ingredient_mappings.sssom.tsv"
    canonical.parent.mkdir(parents=True)
    canonical.write_bytes(b"".join([line for line in lines if line.startswith((b"#", b"subject_id\t"))] + historical_rows))
    print(json.dumps({"scope": "diagnostic fixture, complete native mint prefix and only selected owner prior rows",
                      "owners": len(included), "prior_rows": len(historical_rows),
                      "historical_sha256": hashlib.sha256(raw).hexdigest(),
                      "prior_fixture_sha256": hashlib.sha256(canonical.read_bytes()).hexdigest()}, sort_keys=True))


if __name__ == "__main__":
    main()

