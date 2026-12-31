# Record content on catalogue cards

A Mech chooses a few features that vary across its release and correspond to material a reader can open. The build assesses each record once. Use the resulting vector for the card or table row, full-index counts and filtering. A missing citation, figure or link describes the published record.

## Profile and vectors

Keep a versioned profile alongside the Mech's predicates. Give each feature a stable key, a distinct short label and a full label. Keep the same feature order across all rows, pages and sorts.

```json
{"version": 1, "features": [
  {"key": "sources", "short": "Ref", "label": "Linked sources"},
  {"key": "figure", "short": "Fig", "label": "Figure and caption"}
]}
```

| Index character | Display | Filter value | Evidence |
| --- | --- | --- | --- |
| `+` | + Recorded | `present` | The record contains the feature. |
| `-` | − Not recorded | `missing` | The applicable published content was assessed and no feature was found. |
| `?` | ? Not assessed | `unassessed` | The record has no completed assessment for this feature. |
| `/` | / Inapplicable | `inapplicable` | This record type cannot contain the feature. |

For example, `+?` matches **Linked sources recorded** and **Figure not assessed**. Only `+-` matches **Linked sources recorded** and **Figure not recorded**. Give every indexed record a vector, including those with all features unassessed. A missing shard or an invalid vector is a loading or validation error.

## Render and filter

The Python and browser implementations accept the same profile and return equivalent escaped HTML. On static pages, render the strip and legend with the initial record links so they also work without JavaScript. Include the component stylesheet. Insert the controls in the existing filter form and let its reset and search handle all constraints together.

```python
from kg_microbe_browser.facets import Facets

facets = Facets(profile)
totals = facets.counts(row["content"] for row in distinct_records)
controls_html = facets.controls(totals)
legend_html = facets.legend()
card_html = facets.strip(record["content"])
```

Pass an optional list of keys to `controls(totals, keys)` if the form displays a subset. An omitted or null list includes all features. An empty list includes none. Selections are native labelled selects with `data-content-filter="<key>"`. Both known values are available. Unknown and inapplicable options appear where their cohorts exist. Count the full release once, with one vector per distinct record ID. The option counts describe that complete index; show a separate live count after applying the current query.

Load `record-facets.js` before the browser script. Include the vector in each row of the native search index or in a compact index keyed by the same ID. The browser's `matching(selection)` accepts a plain object keyed by declared feature names, including an object with a null prototype. Convert URL or form entries into feature keys and state values before passing them to the matcher. Apply the compiled predicate together with the native search, type and taxon predicates **before sorting and slicing pages**. This also finds matches outside the first displayed shard.

```js
const facets = MechContentFacets.create(profile);
const selection = Object.fromEntries(Array.from(
  form.querySelectorAll("select[data-content-filter]"),
  select => [select.dataset.contentFilter, select.value],
));
const matches = facets.matching(selection);
const results = index.filter(row => matches(row.content) && nativeMatches(row));
```

The initial **Any** choice has an empty value. Retain the Mech's route, selection query parameters, reset behavior and loading/error states. A client-rendered native card can insert `facets.strip(row.content)` into its metadata. Each strip has a text equivalent and a fixed slot for each assessment. The legend decodes both abbreviations and marks without hover. Fixture records shared by the two renderers cover mixed constraints, a match in the second shard, unassessed and inapplicable rows. [Common fixture](../../tests/fixtures/content_facets.json)

## Pin a release

Consumers can vendor the stdlib Python helper, classic script and stylesheet from a reviewed full CLAW Git SHA. Run the refresh from the Mech checkout with a local CLAW clone containing that commit.

```sh
python "$CLAW/src/kg_microbe_browser/facets.py" refresh \
  --claw "$CLAW" --revision "$CLAW_COMMIT" --dest scripts/claw_facets
python scripts/claw_facets/facets.py verify --dest scripts/claw_facets
```

Commit the five installed files together: the three implementation files, `release.json` and `REVISION`. A packaged site generator can use a dedicated directory inside its Python package. Copy the CSS and JS to the built site's assets and check their bytes during the normal build or in CI. Refresh stages and verifies the new release from committed Git blobs. Verify checks the three installed hashes offline. CLAW maintainers regenerate the manifest after editing a component file:

```sh
python src/kg_microbe_browser/facets.py manifest > src/kg_microbe_browser/assets/record-facets-release.json
```

If a process or disk failure interrupts installation and then prevents rollback, check that the refresh process has stopped. The previous verified release is in a sibling staging directory ending in `-previous`. Verify its files, restore it if the destination is missing, then clear any stale `.<destination>.refresh-lock` before retrying.
