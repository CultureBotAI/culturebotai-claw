"""How much of a Mech's corpus carries a causal graph, and what those graphs are.

"Fraction of records with a causal graph" has one naive answer -- records whose
graph slot is non-empty, over every record -- and the fleet measured on
2026-09-25 shows why that answer misleads in both directions:

  - CellStructureMech reads 547/548 by that count, yet 450 of those records
    carry only NONMECHANISTIC topology graphs; 97 carry a mechanism.
  - TraitMech reads 523/767, and its denominator includes 50 deprecated records
    and 101 relation carriers its own playbook says never take a graph.
  - CommunityMech holds its graph in `ecological_interactions[].downstream`,
    not a `causal_graphs` slot, so a slot count reports nothing at all.

So this reports three things the naive count fuses, and declines to decide two
things it cannot decide from the data.

**Applicability is declared, never inferred.** A record leaves the denominator
only by matching an `exempt_when` rule the Mech's manifest declaration names.
The tempting structural rules are wrong somewhere in the fleet: 27 of
HabitatMech's 32 graphs sit on parent classes, and habitats are exactly the
records HabitatMech graphs; 65 of CellStructureMech's 66 is-a parents carry a
graph. An automatic "parents and habitats need no graph" rule would erase most
of the coverage those Mechs have. Every rule is reported with the number of
records credited to it, zero included. Credit goes to the first rule a record
matches, so a zero means the rule matched nothing *that an earlier rule had not
already claimed* -- either way, visible rather than silently harmless.

**A graph with no edge is not coverage.** CommunityMech has 52 records whose
interaction nodes have no downstream edge. They are counted as `edgeless_only`
-- present, but asserting no causal link -- not as graphs.

**A graph's own disposition is a separate count.** Where a Mech records one
(`scope_status`), `with_mechanistic_graph` is the subset of `with_graph` whose
scope is one the Mech names as mechanistic. NONMECHANISTIC is neither coverage
nor exemption here because it means different things in different Mechs --
"a mechanism does not apply" for TraitMech's reviewed records, "deferred" for
its proposed ones, "a topology graph instead" in CellStructureMech -- and a
single rule would be right for one and wrong for the others. Both numbers are
reported; `strata` shows where they diverge.

**Several graphs per record are counted, not collapsed.** The graphs-per-record
histogram and, for each declared `graph_facets` field, the combination of
values each record carries (CellStructureMech ASSEMBLY+FUNCTION, one
NaturalProductMech record's nine BIOACTIVITY graphs) say whether records carry
the several graphs they need. A record whose identifier is grounded in *another*
record's graph is counted separately among the graphless: its mechanism may be
modelled elsewhere, which a per-record count cannot see.

Structure comes from `kg_microbe_graph.audit`, reported per finding code both as
findings and as graphs, because node-level codes (ORPHAN_NODE) and graph-level
codes (FRAGMENTED_GRAPH) otherwise read as comparable when they are not.
"""

from __future__ import annotations

import dataclasses
import json
import re
import statistics
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from kg_microbe_corpus import EMPTY_DOCUMENT, iter_records, list_records, resolve_value
from kg_microbe_corpus.loader import soundness
from kg_microbe_evidence import VERDICTS as EVIDENCE_VERDICTS
from kg_microbe_evidence import EvidenceConfig, EvidenceValidator
from kg_microbe_graph.structure import Edge, Graph, Node, audit

__all__ = [
    "CAPABILITY",
    "CoverageConfig",
    "CoverageConfigError",
    "CoverageError",
    "CoverageReport",
    "ExemptionRule",
    "GraphShape",
    "SHAPES",
    "collect",
]

CAPABILITY = "causal_graph_coverage"

GRAPH_LIST = "graph_list"
NODE_NESTED_EDGES = "node_nested_edges"
RECORD_GRAPH = "record_graph"
SHAPES = frozenset({GRAPH_LIST, NODE_NESTED_EDGES, RECORD_GRAPH})
# The node type given to the record itself under `record_is_node`.
RECORD_NODE_TYPE = "record"

UNSET = "<unset>"
DIRECTORY_STRATUM = "@directory"
MAX_TOP_PREDICATES = 10
EDGE_BUCKETS = ((0, 0, "0"), (1, 1, "1"), (2, 4, "2-4"), (5, 9, "5-9"), (10, 19, "10-19"))
# Below this many records a process pool costs more than it saves (#482).
PARALLEL_THRESHOLD = 5_000
CHUNKS_PER_JOB = 4
TRUE_SPELLINGS = frozenset({"true", "yes", "on"})
FALSE_SPELLINGS = frozenset({"false", "no", "off"})

_FIELD = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$")
_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class CoverageError(RuntimeError):
    """The corpus could not be read as declared."""


class CoverageConfigError(ValueError):
    """A `causal_graph_coverage` declaration cannot be applied as written."""


class CoverageDeclarationError(CoverageConfigError):
    """A declaration that only the corpus shows cannot mean anything, such as
    a path rule reaching directories and no file. Still the manifest's error,
    not the checkout's (#497)."""


class _Malformed(Exception):
    """A record whose graph slot does not have the declared shape."""


