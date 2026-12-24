# Test fixtures

Small, trimmed copies of real responses captured on 2026-10-12 (Lever:
2026-12-22), used by the offline tests.

- Structure (field names, nesting, value types) is kept exactly as the sources return it.
- Ad texts are replaced by short invented text, so no copyrighted ad text is stored here.
- Personal data is invented (`Jane Doe`, `jane.doe@example.com`, `+49 30 1234567`) and is
  there on purpose, to test that it is removed before storage.

When a source changes its format, capture a new sample the same way and update the tests.
