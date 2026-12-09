"""Run ordinary stable Claw main with archived provider labels, MIM #1856, 2026-12-09."""

import argparse
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

CLAW = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("mim", "kg", "label-generation", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--label-generation-sha256", required=True)
    args, native_flags = parser.parse_known_args()
    mim = args.mim.resolve()
    os.environ["MEDIAINGREDIENTMECH_ROOT"] = str(mim)
    os.environ["KGMICROBE_ROOT"] = str(args.kg.resolve())
    os.environ["OPENCLAW_WORKSPACE"] = str(args.output.resolve().parent / "workspace")
    spec = importlib.util.spec_from_file_location("reviewed_primary_builder", CLAW / "scripts/build_mim_ingredient_sssom.py")
    native = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native)
    raw = args.label_generation.read_bytes()
    if hashlib.sha256(raw).hexdigest() != args.label_generation_sha256:
        raise ValueError("Archived generation/label input differs")
    labels = json.loads(raw)["canonical_label_resolution"]

    def recorded(ids, **kwargs):
        return {key: labels[key] for key in ids if key in labels}

    native._load_chebi_labels = recorded
    native._load_ols_labels = recorded
    native.SSSOM_BIN = str(Path(sys.executable).with_name("sssom"))
    stable_contract = mim / "src/mediaingredientmech/stable_ids.py"
    sys.argv = ["build_mim_ingredient_sssom.py", "--identity-mode", "stable",
                "--mim-stable-id-contract-sha256", hashlib.sha256(stable_contract.read_bytes()).hexdigest(),
                "--no-preserve-validation", "--output", str(args.output.resolve()), *native_flags]
    native.main()


if __name__ == "__main__":
    main()