# The public name for callers outside this module, such as the KGX exporter.
MalformedGraph = _Malformed


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ExemptionRule:
    """One declared reason a record needs no causal graph.

    Three forms, and nothing else, so a typo is an error rather than a rule
    that quietly matches nothing:

        field.path=A|B   a value at the path equals one of the alternatives
        field.path~REGEX a value at the path matches the expression (re.search)
        path:GLOB        the record's path matches GLOB, with the same
                         semantics as the manifest's record_globs

    A dotted path reaches *every* value it can: through every element of a
    list on the way, and every element of a list at the end. That is
    deliberately wider than `kg_microbe_corpus.resolve_value`, which takes the
    first list element carrying the key (#483): whether a record is exempt is
    a question any lineage entry or any tag can answer, and a rule that looked
    only at the first would match or not depending on list order. Under `=`
    a boolean matches any usual spelling in any case (`true`/`yes`/`on`),
    since YAML itself reads them all as one value; a `~` pattern that meets a
    boolean is refused, because the record's spelling is no longer there to
    match (#499).
    """

    text: str
    kind: str
    field: str | None = None
    values: frozenset[str] = frozenset()
    pattern: re.Pattern[str] | None = None
    glob: str | None = None

    @classmethod
    def parse(cls, text: str) -> ExemptionRule:
        if text.startswith("path:"):
            glob = text[len("path:") :].strip()
            if not glob or glob.startswith("/") or ".." in Path(glob).parts:
                raise CoverageConfigError(
                    f"exempt_when {text!r}: a path rule needs a relative glob "
                    f"inside the repository"
                )
            return cls(text=text, kind="path", glob=glob)

        positions = [i for i in (text.find("="), text.find("~")) if i > 0]
        if not positions:
            raise CoverageConfigError(
                f"exempt_when {text!r}: expected field=VALUE[|VALUE...], "
                f"field~REGEX, or path:GLOB"
            )
        split = min(positions)
        name, operator, rest = text[:split].strip(), text[split], text[split + 1 :]
        if not _FIELD.match(name):
            raise CoverageConfigError(
                f"exempt_when {text!r}: {name!r} is not a dotted field path"
            )
        if operator == "~":
            if rest != rest.strip():
                raise CoverageConfigError(
                    f"exempt_when {text!r}: the pattern has surrounding whitespace, "
                    f"which would have to match literally; write \\s if it should"
                )
            try:
                pattern = re.compile(rest)
            except re.error as exc:
                raise CoverageConfigError(
                    f"exempt_when {text!r}: invalid regular expression: {exc}"
                ) from exc
            if not rest:
                raise CoverageConfigError(f"exempt_when {text!r}: empty pattern")
            return cls(text=text, kind="matches", field=name, pattern=pattern)

        values = [value.strip() for value in rest.split("|")]
        if not values or any(not value for value in values):
            raise CoverageConfigError(
                f"exempt_when {text!r}: every alternative must be non-empty"
            )
        return cls(text=text, kind="equals", field=name, values=frozenset(values))

    def matches(self, record: Mapping[str, Any], relative: str, globbed: set[str]) -> bool:
        if self.kind == "path":
            return relative in globbed
        assert self.field is not None
        for candidate in _values_at(record, self.field.split(".")):
            if candidate is None or isinstance(candidate, (dict, list)):
                continue
            if isinstance(candidate, bool):
                if self.kind == "matches":
                    # The record's spelling is gone by the time the value is
                    # read, so a pattern over it cannot mean what its author
                    # wrote: searched against one canonical spelling it misses
                    # `^yes$`; against every spelling it inverts `^(?!true$)`
                    # (#496, #499). Say so rather than count zero.
                    raise CoverageDeclarationError(
                        f"exempt_when {self.text!r}: {self.field} holds a boolean, "
                        f"which a pattern cannot match reliably; use "
                        f"{self.field}=true or {self.field}=false"
                    )
                # YAML reads true/yes/on (any case) as one value; a rule may
                # name any of them (#496).
                spellings = TRUE_SPELLINGS if candidate else FALSE_SPELLINGS
                if any(value.lower() in spellings for value in self.values):
                    return True
                continue
            text = _scalar(candidate)
            if self.kind == "equals" and text in self.values:
                return True
            if self.kind == "matches" and self.pattern is not None and self.pattern.search(text):
                return True
        return False


def _values_at(node: Any, parts: Sequence[str]) -> list[Any]:
    """Every value a dotted path reaches, through every list on the way."""
    if isinstance(node, list):
        return [value for element in node for value in _values_at(element, parts)]
    if not parts:
        return [node]
    if isinstance(node, dict) and parts[0] in node:
        return _values_at(node[parts[0]], parts[1:])
    return []


@dataclass(frozen=True)
class GraphShape:
    """Where a record keeps its causal graph, and what the parts are called.

    `graph_list`: the record holds a list of graphs, each with its own nodes
    and edges -- TraitMech's shape, which CellStructureMech, HabitatMech and the
    others copied "so tooling can be shared", hence the defaults.

    `node_nested_edges`: the record *is* one graph. Its nodes are a list, and
    each node lists its own outgoing edges -- CommunityMech's
    `ecological_interactions[].downstream[].target`. The subject of such an
    edge is the node it sits under, so there is no subject field, and nothing
    is defaulted: a field that is not declared is reported as not measured,
    never as zero.

    `record_graph`: the record is one graph whose nodes sit in several
    record-level lists and whose edges are one record-level list, each edge
    naming its own subject -- PathwayMech's `taxa`/`participants`/`reactions`
    and `mechanistic_edges` (#509). A node's type is the list it came from, and
    `record_is_node` adds the record itself, which edges may name.
    """

    kind: str
    graphs_field: str | None
    graph_id_field: str | None
    nodes_field: str
    edges_field: str
    node_id_field: str
    node_type_field: str | None
    node_grounding_field: str | None
    edge_subject_field: str | None
    edge_object_field: str
    edge_predicate_field: str | None
    edge_evidence_field: str | None
    node_list_fields: tuple[str, ...] = ()
    record_is_node: bool = False

    @property
    def has_node_types(self) -> bool:
        """A `record_graph` node's type is the list it came from."""
        return bool(self.node_type_field) or self.kind == RECORD_GRAPH


_GRAPH_LIST_DEFAULTS = {
    "graphs_field": "causal_graphs",
    "graph_id_field": "graph_id",
    "nodes_field": "nodes",
    "edges_field": "edges",
    "node_id_field": "node_id",
    "node_type_field": "node_type",
    "node_grounding_field": "grounding",
    "edge_subject_field": "subject",
    "edge_object_field": "object",
    "edge_predicate_field": "predicate",
    "edge_evidence_field": "evidence",
}
_NESTED_REQUIRED = ("nodes_field", "edges_field", "node_id_field", "edge_object_field")
_NESTED_FORBIDDEN = ("graphs_field", "graph_id_field", "edge_subject_field")
_RECORD_REQUIRED = ("edges_field", "node_id_field", "edge_subject_field", "edge_object_field")
# The graph object, the single node list, and a type read from a node: each
# is what the other shapes have instead of what this one reads.
_RECORD_FORBIDDEN = ("graphs_field", "graph_id_field", "nodes_field", "node_type_field")
_SHAPE_FIELDS = tuple(_GRAPH_LIST_DEFAULTS)


