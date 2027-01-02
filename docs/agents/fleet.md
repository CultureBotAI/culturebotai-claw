# Fleet manifest, repository roots and capabilities

Detail moved from `AGENTS.md`, which says when to read this page and keeps the
always-on fleet rules: the canonical manifest and how to read it, the current
members and their root variables, consulting capability declarations, and this
repository's boundaries. They are not repeated here. Code-span paths are
relative to the repository root.

## Manifest, roots, capabilities and the companion site

The manifest, `src/kg_microbe_fleet/fleet.yaml`, lives inside the package
rather than in `conf/` so installed commands retain the manifest when no source
checkout is present.

You do not need every Mech cloned. `openclaw-cli config validate` reports an
unset root as "not configured locally" rather than a failure; pass
`--require-all-repositories` where the whole fleet is expected. An unconfigured
repository remains unusable — every access path still fails closed.

Each Mech declares its capabilities in the manifest as `enabled`, `disabled`,
or `not_applicable`; the latter two require a recorded reason.

The companion X-Mech Suite site repository (`CultureBotAI/CultureBotAI.github.io`,
published at `https://culturebotai.github.io/mechs/`, configured via
`CULTUREBOTAI_SITE_ROOT` or resolved through
`kg_microbe_fleet.roots.resolve_culturebotai_site_root()`) aggregates fleet
metadata, record counts, prefix/subset overlap, and Pages audit pins from
`src/kg_microbe_fleet/fleet.yaml` into `_fleet/data/manifest.json`,
`_fleet/data/site_audit.json`, and `mechs.md`.
Keep it synchronized when fleet membership, Mech schemas/corpora, or published
Mech Pages sites change.
