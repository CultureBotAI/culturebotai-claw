// Exercise the sharded client against the same records as the static renderer.
const assert = require("node:assert/strict");
const fs = require("node:fs");
require("../src/kg_microbe_browser/assets/record-facets.js");
const fixture = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const facets = MechContentFacets.create(fixture.profile);
const rows = fixture.shards.flat();
const vectors = rows.map(row => row.vector);
const counts = facets.counts(vectors);
const matches = fixture.queries.map(query => {
  const matchesVector = facets.matching(query.selection);
  return rows.filter(row => matchesVector(row.vector)).map(row => row.id);
});
assert.throws(() => facets.matching({sources: "perhaps"}), /Unknown/);
assert.throws(() => facets.matching({typo: "present"}), /Unknown/);
assert.throws(() => facets.matching({})(null), /Invalid/);
assert.throws(() => facets.strip("+!+"), /Invalid/);
assert.throws(() => facets.controls(counts, ["missing-key"]), /Unknown/);
process.stdout.write(JSON.stringify({
  counts, matches, legend: facets.legend(), controls: facets.controls(counts, ["notes", "sources"]),
  strips: vectors.map(vector => facets.strip(vector)),
}));