@dataclass(frozen=True)
class CoverageConfig:
    shape: GraphShape
    record_id_field: str | None = None
    scope_field: str | None = None
    mechanistic_scopes: frozenset[str] | None = None
    graph_facets: tuple[str, ...] = ()
    anchor_node_types: tuple[str, ...] = ()
    duplicate_grounding_check: bool = False
    exempt_when: tuple[ExemptionRule, ...] = ()
    strata: tuple[str, ...] = ()
    evidence_config: EvidenceConfig | None = None
    evidence_status: str = "not_configured"
    evidence_reason: str | None = None

    def __post_init__(self) -> None:
        if self.evidence_status not in {
            "enabled", "disabled", "not_applicable", "not_configured", "undeclared"
        }:
            raise CoverageConfigError("Unknown evidence-reference-validation status")
        if self.evidence_status == "enabled" and self.evidence_config is None:
            raise CoverageConfigError("Enabled quote validation requires an EvidenceConfig")

    @property
    def edge_evidence_selector(self) -> str | None:
        shape = self.shape
        if shape.edge_evidence_field is None:
            return None
        if shape.kind == RECORD_GRAPH:
            return f"{shape.edges_field}[].{shape.edge_evidence_field}"
        container = shape.nodes_field if shape.kind == NODE_NESTED_EDGES else shape.graphs_field
        return f"{container}[].{shape.edges_field}[].{shape.edge_evidence_field}"

    @property
    def measures_quotes(self) -> bool:
        return (
            self.shape.edge_evidence_field is not None
            and self.evidence_status == "enabled"
            and self.evidence_config is not None
            and self.shape.edge_evidence_field in self.evidence_config.evidence_fields
            and (
                not self.evidence_config.evidence_paths
                or self.edge_evidence_selector in self.evidence_config.evidence_paths
            )
        )

    def _quote_validation_reason(self) -> str | None:
        if self.shape.edge_evidence_field is None:
            return "No edge-evidence field is declared; node evidence is not edge evidence."
        if (self.evidence_status == "enabled" and self.evidence_config is not None
                and self.shape.edge_evidence_field not in self.evidence_config.evidence_fields):
            return (
                f"Edge evidence field {self.shape.edge_evidence_field} is outside "
                "the declared quote-validation evidence fields."
            )
        if (self.evidence_status == "enabled" and self.evidence_config is not None
                and self.evidence_config.evidence_paths
                and self.edge_evidence_selector not in self.evidence_config.evidence_paths):
            return (
                f"Edge evidence selector {self.edge_evidence_selector} is outside "
                "the declared quote-validation selectors."
            )
        return self.evidence_reason or (
            None if self.measures_quotes else "Quote validation is not configured for this report."
        )

    @classmethod
    def from_settings(cls, settings: Mapping[str, Any]) -> CoverageConfig:
        """Build a configuration from a manifest declaration, or say why not.

        The manifest loader checks each setting's type. What it cannot check is
        whether the settings make sense together -- a scope list with no scope
        field, a subject field on a shape whose edges have none -- so that is
        checked here, and a test applies it to every enabled declaration.
        """
        kind = settings.get("graph_shape")
        if kind not in SHAPES:
            raise CoverageConfigError(
                f"graph_shape must be one of {', '.join(sorted(SHAPES))} (got {kind!r})"
            )

        declared = {name: settings.get(name) for name in _SHAPE_FIELDS}
        for name, value in declared.items():
            if value is not None and not _KEY.match(str(value)):
                raise CoverageConfigError(
                    f"{name} {value!r} must be a single key, not a path"
                )
        node_lists = tuple(settings.get("node_list_fields", ()))
        record_is_node = bool(settings.get("record_is_node", False))
        if kind != RECORD_GRAPH and (
            settings.get("node_list_fields") is not None
            or settings.get("record_is_node") is not None
        ):
            raise CoverageConfigError(
                f"node_list_fields and record_is_node belong to {RECORD_GRAPH}"
            )
        if kind == GRAPH_LIST:
            resolved = {
                name: declared[name] or default
                for name, default in _GRAPH_LIST_DEFAULTS.items()
            }
        elif kind == RECORD_GRAPH:
            missing = [name for name in _RECORD_REQUIRED if not declared[name]]
            if not node_lists:
                missing.append("node_list_fields")
            if missing:
                raise CoverageConfigError(
                    f"{RECORD_GRAPH} needs {', '.join(missing)}: nothing is "
                    f"defaulted for this shape"
                )
            forbidden = [name for name in _RECORD_FORBIDDEN if declared[name]]
            if forbidden:
                raise CoverageConfigError(
                    f"{RECORD_GRAPH} has no {', '.join(forbidden)}: the record is "
                    f"the graph, its nodes sit in node_list_fields, and a node's "
                    f"type is the list it came from"
                )
            for name in node_lists:
                if not _KEY.match(name):
                    raise CoverageConfigError(f"node list {name!r} must be a single key")
            resolved = {**declared, "nodes_field": "+".join(node_lists)}
        else:
            missing = [name for name in _NESTED_REQUIRED if not declared[name]]
            if missing:
                raise CoverageConfigError(
                    f"{NODE_NESTED_EDGES} needs {', '.join(missing)}: nothing is "
                    f"defaulted for this shape"
                )
            forbidden = [name for name in _NESTED_FORBIDDEN if declared[name]]
            if forbidden:
                raise CoverageConfigError(
                    f"{NODE_NESTED_EDGES} has no {', '.join(forbidden)}: the record "
                    f"is the graph and an edge's subject is the node it sits under"
                )
            resolved = dict(declared)
        shape = GraphShape(
            kind=kind, node_list_fields=node_lists, record_is_node=record_is_node, **resolved
        )

        scope_field = settings.get("scope_field")
        mechanistic = settings.get("mechanistic_scopes")
        facets = tuple(settings.get("graph_facets", ()))
        if kind in (NODE_NESTED_EDGES, RECORD_GRAPH) and (scope_field or facets):
            raise CoverageConfigError(
                f"{kind} graphs are the record itself; scope_field and "
                f"graph_facets describe a graph object this shape does not have"
            )
        if mechanistic is not None and not scope_field:
            raise CoverageConfigError(
                "mechanistic_scopes names values of a scope_field, and none is declared"
            )
        for name in (scope_field, *facets):
            if name is not None and not _KEY.match(name):
                raise CoverageConfigError(f"{name!r} must be a single graph key")

        anchors = tuple(settings.get("anchor_node_types", ()))
        if anchors and not shape.has_node_types:
            raise CoverageConfigError(
                "anchor_node_types needs node_type_field: without node types no "
                "node can be an anchor, and every graph would read NO_ANCHOR_NODE"
            )

        check = bool(settings.get("duplicate_grounding_check", False))
        if check and not shape.node_grounding_field:
            raise CoverageConfigError(
                "duplicate_grounding_check needs node_grounding_field"
            )

        record_id_field = settings.get("record_id_field")
        if record_id_field is not None and not _FIELD.match(record_id_field):
            raise CoverageConfigError(f"record_id_field {record_id_field!r} is not a path")

        strata = tuple(settings.get("strata", ()))
        for stratum in strata:
            if stratum != DIRECTORY_STRATUM and not _FIELD.match(stratum):
                raise CoverageConfigError(
                    f"stratum {stratum!r} must be a dotted field path or "
                    f"{DIRECTORY_STRATUM}"
                )

        rules = tuple(ExemptionRule.parse(text) for text in settings.get("exempt_when", ()))
        return cls(
            shape=shape,
            record_id_field=record_id_field,
            scope_field=scope_field,
            mechanistic_scopes=frozenset(mechanistic) if mechanistic is not None else None,
            graph_facets=facets,
            anchor_node_types=anchors,
            duplicate_grounding_check=check,
            exempt_when=rules,
            strata=strata,
        )

    def definition(self) -> dict[str, Any]:
        """What was measured, echoed into the report so it reads on its own."""
        shape = self.shape
        return {
            "graph_shape": shape.kind,
            "graph_slot": (
                shape.edges_field if shape.kind == RECORD_GRAPH
                else shape.graphs_field or shape.nodes_field
            ),
            "edges": (
                f"{shape.nodes_field}[].{shape.edges_field}[].{shape.edge_object_field}"
                if shape.kind == NODE_NESTED_EDGES
                else f"{shape.edges_field}[]" if shape.kind == RECORD_GRAPH
                else f"{shape.graphs_field}[].{shape.edges_field}"
            ),
            **(
                {"node_lists": list(shape.node_list_fields), "record_is_node": shape.record_is_node}
                if shape.kind == RECORD_GRAPH else {}
            ),
            "scope_field": self.scope_field,
            "mechanistic_scopes": (
                sorted(self.mechanistic_scopes) if self.mechanistic_scopes is not None else None
            ),
            "exempt_when": [rule.text for rule in self.exempt_when],
            "anchor_node_types": list(self.anchor_node_types),
            "duplicate_grounding_check": self.duplicate_grounding_check,
            "edge_evidence": {
                "field": shape.edge_evidence_field,
                "selector": self.edge_evidence_selector,
                "presence_is_quote_validation": False,
                "quote_validation": {
                    "status": self.evidence_status,
                    "measured": self.measures_quotes,
                    "reason": self._quote_validation_reason(),
                    "evidence_paths": (
                        list(self.evidence_config.evidence_paths)
                        if self.evidence_config is not None else []
                    ),
                    "cache_dir": (
                        self.evidence_config.cache_dir
                        if self.measures_quotes and self.evidence_config is not None else None
                    ),
                    "meaning": (
                        "Quote-validated edges have at least one item with a matching cached "
                        "source quote. A text match does not establish that the source "
                        "supports the edge's scientific claim."
                    ),
                },
            },
        }


