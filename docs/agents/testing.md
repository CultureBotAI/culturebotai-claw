# Regression tests and mutation checks

Moved verbatim from the change conventions in `AGENTS.md`, which keeps the rule
in short form and says when to read this page. Code-span paths are relative to
the repository root.

- **A test for a distinction must be driven by an input where the two sides
  differ, and mutation is how you find out.** Revert the fix and confirm the
  test goes red. Reading it tells you what it intends to assert, not what it
  does, and the gap between those is where this repository's defects have lived
  (#286): a fixture built from the situation that already holds makes the
  property invisible, so the test passes either way. Five instances in one
  session, in unrelated files -- substrings matched against a whole workflow
  file when the name also appears in a comment; every contrast fixture
  declaring a single `:root`, so first-match and merge-all behaved alike; a
  manifest whose real `package_path` made a derived path identical to the
  hardcoded one; `--page` and `--card` both white; a token that resolved to
  nothing. Each ran, went green, and was consulted. None was caught by reading.
  Run each mutation check in a fresh Python process running pytest. `tests/conftest.py` compiles
  imports from the repository's source directories directly, including normal
  imports, explicit script loaders, and their transitive imports. Existing
  timestamp-valid bytecode cannot hide a same-size edit. The hook is restored
  when pytest exits; a separate Python child interpreter does not inherit it.
  For a mutation exercised only in a child interpreter, use a fresh
  `PYTHONPYCACHEPREFIX` there; `-B` alone still reads existing caches.
