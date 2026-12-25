# Portolan Conformance

Conformance means passing [rashid](https://github.com/portolan-sdi/rashid),
not claiming to conform, so it runs in CI:

```bash
python3 tests/test_conformance.py
```

That gate fails on any error-severity finding whose rule is not listed below.
The list starts empty and it must never grow without a row here. A known
deviation with an issue number is a debt someone can pay off. A silently
widened allow-list is a false claim about what this catalog conforms to.

## The rashid version floor

The gate needs rashid `>=0.5.2,<0.6.0`. It reads `rashid --version` and fails
outside that range. It also fails when rashid is absent, and prints the install
command. A skip would report a green run for a catalog that no validator read.

The floor is 0.5.2, reviewed with its bundled Portolan v0.3.0 rules.
The CI install step uses the same range as the gate.

The upper bound stops an unreviewed 0.6 rule set from changing what this gate
means. Review the new rules before you raise the bounds.

`tests/test_stac_valid.py` checks STAC schemas and declared extensions with
`stac-node-validator`. Both validator gates fail when their tool is absent.

## Accepted deviations

None.

<!--
When you accept one, add a row and a section explaining it, like this:

| Rule | Where | Why accepted | Tracking |
|---|---|---|---|
| PTL-VIZ-001 | all thumbnails | WebP is not yet permitted; the size saving is 4x | portolan-spec#121 |

Then add the rule id to ACCEPTED in tests/test_conformance.py. Both, or
neither.
-->

## The data pass over NOAA's files

`tests/test_conformance.py` runs rashid without the data pass, and
`portolan check catalog --no-data` and `--data-scope local` both conform.
`portolan check catalog` with the default data scope reads NOAA's Parquet
over HTTPS and reports PTL-DAT-014 for partition files whose schemas differ.
They differ only in type:
where a flag column (`M_FLAG`, `Q_FLAG`, `S_FLAG`, `OBS_TIME`) has no values
in a file, NOAA's writer types it `null`, and elsewhere it is `string`. Every
documented DuckDB query reads across both: DuckDB unifies the types, with
`union_by_name = true` where a query reads several elements. A pyarrow
dataset takes its schema from the first file by default, so give it the
schema, for example from `pyarrow.unify_schemas`. This catalog does not
rewrite NOAA's files, so the finding stays until NOAA writes the flag columns
as strings everywhere, or the rule treats a null-typed column as compatible.
The data pass also reads every by_year file (`partition:file_count` in the
daily-by-year collection), so do not run it as a routine gate.