# --------------------------------------------------------------------------
# Reading one record's graphs
# --------------------------------------------------------------------------


@dataclass
class _Parsed:
    graph_id: str
    graph: Graph
    groundings: dict[str, str]
    scope: str | None
    facets: dict[str, str]
    node_types: Counter[str]
    predicates: Counter[str]
    edges_with_evidence: int
    edges_with_quote_validated_evidence: int
    evidence_verdicts: Counter[str]
    nodes_grounded: int


def _scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _plain(value: Any) -> Any:
    """`value` with every key a string and every leaf JSON-serialisable.

    YAML hands back dates, and YAML 1.1 reads `on`/`yes` keys as booleans;
    `json.dumps(sort_keys=True)` raises on the first and cannot order the
    second against strings (#476).
    """
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _key(value: Any) -> str:
    if value is None or value == "" or value == [] or value == {}:
        return UNSET
    if isinstance(value, list):
        return "+".join(sorted(_key(item) for item in value))
    if isinstance(value, dict):
        return json.dumps(_plain(value), sort_keys=True)
    return _scalar(value)


def _populated(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, (str, list, dict)):
        return len(value) > 0
    return True


def _identifier(value: Any, what: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)) or value == "":
        raise _Malformed(f"{what} has no usable identifier")
    return str(value)


