# Shared map viewer

### Viewport navigation

Add `data-map-viewport="pan-zoom"` to a saved-coordinate map host to enable
viewport controls. Readers can zoom from 50% to 800%, pan in four directions,
and return to the fitted frame with the keyboard-operable buttons. Dragging a
mouse pans the plot. An unmodified wheel movement zooms around the pointer.
The browser handles touch scrolling, pinch gestures, and control-wheel page zoom.
Viewport actions retain the current URL, filters, record order and colors.

Mouse hover displays the existing record label and ID. A click with one nearby
point and one destination opens that record. Crowded points and multiple
destinations show the available choices in source order below the plot. The
matching-record list provides the same destinations by keyboard. Returning from
a record restores its link and viewport. Other map hosts retain their existing
controls.

CLAW owns the viewer. Each Mech owns its points, labels, record routes and the meaning of distance. A viewer-only cutover keeps each source coordinate and its original entity ID. New embeddings or projections require a separate release. [Embedding-set contract](EMBEDDING_SETS.md) · [Fleet rollout](https://github.com/CultureBotAI/culturebotai-claw/issues/426)

## Release decisions

| Pilot | Decision and acceptance |
|---|---|
| HabitatMech | First deployment candidate. Use all 3,220 existing habitat text points and their saved BGE/PaCMAP projection. Compare every ID, coordinate, label and route against the published bundle; check search, prefix selection, keyboard navigation, desktop and mobile. The existing standalone viewer remains available for rollback. Record adoption after checking the deployed default route. |
| PathwayMech | Planned second pilot. Keep the 270 of 330 pathway texts separate from the protein map. Its 216 pathway centroids are means of the plotted positions of their member proteins and must share the 994 proteins’ frame. A derived-layer interface and parent-membership check are prerequisites. |
| NaturalProductMech | Planned chemical pilot. Retain the chiral Morgan/Tanimoto geometry, fixed UMAP projection and original-space neighbours. Check overlapping compounds individually and validate their record links. |
| TraitMech | Planned visible-edge pilot. Before cutover, compare all 988 reciprocal-neighbour endpoint pairs and confirm a known connection is drawn between the correct traits. It requires an edge-layer interface. |

| Mech without a populated map at the audit | Decision |
|---|---|
| AssayMech | Consider a text set if it answers a reader question and enough records qualify. The ten total records are already at the shared projector’s minimum. |
| CofactorMech | Evaluate text first. Consider a chemical set only for a useful cohort with grounded structures. |
| EdgeMech | Defer until there is a defined search task for a bounded public packet cohort. |
| ScaleupMech | Defer until curated records support a catalogue and a useful embedding. |
| GapMech | Defer until a public catalogue and Pages site exist. |

The first viewer release covers point sets. Keep native interfaces for applications with additional layers, neighbours or domain interactions until their corresponding acceptance tests pass. [Full rollout plan](https://github.com/CultureBotAI/CultureBotAI.github.io/pull/658)

## Host the reader

Pin the viewer to an immutable CLAW commit. Its [release manifest](../../src/kg_microbe_embeddings/viewer/release.json), JavaScript and stylesheet ship together under `kg_microbe_embeddings/viewer/` in the CLAW wheel. A site can also take those three files from `src/kg_microbe_embeddings/viewer/` at its pinned commit. Verify the SHA-256 of both assets against that revision’s manifest before staging them. When updating, review the new commit and refresh the pin, manifest and assets together.

HabitatMech records this version as a viewer-specific pin. The fleet governance pin continues to select its existing governed files, including the pipeline that validates and stages the original text map. This separation lets a site upgrade its viewer independently. The browser verifies the selected map data against the site’s map index at runtime.

Place `viewer.js` and `viewer.css` in the site's built assets. The ES module mounts the following host element. Include one map per document. Adjust paths to the actual directory structure.

```html
<link rel="stylesheet" href="../assets/map-viewer/viewer.css">
<section data-claw-map data-index="index.json" data-record-root="../"
         aria-label="Habitat map">
  <p>Loading the map… <a href="../browse.html">Browse the catalogue</a>.</p>
</section>
<script type="module" src="../assets/map-viewer/viewer.js"></script>
```

The index and record root resolve relative to the host document. Point assets, optional metadata and provenance documents resolve relative to the index. Record pages resolve relative to the record root. Use relative paths inside that root, including sibling directories such as `../text-map-source/`. The viewer requires HTTPS or localhost for checksum verification. Package these files at a pinned CLAW revision and retain the previous release.

### Existing named sets

Use the version 1 `index.json` generated by the [embedding-set projector](../../src/kg_microbe_embeddings/project.py). Its entries use `id`, `label`, `status`, `path` and `sha256`. The viewer loads the selected ready set, checks its bytes, then reads the named projection's `[entity_id, x, y]` rows, metadata and coverage. Planned or blocked sets show their declared status and reason. Coverage distinguishes shown, embedded, eligible and total entities. Projector output uses Cartesian Y for display.

A Mech can enrich a ready entry with `"records": {"path": "labels.json", "sha256": "<SHA-256 of the file bytes>"}`. The sidecar is an array of `{"id":"record:123","label":"Example","page":"records/123.html"}` rows. Join by unique ID. Each displayed point needs a matching label and page when a sidecar is supplied. Without a sidecar the reader displays the IDs. The optional `provenance` object accepts a local `path` and link `label`. The default provenance link opens the projected asset.

### Existing governed text bundles

Set `point_format` to `governed-text-v1` when the hashed asset contains the governed array of `{identifier, label, page, x, y, …}` rows. Preserve its display convention with positive Y downwards. Derive the catalogue entry from the validated manifest and point-file checksum. The host continues to run the governed pipeline's input and provenance checks.

```json
{
  "format_version": 1,
  "default_set": "habitat-text",
  "sets": [{
    "id": "habitat-text", "label": "Habitat text", "entity_type": "habitat", "modality": "text",
    "status": "ready", "point_format": "governed-text-v1",
    "path": "../text-map-source/points.json",
    "sha256": "ab204cabe7e97eaa92476499befad9711d5d6c8c72f6ffa6798c4b7762b0e5d0",
    "coverage": {"total": 3220, "eligible": 3220, "embedded": 3220, "shown": 3220},
    "encoder": {"model": "BAAI/bge-large-en-v1.5"},
    "projection": {"implementation": "pacmap.PaCMAP", "distance": "euclidean"},
    "provenance": {"path": "../text-map-source/manifest.json", "label": "Projection manifest"}
  }]
}
```

This example shows the subset used for display. Generate the production entry from the actual bundle, retaining its recorded metadata. Keep HabitatMech's immutable standalone `text-map-source/index.html` and its sibling files intact.

## Navigation and verification

### Importing saved coordinates and derived views

Use `point_format: saved-coordinates-v1` for a previously published projection.
The index hashes the complete asset in the same way as a named projection. The
asset carries the source release and SHA-256 of the original coordinate file,
the actual encoder and projection when recorded, and the display bounds and
Y orientation of the original frame. A viewer migration can verify IDs and
positions against the original files without loading vectors or refitting a model.

The asset declares `format_version: 1`, `set_id`, `modality`, `entity_type`
and any `representation` from the index. Supply a `view_id` and `view_label`
for the point population. Each point has `id`, `x`, `y`, `label` and the
primary relative record `page`. Optional `search_terms` extend the searchable
text. When a point leads to multiple records, `links` lists all destinations
in source order as `{label, page}` objects, including the primary one.

A view or layer ID starts with a lowercase ASCII letter and contains up to
80 lowercase letters, digits, underscores or hyphens. The saved format takes
labels and destinations directly from each point. Omit the separate index
`records` field. A supplied `links` list must contain at least one distinct,
labelled destination and identify the primary page among them. A single link
opens directly. Multiple links appear once each in source order under a
disclosure, with the primary destination marked. Back restores the activated
link when the browser rebuilds the map.

```json
{
  "source": {"revision": "2026-12", "sha256": "<SHA-256 of the original coordinate file>"},
  "frame": {"xmin": 0, "xmax": 1, "ymin": 0, "ymax": 1, "y_direction": "up"},
  "coverage": {
    "shown": 994, "embedded": null, "eligible": null, "total": null,
    "reasons": {
      "embedded": "The original vector inventory was not published",
      "eligible": "The source gives no eligibility inventory",
      "total": "The source enumerates the plotted proteins"
    }
  }
}
```

Use integer coverage counts when known. Each unknown count needs its own
reason. A known count must include every population below it. The reader
continues to require integer coverage on existing named and governed maps.
If the index entry includes `coverage`, its counts and reasons must agree
with the parent asset, including when a layer is the default view. A ready
view can report zero plotted points with explicit coverage. Use a blocked or
planned set, with its reason, for a population whose coordinates are unavailable.
Omit optional fields when the source has no value. For a saved encoder, use
a nonempty name or an object with a nonempty `model` or `name`. A supplied
projection object includes `implementation` or `method` and may include a
recorded `distance`.

An optional `layers` array in the same asset presents derived populations on
the original bounds and axes. Each layer declares its own `id`, `label`,
`entity_type`, `coverage` with `shown` and `total`, the original
`parent_sha256`, `aggregation: mean-projected-coordinates`, and
`coordinate_decimals`. A layer point has the same navigation fields as a
parent point and a nonempty `members` array of unique parent IDs. The reader
checks the saved position against its member mean within half a unit at the
given decimal precision (0 through 12). It compares the decimal values of
the serialized numbers exactly, including the half-unit boundary. The
index may set `default_view` to either the
parent or a derived layer. Switching views updates `?mode=` and reuses the
verified parent asset. The offline contract tests contain a complete two-view
fixture. [Reader tests](../../tests/map_viewer.test.mjs)

PathwayMech’s first multi-view pilot uses the text and sequence coordinates
independently. Test the native filter and colour bookmarks, zoom and drag, and
the old entry URLs before changing its default public viewer. [Migration baseline](https://github.com/CultureBotAI/PathwayMech/pull/906)

### Filtering a saved single-view projection

A host can declare ordered `filters` on a ready `saved-coordinates-v1` index
entry for a single view. Each filter names a top-level field of the point’s
`metadata` object. Its key is also the URL parameter. Use a distinct lowercase
key for each control and reserve `q`, `mode`, `set` and `color` for the viewer.

```json
{
  "filters": [
    {"key": "format", "field": "format", "label": "Format", "kind": "text"},
    {"key": "tag", "field": "tags", "label": "Tag", "kind": "terms"},
    {"key": "cited", "field": "has_citations", "label": "Has citations", "kind": "boolean"}
  ]
}
```

Use `text` for a nonempty string, `terms` for an array of strings, and
`boolean` for JSON true or false (URL values `yes` and `no`). A missing or
null value contributes to the whole projection and matches neither boolean
state. Repeated terms count once per record. Optional `values` limits a
control to those exact strings, in the declared order, including choices
with zero records. `all_label` names the unrestricted choice and
`value_labels` maps declared values to their original display labels.
An unrecognized bookmarked value remains
selected with a zero count. Each control shows counts over the complete
projection. The status and paginated links count the intersection of all
selected controls and the text query. The coverage line always reports the
whole projection and the catalogue total when known.

Free text normally searches ID, label, search terms and link labels in that
order. A filtered set can declare `"search_order": "label-id-terms"` to
preserve an existing host’s label-first phrase search. Controls support
cold bookmarks, Back, Forward and a keyboard reset. Unrelated query
parameters and URL fragments survive edits to the map controls.

The PathwayMech pilot compares staged controls with the native text map. Run
`scripts/adhoc/check_pathway_text_filters.py` with `--bundle` pointing to the
PathwayMech #914 saved coordinates, `--pages` to the corresponding release
pages, and `--output` to a new directory. First run with `--canary` for the
11-record yeast sample. The full run verifies matching IDs and links against
the native browser on the original 270 points across desktop and mobile.
The preview exposes selected catalogue terms and the recorded boolean flag.
It uses the existing project-relative record links, source coordinates,
projection, encoder and per-point metadata.

### Controls that differ by projection view

A saved set can declare `view_profiles` keyed by the exact parent and layer
IDs in its coordinate asset. Include one profile per view. Each profile owns
its ordered `filters` and optional `search_fields`. A single-view host can
use the same interface. Keep the older flat `filters` syntax on existing
single-view entries that already use it.

```json
{
  "view_profiles": {
    "items": {
      "filters": [{"key": "tag", "label": "Tag", "field": "tags", "kind": "terms"}],
      "search_fields": ["label", "id", "metadata.alternate_titles", "link_labels"]
    },
    "groups": {"filters": [], "search_fields": ["label", "id", "members"]}
  }
}
```

Each search field contributes one position in the search string. Allowed
sources are `label`, `id`, `members`, `link_labels`, `search_terms` or a
single `metadata.<field>`. Lists retain their order and join with spaces.
A missing field contributes an empty string, preserving phrase boundaries.
An omitted search profile uses the reader's usual identity and term search.
A profile with `search_fields: []` disables text search for that view.

A filter that belongs to another view in the same set is automatically
unavailable. To recognize an inapplicable key from a separate route, add
`{"key":"format","label":"Format","kind":"unavailable"}`. Opening a
bookmark with an unavailable filter or nonempty search displays its saved
constraint and reports zero matches. Choose Clear unavailable search or
the filter's clear option to remove just that constraint and keep the
current view. A whitespace-only search has the same effect as an empty one.

A native route can use `preserve_set_param: true` on a one-set index to
leave a host-owned `set` parameter intact. `history_mode: "replace"`
applies native-style history replacement to control edits. The normal
reader adds history for set, view and filter changes. For a route with
`reset_to_default_view: true`, Reset map clears the selection and query
and restores the set's default view in a single history edit.

On a single-view route, `preserve_mode_param: true` leaves `mode` under
host control throughout load, edits and reset. A native route may also
use `preserve_cold_url: true` to retain an explicitly written default
when loading a bookmark or restoring history. The next control edit
serializes map-owned state using the usual default omissions.

### Categorical colors and legends

A view profile can declare an ordered `colors` array. For example,
`{"key":"period","label":"Publication period","fields":["decade","era"],"missing":"Unspecified"}`
names a color choice and its fallback metadata fields. The reader uses the
first populated field for each plotted record. For boolean fields, supply
`boolean_labels` with distinct labels for `true` and `false`. The first
choice is the default. A different choice can be bookmarked with `color`.

The legend ranks categories across the entire active projection view. It
shows up to ten, using the original row order to break frequency ties.
Additional categories share a neutral marker color, with their combined
record count shown below the ranked list. Each result also names its
category in text. In forced-colors mode the matching markers share a color
and the legend explains how to read the text labels. Searching and
filtering leave the legend counts unchanged. If the set owns color and a
saved choice is unavailable in the current view, the legend explains it.

### Shared viewer controls

The viewer fits the complete coordinate extent to the available rectangle with equal pixels per coordinate unit on both axes. It centers the unused space and uses those same screen positions for pointer selection. Named projections retain their positive-Y-up display and the governed text format retains positive Y down. The provenance line identifies the projection input metric when the release supplies one. On-screen separation is a two-dimensional approximation of relationships in the original feature space.

Set IDs, modalities and optional representations follow the v1 registry’s lowercase identifier rules. The entry supplies its entity type, and a hashed named projection must agree with it on modality, entity type and representation. When ready sets exist, choose a ready default. A planned or blocked set needs a reason, including in an all-planned catalogue. A declared record sidecar must decode to an array with metadata for every plotted ID. Invalid metadata enters the load-error and Retry flow.

Queries use `?q=` and non-default sets use `?set=`. Choosing a different set adds a browser history entry. Back and Forward restore that set and its query. Same-document anchors preserve the loaded points, result page and selection. Reset search clears the query and returns focus. The canvas and keyboard-accessible list use the same matching points. The list pages in groups of 20 and keeps keyboard focus at page boundaries. Selecting a point shows the corresponding record link or ID. A checksum or metadata error clears the plot and offers Retry.

To connect local prefix controls, dispatch a `claw-map-query` event on the mount with `detail: {query}`. The reader emits a bubbling `claw-map-status` with `detail: {query, count, text}`. A numeric count represents a loaded result, including zero; loading and error messages carry `null`. Host code may use these events to reflect prefix selection without reading the reader’s internal DOM.

Before switching a public default, check the selected asset hashes, coordinates, record URLs and coverage in the candidate. Exercise the real default link, bookmarks and keyboard search after cutover. For rollback, restore the prior viewer and matching catalogue together, and retest the same routes.
