# RNATraitsMech admission

[RNATraitsMech](https://github.com/CultureBotAI/RNATraitsMech) curates
evidence-backed classes of RNA sequence, structure and function traits. The
repository is public and its ID is `1511142660`.

## What admission covers

RNATraitsMech agrees to carry claw's 22 universal governed files at one fixed
claw commit. Three are tests that only members carry: skill front matter,
curation timestamps and record reviews. As a preparation candidate it carried
the other 19.

`vendored_sync` is the only enabled capability. The other 28 are disabled or
not applicable, each with a reason in `src/kg_microbe_fleet/fleet.yaml`.
Admission does not approve any trait record, publish a website or turn on a
merge queue.

## Order of steps

1. Publish the claw commit that registers RNATraitsMech. It is on the admission
   pull request, because claw's main cannot hold a member without its sealed
   declaration.
2. Install the 22 files in RNATraitsMech at that commit, and merge that pull
   request after its own checks and review.
3. Merge the claw pull request with the sealed declaration. Claw's fleet audit
   passes only when RNATraitsMech main carries all 22 files at the sealed commit.

The declaration is
`src/kg_microbe_governance/releases/rnatraitsmech-infrastructure-admission-v1.json`,
with the manifest of the source commit beside it. Neither file can change once
it reaches main. `scripts/adhoc/seal_rnatraitsmech_admission_20261227.py` wrote
both.

Two of its fields need an explanation:

- `bootstrap_main_ref` is `873e12a32849eeae15c01238328cab8fa481c2bb`, the
  RNATraitsMech main that claw first inspected. AssayMech and CofactorMech were
  empty at that point and could be admitted before installing anything.
  RNATraitsMech already had content, so that allowance does not apply to it.
- `fleet_entry_sha256` covers the 28 capabilities listed in
  `ADMITTED_CAPABILITIES`. `taxon_links` joined the catalogue later. The gate
  compares this shorter form when the catalogue grows, so sealing it keeps the
  declaration valid after a new capability is added. The gate still requires
  every capability except `vendored_sync` to stay off. It also fixes the wording
  of each reason, so the reasons name the check to do and no file paths.

## Records

The inventory reads `data/traits/**/*.yaml`, as the
[native validator](https://github.com/CultureBotAI/RNATraitsMech/blob/14279da9a79ffbd23a2b01e4bd1884836d7da724/src/rnatraitsmech/validate.py#L307)
does ([#1516](https://github.com/CultureBotAI/culturebotai-claw/issues/1516)).
Counting a proposed class does not mean anyone has accepted it.

An RNA fold describes a molecule. A METPO term for a microbial phenotype would
need evidence about an organism, so `metpo_proposal` is not applicable.

## Still separate decisions

- Turning on another capability. The admission gate refuses all of them except
  `vendored_sync`, so each one needs its native check verified and a reviewed
  change to that gate.
- A merge queue. The policy names the `qc` and `vendored-sync` jobs. Both
  workflows group pull request runs by number, a form that claw's queue
  readiness check does not accept yet.
- Public Pages, MechRegistry submission and source redistribution rights
  ([RNATraitsMech issue 4](https://github.com/CultureBotAI/RNATraitsMech/issues/4)).

[Admission tracker](https://github.com/CultureBotAI/culturebotai-claw/issues/1512) ·
[Preparation in RNATraitsMech](https://github.com/CultureBotAI/RNATraitsMech/blob/main/docs/XMECH.md)
