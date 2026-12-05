# Fleet scope, repository roots and capabilities

Moved verbatim from `AGENTS.md`, which says when to read it. Code-span paths
are relative to the repository root.

## Purpose and boundaries

CultureBotAI CLAW coordinates work across the manifest-defined Mech repositories.
`src/kg_microbe_fleet/fleet.yaml` is the canonical list; do not re-declare it
in code. Read it through `kg_microbe_fleet.load_fleet_manifest()`. It lives
inside the package rather than in `conf/` so installed commands retain the
manifest when no source checkout is present:

- CultureMech (`CULTUREMECH_ROOT`)
- MediaIngredientMech, canonically abbreviated MIM
  (`MEDIAINGREDIENTMECH_ROOT`)
- CommunityMech (`COMMUNITYMECH_ROOT`)
- TraitMech (`TRAITMECH_ROOT`)
- ProteinTraitsMech (`PROTEINTRAITSMECH_ROOT`) — note the GitHub slug is
  lowercase `proteintraitsmech`
- AntibioticMech (`ANTIBIOTICMECH_ROOT`)
- CellStructureMech (`CELLSTRUCTUREMECH_ROOT`)
- HabitatMech (`HABITATMECH_ROOT`)
- NaturalProductMech (`NATURALPRODUCTMECH_ROOT`)
- TaxonMech (`TAXONMECH_ROOT`)
- PathwayMech (`PATHWAYMECH_ROOT`)
- DUFMech (`DUFMECH_ROOT`)
- CMMMech (`CMMMECH_ROOT`)
- AIMech (`AIMECH_ROOT`)
- EdgeMech (`EDGEMECH_ROOT`)
- CofactorMech (`COFACTORMECH_ROOT`) — admission pending; see the admission guide
- AssayMech (`ASSAYMECH_ROOT`) — admission pending; see the admission guide

You do not need every Mech cloned. `openclaw-cli config validate` reports an
unset root as "not configured locally" rather than a failure; pass
`--require-all-repositories` where the whole fleet is expected. An unconfigured
repository remains unusable — every access path still fails closed.

Each Mech declares its capabilities in the manifest as `enabled`, `disabled`,
or `not_applicable`; the latter two require a recorded reason. Consult the
declaration rather than assuming a capability applies fleet-wide.

The companion X-Mech Suite site repository (`CultureBotAI/CultureBotAI.github.io`,
published at `https://culturebotai.github.io/mechs/`, configured via
`CULTUREBOTAI_SITE_ROOT` or resolved through
`kg_microbe_fleet.roots.resolve_culturebotai_site_root()`) aggregates fleet
metadata, record counts, prefix/subset overlap, and Pages audit pins from
`src/kg_microbe_fleet/fleet.yaml` into `_fleet/data/manifest.json`,
`_fleet/data/site_audit.json`, and `mechs.md`.
Keep it synchronized when fleet membership, Mech schemas/corpora, or published
Mech Pages sites change.

This repository owns orchestration, cross-repository safety primitives, shared
Mech utilities, fleet checks, and curation support. Do not edit a downstream
repository directly from an ad hoc path. Resolve and verify it through the
orchestration layer.
