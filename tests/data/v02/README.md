# v0.2 synthetic regression fixtures

All names and identifiers are invented; no private invoices are included.

- valid.xml: leap day, leading zeros, structured item and exact totals.
- missing-fields.xml: a number without a date or total.
- malformed.xml: mismatched XML tags.
- empty.xml: zero bytes (intentionally tracked).
- invalid-values.xml: impossible date, malformed and nonfinite header/item amounts.
- boundary.xml: earliest accepted date, negative credit amount and zero tax.
- repeatable-output.json: expected demo results, including duplicate selection.

The demo scans this directory in filename order, then appends a copy of the valid
record. Fixture failures are expected and recorded, not swallowed.
