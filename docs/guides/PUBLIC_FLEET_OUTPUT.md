# Public fleet membership

The canonical fleet remains the complete internal inventory. A Mech may declare
`tags` as a list of unique lowercase, hyphen-separated strings; omitted tags
mean an empty list. The reserved tag `exclude-from-public` removes a member from
public fleet outputs. It does not change repository visibility, governance
membership, root configuration, lock ownership, or internal operations.

This is a suite-representation policy, not a publication restriction on the
member itself. An excluded member may have a public GitHub repository and its
own GitHub Pages site. Its own website and native publishing workflows must not
be disabled solely because of this tag.

Use `load_fleet_manifest().public()` before reading member-specific inputs,
serializing identities, or computing public totals. The returned manifest has
the same capability catalogue and governance authority but only public members.
An empty projection remains empty. Do not maintain a separate list of excluded
repository names, and do not hide already-serialized members with CSS.

For shell consumers:

```bash
uv run python -m kg_microbe_fleet list --public --format json
```

Without `--public`, the CLI continues to report the full fleet. JSON identities
carry their validated tags. Public JSON contains no excluded-member identities,
paths, tags, counts, or audit rows.

The X-Mech site must use the public projection for manifest snapshots, audit
rows, infrastructure entries, navigation, cards, data downloads, census and
statistics. Existing saved source data must be checked against that membership
before aggregation: filtering only the final cards leaves contributions in
record, vocabulary, overlap, review and PR totals. Pin the site's snapshot to
the reviewed CLAW revision implementing this contract before deployment.

CLAW's progress publisher and Pages builder project their histories and
recompute snapshots using public membership. Local operational progress remains
complete. Public history reconciliation cannot replace or erase excluded local
progress. A public bundle with unapproved members must fail closed.
Policy-only changes also replace the current published documents: equality of
their filtered views cannot justify skipping the write while old documents
still contain an excluded member.

The projection API does not change any member's policy or register new members.
Tests tag existing members in isolated fixtures and supply distinct nonzero
contributions, so they exercise the policy independently of admission or corpus
state. The maintainer approved including ScaleupMech in this projection upon
admission. The [ScaleupMech admission guide](SCALEUPMECH_ADMISSION.md#public-membership-decision)
records how to apply that decision in the next registration proposal.

This contract preserves the public-output portion of retired PR #1146, source
head `f3667a24959ae27053b4948a417dbf74d4fbf55a`. It does not revive that combined
admission, rewrite newer CofactorMech or AssayMech governance, replay settings
helpers, or alter the public discussion export contract. The companion site's
[PR #551](https://github.com/CultureBotAI/CultureBotAI.github.io/pull/551)
documented the earlier exclusion proposal. The site now reads the public
projection. When ScaleupMech is admitted, open a hub PR against current main
that refreshes the manifest pin and moves the existing directory-only entry
into its public member group. Verify that ScaleupMech appears once, the public
member count increases by one, and the number of distinct projects stays the
same when the roster is otherwise unchanged.

This policy governs public fleet/site products. The canonical governance
manifest and admission evidence are operational source artifacts, not public
fleet statistics. It is not a mechanism for making a GitHub repository private
or erasing previously published Git history.
