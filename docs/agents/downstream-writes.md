# Writing downstream records

Moved verbatim from the change conventions in `AGENTS.md`, which says when to
read it. It applies to every addition or change of a record in a Mech.

- Serialize a downstream record with `kg_microbe_write.dump_record(mech_key, …)`,
  never a local `yaml.safe_dump`. The emit options live in the manifest and are
  declared only where they were measured to round-trip that Mech's corpus
  byte-for-byte. Where a Mech's manifest `serialization` profile says
  `verified: false`, the call refuses rather than reformatting its records
  (#187); read that profile's `reason` instead of assuming how many Mechs it
  covers. For such a Mech, add or change records only through that Mech's own
  documented write path, with its own write semantics: for a generated corpus,
  the seeder or reproduction step it documents (never a direct edit of the
  generated files); otherwise its add-record skill for new records and its
  curation or review skill for edits. Then run that Mech's own validation
  gates, including its corpus-reproduction gate where it has one, before
  publishing. If the Mech documents no such path, do not write; file or route an
  issue instead. Never substitute a hand-written or generic YAML dump for any of
  these paths. A refusal for one Mech holds only that Mech; it is not a reason
  to stop work on Mechs whose profile is verified.