def _list(value: Any, what: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise _Malformed(f"{what} is a {type(value).__name__}, not a list")
    return value


def _node(raw: Any, shape: GraphShape, what: str) -> tuple[Node, str | None]:
    if not isinstance(raw, dict):
        raise _Malformed(f"{what} is not a mapping")
    node_id = _identifier(raw.get(shape.node_id_field), what)
    node_type = raw.get(shape.node_type_field) if shape.node_type_field else None
    grounding = raw.get(shape.node_grounding_field) if shape.node_grounding_field else None
    return (
        Node(node_id, str(node_type) if node_type is not None else None),
        str(grounding) if _populated(grounding) else None,
    )


def _edge_verdicts(
    raw: Mapping[str, Any],
    shape: GraphShape,
    evidenced: bool,
    validator: EvidenceValidator | None,
) -> Counter[str]:
    verdicts: Counter[str] = Counter()
    if validator is not None and evidenced and shape.edge_evidence_field is not None:
        value = raw[shape.edge_evidence_field]
        # A malformed scalar is still an evidence item to classify, not a
        # reason to discard the graph or call the field quote-validated.
        items = value if isinstance(value, list) else [value]
        verdicts.update(validator.check_item(item).verdict for item in items)
    return verdicts


def _edge(
    raw: Any,
    subject: Any,
    shape: GraphShape,
    what: str,
    validator: EvidenceValidator | None = None,
) -> tuple[Edge, bool, Counter[str]]:
    if not isinstance(raw, dict):
        raise _Malformed(f"{what} is not a mapping")
    if shape.edge_subject_field is not None:
        subject = raw.get(shape.edge_subject_field)
    predicate = raw.get(shape.edge_predicate_field) if shape.edge_predicate_field else None
    edge = Edge(
        _identifier(subject, f"{what} subject"),
        _identifier(raw.get(shape.edge_object_field), f"{what} object"),
        str(predicate) if _populated(predicate) else None,
    )
    evidenced = bool(shape.edge_evidence_field) and _populated(
        raw.get(shape.edge_evidence_field)
    )
    return edge, evidenced, _edge_verdicts(raw, shape, evidenced, validator)


def _assemble(
    graph_id: str,
    nodes: list[tuple[Node, str | None]],
    edges: list[tuple[Edge, bool, Counter[str]]],
    scope: str | None,
    facets: dict[str, str],
) -> _Parsed:
    return _Parsed(
        graph_id=graph_id,
        graph=Graph(graph_id, tuple(n for n, _ in nodes), tuple(e for e, _, _ in edges)),
        groundings={n.id: g for n, g in nodes if g},
        scope=scope,
        facets=facets,
        node_types=Counter(n.type or UNSET for n, _ in nodes),
        predicates=Counter(e.predicate or UNSET for e, _, _ in edges),
        edges_with_evidence=sum(1 for _, evidenced, _ in edges if evidenced),
        edges_with_quote_validated_evidence=sum(1 for _, _, verdicts in edges if verdicts["OK"]),
        evidence_verdicts=sum((verdicts for _, _, verdicts in edges), Counter()),
        nodes_grounded=sum(1 for _, g in nodes if g),
    )


@dataclass(frozen=True)
class GraphParts:
    """One graph as the shape reads it, before anything is counted.

    Each node is ``(Node, grounding, raw)`` and each edge ``(Edge, evidenced,
    raw)``, where ``raw`` is the mapping it was read from (``None`` for the
    record node under ``record_is_node``). The coverage report and the KGX
    exporter both start here, so the graph that is measured is the graph that
    is exported.
    """

    graph_id: str
    nodes: tuple[tuple[Node, str | None, Mapping[str, Any] | None], ...]
    edges: tuple[tuple[Edge, bool, Mapping[str, Any]], ...]
    scope: str | None
    facets: dict[str, str]


def _node_part(
    raw: Any, shape: GraphShape, what: str, node_type: str | None = None
) -> tuple[Node, str | None, Mapping[str, Any]]:
    node, grounding = _node(raw, shape, what)
    if node_type is not None:
        node = Node(node.id, node_type)
    assert isinstance(raw, Mapping)
    return node, grounding, raw


def _edge_part(
    raw: Any, subject: Any, shape: GraphShape, what: str
) -> tuple[Edge, bool, Mapping[str, Any]]:
    edge, evidenced, _ = _edge(raw, subject, shape, what)
    assert isinstance(raw, Mapping)
    return edge, evidenced, raw


def graph_parts(record: Mapping[str, Any], config: CoverageConfig) -> list[GraphParts]:
    """Every graph in ``record`` under ``config``'s shape; raises ``_Malformed``."""
    shape = config.shape
    if shape.kind == NODE_NESTED_EDGES:
        raw_nodes = _list(record.get(shape.nodes_field), shape.nodes_field)
        if not raw_nodes:
            return []
        nodes, edges = [], []
        for i, raw in enumerate(raw_nodes):
            what = f"{shape.nodes_field}[{i}]"
            node = _node_part(raw, shape, what)
            nodes.append(node)
            for j, raw_edge in enumerate(_list(raw.get(shape.edges_field), f"{what}.{shape.edges_field}")):
                edges.append(_edge_part(raw_edge, node[0].id, shape, f"{what}.{shape.edges_field}[{j}]"))
        return [GraphParts(shape.nodes_field, tuple(nodes), tuple(edges), None, {})]

    if shape.kind == RECORD_GRAPH:
        record_nodes: list[tuple[Node, str | None, Mapping[str, Any] | None]] = []
        if shape.record_is_node:
            own = _identifier(record.get(shape.node_id_field), "the record")
            record_nodes.append((Node(own, RECORD_NODE_TYPE), None, None))
        for list_field in shape.node_list_fields:
            for j, raw in enumerate(_list(record.get(list_field), list_field)):
                record_nodes.append(_node_part(raw, shape, f"{list_field}[{j}]", node_type=list_field))
        record_edges = [
            _edge_part(e, None, shape, f"{shape.edges_field}[{j}]")
            for j, e in enumerate(_list(record.get(shape.edges_field), shape.edges_field))
        ]
        listed = len(record_nodes) - (1 if shape.record_is_node else 0)
        if not listed and not record_edges:
            return []
        return [GraphParts(shape.edges_field, tuple(record_nodes), tuple(record_edges), None, {})]

    assert shape.graphs_field is not None and shape.graph_id_field is not None
    parsed = []
    for i, raw in enumerate(_list(record.get(shape.graphs_field), shape.graphs_field)):
        what = f"{shape.graphs_field}[{i}]"
        if not isinstance(raw, dict):
            raise _Malformed(f"{what} is not a mapping")
        graph_id = raw.get(shape.graph_id_field)
        graph_id = str(graph_id) if _populated(graph_id) else f"#{i}"
        nodes = [
            _node_part(n, shape, f"{what}.{shape.nodes_field}[{j}]")
            for j, n in enumerate(_list(raw.get(shape.nodes_field), f"{what}.{shape.nodes_field}"))
        ]
        edges = [
            _edge_part(e, None, shape, f"{what}.{shape.edges_field}[{j}]")
            for j, e in enumerate(_list(raw.get(shape.edges_field), f"{what}.{shape.edges_field}"))
        ]
        scope = _key(raw.get(config.scope_field)) if config.scope_field else None
        facets = {facet: _key(raw.get(facet)) for facet in config.graph_facets}
        parsed.append(GraphParts(graph_id, tuple(nodes), tuple(edges), scope, facets))
    return parsed


def _graphs(
    record: Mapping[str, Any],
    config: CoverageConfig,
    validator: EvidenceValidator | None = None,
) -> list[_Parsed]:
    return [
        _assemble(
            part.graph_id,
            [(n, g) for n, g, _ in part.nodes],
            [
                (e, ev, _edge_verdicts(raw, config.shape, ev, validator))
                for e, ev, raw in part.edges
            ],
            part.scope,
            part.facets,
        )
        for part in graph_parts(record, config)
    ]


# --------------------------------------------------------------------------
# The report
# --------------------------------------------------------------------------

BUCKETS = ("with_graph", "edgeless_only", "no_graph")


def _counts(mechanistic: bool) -> dict[str, int]:
    base = {"records": 0, "exempt": 0, "eligible": 0, **{b: 0 for b in BUCKETS}}
    if mechanistic:
        base["with_mechanistic_graph"] = 0
    return base


def _spread(values: Sequence[int]) -> dict[str, float | int] | None:
    if not values:
        return None
    return {"min": min(values), "median": statistics.median(values), "max": max(values)}


def _edge_bucket(count: int) -> str:
    for low, high, label in EDGE_BUCKETS:
        if low <= count <= high:
            return label
    return "20+"


def _fraction(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


@dataclass
class CoverageReport:
    mech: str
    config: CoverageConfig
    sampled: bool = False
    records: int = 0
    unreadable: list[str] = field(default_factory=list)
    empty: list[str] = field(default_factory=list)
    malformed: list[str] = field(default_factory=list)
    exempt_by_rule: dict[str, int] = field(default_factory=dict)
    exempt_with_graph: int = 0
    buckets: Counter[str] = field(default_factory=Counter)
    with_mechanistic_graph: int = 0
    referenced_elsewhere: int = 0
    strata: dict[str, dict[str, dict[str, int]]] = field(default_factory=dict)
    graphs_per_record: Counter[int] = field(default_factory=Counter)
    nodes_per_graph: list[int] = field(default_factory=list)
    edges_per_graph: list[int] = field(default_factory=list)
    edges_with_evidence: int = 0
    edges_with_quote_validated_evidence: int = 0
    evidence_verdicts: Counter[str] = field(default_factory=Counter)
    nodes_grounded: int = 0
    node_types: Counter[str] = field(default_factory=Counter)
    predicates: Counter[str] = field(default_factory=Counter)
    scopes: Counter[str] = field(default_factory=Counter)
    facet_graphs: dict[str, Counter[str]] = field(default_factory=dict)
    facet_combinations: dict[str, Counter[str]] = field(default_factory=dict)
    findings: Counter[str] = field(default_factory=Counter)
    finding_graphs: Counter[str] = field(default_factory=Counter)
    finding_scopes: dict[str, Counter[str]] = field(default_factory=dict)
    graphs_with_findings: int = 0
    parser: tuple[str, str] | None = None

    @property
    def exempt(self) -> int:
        return sum(self.exempt_by_rule.values())

    @property
    def excluded(self) -> list[str]:
        """Every file left out of every count, and why (#481)."""
        return (
            [f"{path}: unreadable" for path in sorted(self.unreadable)]
            + [f"{path}: holds no document (empty, comments only, or null)"
               for path in sorted(self.empty)]
            + sorted(self.malformed)
        )

    def absorb(self, other: CoverageReport) -> None:
        """Add another part of the same walk into this one.

        Field by field and by type, so a counter added later cannot be left
        out of the merge: the parallel walk is only correct if every field
        is (#482).
        """
        for spec in dataclasses.fields(self):
            if spec.name in _NOT_MERGED:
                continue
            setattr(self, spec.name, _merge(getattr(self, spec.name), getattr(other, spec.name)))

    @property
    def eligible(self) -> int:
        return self.records - self.exempt

    def parser_note(self) -> str:
        if self.parser is None:
            return "parser not recorded: this report did not read a corpus"
        name, why = self.parser
        return f"parsed with {name}: {why}"

    def as_dict(self) -> dict[str, Any]:
        """Deterministic JSON: sorted keys, no timestamps, no absolute paths."""
        config = self.config
        shape = config.shape
        mechanistic = config.mechanistic_scopes is not None
        with_graph = self.buckets["with_graph"]
        return {
            "mech": self.mech,
            "sampled": self.sampled,
            "definition": config.definition(),
            "records": self.records,
            "unreadable": sorted(self.unreadable),
            "empty": sorted(self.empty),
            "malformed": sorted(self.malformed),
            "exempt": {
                "records": self.exempt,
                "with_graph": self.exempt_with_graph,
                "by_rule": {rule.text: self.exempt_by_rule.get(rule.text, 0)
                            for rule in config.exempt_when},
            },
            "coverage": {
                "eligible": self.eligible,
                **{bucket: self.buckets[bucket] for bucket in BUCKETS},
                "with_mechanistic_graph": self.with_mechanistic_graph if mechanistic else None,
                "fraction_with_graph": _fraction(with_graph, self.eligible),
                "fraction_mechanistic": (
                    _fraction(self.with_mechanistic_graph, self.eligible) if mechanistic else None
                ),
                "graphless_but_referenced_elsewhere": (
                    self.referenced_elsewhere
                    if config.record_id_field and shape.node_grounding_field
                    else None
                ),
            },
            "strata": {
                name: dict(sorted(values.items())) for name, values in sorted(self.strata.items())
            },
            "graphs": {
                "total": len(self.nodes_per_graph),
                "per_record": {
                    str(count): records
                    for count, records in sorted(self.graphs_per_record.items())
                },
                "nodes": sum(self.nodes_per_graph),
                "edges": sum(self.edges_per_graph),
                "nodes_per_graph": _spread(self.nodes_per_graph),
                "edges_per_graph": _spread(self.edges_per_graph),
                "edge_count_histogram": dict(
                    sorted(Counter(_edge_bucket(n) for n in self.edges_per_graph).items())
                ),
                "edges_with_evidence": (
                    self.edges_with_evidence if shape.edge_evidence_field else None
                ),
                "edges_with_quote_validated_evidence": (
                    self.edges_with_quote_validated_evidence if config.measures_quotes else None
                ),
                "edge_evidence_items": (
                    {
                        "total": sum(self.evidence_verdicts.values()),
                        "quote_validated": self.evidence_verdicts["OK"],
                        "by_verdict": {
                            verdict: self.evidence_verdicts[verdict]
                            for verdict in EVIDENCE_VERDICTS
                        },
                    }
                    if config.measures_quotes else None
                ),
                "nodes_grounded": (
                    self.nodes_grounded if shape.node_grounding_field else None
                ),
                # Undeclared means unmeasured, as for evidence and grounding:
                # a count of "<unset>" would read as data (#477).
                "node_types": (
                    dict(sorted(self.node_types.items())) if shape.has_node_types else None
                ),
                "predicates": (
                    {
                        "distinct": len(self.predicates),
                        "top": [
                            list(pair)
                            for pair in sorted(
                                self.predicates.items(), key=lambda item: (-item[1], item[0])
                            )[:MAX_TOP_PREDICATES]
                        ],
                    }
                    if shape.edge_predicate_field
                    else None
                ),
                "scopes": dict(sorted(self.scopes.items())) if config.scope_field else None,
                "facets": {
                    facet: {
                        "graphs": dict(sorted(self.facet_graphs.get(facet, Counter()).items())),
                        "record_combinations": dict(
                            sorted(self.facet_combinations.get(facet, Counter()).items())
                        ),
                    }
                    for facet in config.graph_facets
                },
            },
            "structure": {
                "graphs_with_findings": self.graphs_with_findings,
                "findings": {
                    code: {"findings": self.findings[code], "graphs": self.finding_graphs[code]}
                    for code in sorted(self.findings)
                },
                "graphs_by_scope": (
                    {
                        code: dict(sorted(scopes.items()))
                        for code, scopes in sorted(self.finding_scopes.items())
                    }
                    if config.scope_field
                    else None
                ),
            },
        }

    def to_json(self) -> str:
        return json.dumps(self.as_dict(), indent=2, sort_keys=True) + "\n"


def _stratum_value(record: Mapping[str, Any], stratum: str, relative: str) -> str:
    if stratum == DIRECTORY_STRATUM:
        return Path(relative).parent.as_posix()
    return _key(resolve_value(record, stratum))


_NOT_MERGED = frozenset({"mech", "config", "sampled", "parser", "referenced_elsewhere"})


def _merge(mine: Any, theirs: Any) -> Any:
    if isinstance(mine, Counter):
        mine.update(theirs)
        return mine
    if isinstance(mine, dict):
        for key, value in theirs.items():
            mine[key] = _merge(mine[key], value) if key in mine else value
        return mine
    if isinstance(mine, list):
        return mine + theirs
    if isinstance(mine, int) and not isinstance(mine, bool):
        return mine + theirs
    raise TypeError(f"no rule to merge {type(mine).__name__}")  # pragma: no cover


def collect(
    mech: str,
    root: Path,
    globs: Sequence[str],
    config: CoverageConfig,
    *,
    sample: int | None = None,
    jobs: int = 1,
) -> CoverageReport:
    """Walk one Mech's corpus and report its causal-graph coverage.

    With `jobs` > 1 and a corpus large enough to repay it, the records are
    parsed in that many processes, in contiguous chunks of the sorted
    listing. Every count is a sum, so the report is identical either way;
    TaxonMech's 626,000 records took nine and a half minutes in one (#482).
    """
    root = Path(root)
    if not root.is_dir():
        raise CoverageError(f"{mech}: {root} is not a directory")
    if not globs:
        raise CoverageError(
            f"{mech}: no record globs declared; the manifest says which files are the corpus"
        )

    sound, why = soundness()
    report = CoverageReport(
        mech=mech,
        config=config,
        sampled=sample is not None,
        parser=("CSafeLoader" if sound else "SafeLoader", why),
    )
    globbed = _path_rule_matches(mech, root, config)
    paths = list_records(root, globs)
    if sample is not None:
        paths = paths[:sample]

    if jobs > 1 and len(paths) >= PARALLEL_THRESHOLD:
        size = -(-len(paths) // (jobs * CHUNKS_PER_JOB))
        chunks = [paths[i : i + size] for i in range(0, len(paths), size)]
        with ProcessPoolExecutor(max_workers=jobs) as pool:
            parts = list(pool.map(
                _walk, *zip(*[(mech, root, chunk, config, globbed) for chunk in chunks])
            ))
    else:
        parts = [_walk(mech, root, paths, config, globbed)]

    # Groundings seen in edge-bearing graphs, to ask afterwards whether a
    # graphless record is modelled inside someone else's -- across the whole
    # corpus, so only after every part is in.
    referenced: set[str] = set()
    graphless_ids: list[str] = []
    for part, part_referenced, part_graphless in parts:
        report.absorb(part)
        referenced |= part_referenced
        graphless_ids += part_graphless

    if not (report.records or report.excluded):
        # Nothing at the declared globs is not an empty corpus: it is the wrong
        # directory, or a Mech that moved its records. Reporting 0 of 0 as a
        # completed read would hide that (#473).
        raise CoverageError(
            f"{mech}: no records at {', '.join(globs)} under {root}; is this "
            f"the {mech} checkout?"
        )
    report.referenced_elsewhere = sum(1 for own in graphless_ids if own in referenced)
    return report


def _path_rule_matches(mech: str, root: Path, config: CoverageConfig) -> dict[str, set[str]]:
    """The files each path rule names, globbed once.

    A glob that reaches directories and no file can never match a record --
    `path:data/metpo` for `path:data/metpo/*.yaml` -- so it is refused rather
    than reported as a rule matching nothing (#483).
    """
    globbed: dict[str, set[str]] = {}
    for rule in config.exempt_when:
        if rule.kind != "path" or rule.glob is None:
            continue
        matches = list(root.glob(rule.glob))
        files = {path.relative_to(root).as_posix() for path in matches if path.is_file()}
        if not files and any(path.is_dir() for path in matches):
            raise CoverageDeclarationError(
                f"{mech}: exempt_when {rule.text!r} names directories, never a "
                f"record file; end the glob with the files, e.g. {rule.glob}/*.yaml"
            )
        globbed[rule.text] = files
    return globbed


def _natural_product_graphs(root: Path, record: dict[str, Any]) -> dict[str, Any]:
    """Append the owner's CausalGraphDocument graphs in causal_graph_refs order."""
    refs = _list(record.get("causal_graph_refs"), "causal_graph_refs")
    if not refs:
        return record
    owner = _identifier(record.get("identifier"), "graph owner")
    key = resolve_value(record, "chemical_structure.standard_inchi_key")
    if not isinstance(key, str) or not re.fullmatch(r"[A-Z]{14}-[A-Z]{10}-[A-Z]", key):
        raise _Malformed("invalid standard_inchi_key for causal_graph_refs")

    graphs = list(_list(record.get("causal_graphs"), "causal_graphs"))
    inline = {
        g["graph_id"] for g in graphs if isinstance(g, dict) and isinstance(g.get("graph_id"), str)
    }
    seen: set[str] = set()
    for ref in refs:
        if not isinstance(ref, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,199}", ref):
            raise _Malformed(f"invalid graph reference: {ref!r}")
        if ref in inline or ref.casefold() in seen:
            raise _Malformed(f"duplicate graph ID: {ref}")
        seen.add(ref.casefold())
        relative = Path("data", "causal_graphs", key, f"{ref}.yaml")
        path = root / relative
        if any((root / part).is_symlink() for part in (relative, *relative.parents)):
            raise _Malformed(f"symlink in graph path: {relative}")
        if not path.is_file():
            raise _Malformed(f"missing graph file: {relative}")
        _, doc = next(iter_records(root, (), paths_by_glob={"": [path]}))
        if not isinstance(doc, dict) or not isinstance(doc.get("graph"), dict):
            raise _Malformed(f"invalid graph document: {relative}")
        graph = doc["graph"]
        if (
            doc.get("record_id") != owner
            or doc.get("standard_inchi_key") != key
            or graph.get("graph_id") != ref
        ):
            raise _Malformed(f"graph owner or ID mismatch: {relative}")
        graphs.append(graph)
    return {**record, "causal_graphs": graphs}


def _walk(
    mech: str,
    root: Path,
    paths: Sequence[Path],
    config: CoverageConfig,
    globbed: Mapping[str, set[str]],
) -> tuple[CoverageReport, set[str], list[str]]:
    """One contiguous part of the walk: a partial report, the groundings its
    edge-bearing graphs carry, and the ids of its eligible graphless records."""
    report = CoverageReport(mech=mech, config=config)
    validator = (
        EvidenceValidator(root, config.evidence_config)
        if config.measures_quotes and config.evidence_config is not None else None
    )
    referenced: set[str] = set()
    graphless_ids: list[str] = []

    for path, record in iter_records(
        root, (), paths_by_glob={"": list(paths)}, distinguish_empty=True
    ):
        relative = path.relative_to(root).as_posix()
        if record is EMPTY_DOCUMENT:
            report.empty.append(relative)
            continue
        if record is None:
            report.unreadable.append(relative)
            continue
        if not isinstance(record, dict):
            report.malformed.append(f"{relative}: the record is not a mapping")
            continue
        try:
            if mech == "naturalproductmech" and "causal_graph_refs" in record:
                record = _natural_product_graphs(root, record)
            _account(report, record, relative, config, globbed, referenced, graphless_ids, validator)
        except _Malformed as exc:
            report.malformed.append(f"{relative}: {exc}")
        except RecursionError:
            # A self-referencing YAML alias parses, then never ends when a rule
            # or stratum walks it; name the file rather than end the run (#491).
            report.malformed.append(
                f"{relative}: a value is nested too deeply or refers to itself"
            )

    return report, referenced, graphless_ids


def _account(
    report: CoverageReport,
    record: Mapping[str, Any],
    relative: str,
    config: CoverageConfig,
    globbed: Mapping[str, set[str]],
    referenced: set[str],
    graphless_ids: list[str],
    validator: EvidenceValidator | None,
) -> None:
    """Add one record to a partial report.

    Everything that can fail on a strange record -- reading its graphs,
    matching rules, keying strata -- happens before anything is counted, so
    a record that raises is excluded whole rather than half-counted.
    """
    mechanistic_scopes = config.mechanistic_scopes
    graphs = _graphs(record, config, validator)
    rule = next(
        (r for r in config.exempt_when
         if r.matches(record, relative, globbed.get(r.text, set()))),
        None,
    )
    strata = [
        (stratum, _stratum_value(record, stratum, relative)) for stratum in config.strata
    ]
    own = resolve_value(record, config.record_id_field) if config.record_id_field else None

    report.records += 1
    report.graphs_per_record[len(graphs)] += 1
    edge_bearing = [g for g in graphs if g.graph.edges]
    mechanistic = [
        g for g in edge_bearing
        if mechanistic_scopes is None or g.scope in mechanistic_scopes
    ]
    bucket = "with_graph" if edge_bearing else ("edgeless_only" if graphs else "no_graph")

    if rule is not None:
        report.exempt_by_rule[rule.text] = report.exempt_by_rule.get(rule.text, 0) + 1
        if edge_bearing:
            report.exempt_with_graph += 1
    else:
        report.buckets[bucket] += 1
        if mechanistic_scopes is not None and mechanistic:
            report.with_mechanistic_graph += 1
        if not edge_bearing and _populated(own) and not isinstance(own, (dict, list)):
            graphless_ids.append(_scalar(own))

    for stratum, value in strata:
        counts = report.strata.setdefault(stratum, {}).setdefault(
            value, _counts(mechanistic_scopes is not None)
        )
        counts["records"] += 1
        if rule is not None:
            counts["exempt"] += 1
            continue
        counts["eligible"] += 1
        counts[bucket] += 1
        if mechanistic_scopes is not None and mechanistic:
            counts["with_mechanistic_graph"] += 1

    seen_ids: Counter[str] = Counter(g.graph_id for g in graphs)
    for facet in config.graph_facets:
        values = {g.facets[facet] for g in graphs}
        report.facet_graphs.setdefault(facet, Counter()).update(
            g.facets[facet] for g in graphs
        )
        if values:
            report.facet_combinations.setdefault(facet, Counter())[
                "+".join(sorted(values))
            ] += 1

    for parsed in graphs:
        _measure(report, parsed, config, relative, seen_ids[parsed.graph_id] > 1)
        if parsed.graph.edges:
            referenced.update(parsed.groundings.values())


def _measure(
    report: CoverageReport,
    parsed: _Parsed,
    config: CoverageConfig,
    relative: str,
    duplicate_id: bool,
) -> None:
    graph = parsed.graph
    report.nodes_per_graph.append(len(graph.nodes))
    report.edges_per_graph.append(len(graph.edges))
    report.edges_with_evidence += parsed.edges_with_evidence
    report.edges_with_quote_validated_evidence += parsed.edges_with_quote_validated_evidence
    report.evidence_verdicts.update(parsed.evidence_verdicts)
    report.nodes_grounded += parsed.nodes_grounded
    report.node_types.update(parsed.node_types)
    report.predicates.update(parsed.predicates)
    if config.scope_field:
        report.scopes[parsed.scope or UNSET] += 1

    # The graph id carries the record path, so a finding names where it is;
    # CellStructureMech reuses a graph_id across two records.
    findings = audit(
        Graph(f"{relative}#{parsed.graph_id}", graph.nodes, graph.edges),
        anchor_types=config.anchor_node_types,
        groundings=parsed.groundings if config.duplicate_grounding_check else None,
    )
    codes = Counter(finding.code for finding in findings)
    # A graph_id repeated within one record is a property of the record, not
    # of either graph, so audit() cannot see it. Counting it here, per graph,
    # keeps every code on the one path that feeds graphs_with_findings and
    # graphs_by_scope (#475).
    if duplicate_id:
        codes["DUPLICATE_GRAPH_ID"] += 1
    if not codes:
        return
    report.graphs_with_findings += 1
    for code, count in codes.items():
        report.findings[code] += count
        report.finding_graphs[code] += 1
        if config.scope_field:
            report.finding_scopes.setdefault(code, Counter())[parsed.scope or UNSET] += 1
