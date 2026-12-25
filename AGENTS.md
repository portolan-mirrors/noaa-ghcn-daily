<!-- ops-sync:begin — synced from portolan-sdi/portolan-ops. Edit there, not here. -->
# Portolan agent norms

All agents MUST read this document before starting work, with no exceptions, ever. (Claude Code does not read `AGENTS.md` but imports this file via a one-line `CLAUDE.md`.) Most of this content is synced downstream from `portolan-ops`. Put repo-specific instructions in `AGENTS.md`, never in `CLAUDE.md`, which the sync overwrites.

## Ground rules

Before you start work, read [norms/repos.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/repos.md). Also read each norm the task touches: [norms/ci.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/ci.md) for a workflow or CI change, [norms/prose.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/prose.md) for prose you publish, and [norms/docs.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/docs.md) for docs. The [policies](https://github.com/portolan-sdi/portolan-ops/blob/main/policies/) cover contribution, conduct, AI use, and security. Read the policy a task touches. Report a vulnerability as [SECURITY.md](https://github.com/portolan-sdi/portolan-ops/blob/main/policies/SECURITY.md) says.

The [portolan-spec](https://github.com/portolan-sdi/portolan-spec) repo is the absolute ground truth for the Portolan spec. All other tools are downstream of it.

Before documenting any command, flag, or API, verify that it exists.

Use conventional commits always.

All tickets and PRs MUST follow the [templates](https://github.com/portolan-sdi/portolan-ops/blob/main/templates/).

GitHub applies issue forms only in the web UI. With `gh issue create`, write each form field as a `### <field label>` heading, in the form's order. Include each field the selected form requires. When the form has a Priority field, give one of `P0` to `P3` from the [priority rubric](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/repos.md#priority). Pass the form's type label with `--label`, and pass the body with `--body-file`.

## Org-wide facts

The canonical homepage is <https://www.portolan-sdi.org/>.

Community discussion happens in the [Portolan Google Group](https://groups.google.com/g/portolan) and the [Portolan channel](https://cloudnativegeo.slack.com/archives/C0A1JBH9529) in Cloud-Native Geo Slack. Planning happens in [org-level GitHub projects](https://github.com/orgs/portolan-sdi/projects/1).

Files between `ops-sync` markers are synced from [portolan-ops](https://github.com/portolan-sdi/portolan-ops). They are overwritten on every sync run. To change one, edit it in portolan-ops.

One canonical home per fact. If a value like a color, URL, or policy line exists in portolan-ops, link to it rather than copying it.
<!-- ops-sync:end -->

# NOAA GHCN-Daily: git-backed Portolan mirror

The tools and the tracked metadata of a Portolan catalog of NOAA GHCN-Daily,
published to Source Cooperative at `s3://portolan-mirrors/noaa-ghcn-daily`
and served at <https://data.source.coop/portolan-mirrors/noaa-ghcn-daily/catalog.json>.
Tracking issue: portolan-sdi/portolan-data#122. Contact: nissim@radiant.earth.

The daily records (about 33 GB of Parquet in `s3://noaa-ghcn-pds`) are never
copied. Items and indexes link them in place.

### Edit the generator, not its output

`tools/build_catalog.py` writes every STAC JSON file under `catalog/`, the
decade subcatalogs' README.md and AGENTS.md, the year items, the network items
and the stac-geoparquet indexes. `tools/build_stations.py` writes the station
table and tiles. Hand-written inputs: the root and collection `README.md` and
`AGENTS.md`, the styles in `catalog/*/styles/`, and the code lists in
`tools/ghcn.py` (quoted from NOAA's readme.txt). The thumbnails come from
`tools/render_thumbnail.py`, the icon from `tools/icon.py`.

Item JSON and decade subcatalogs are git-ignored: they change with every
NOAA rewrite. `tools/upstream.json` is the sync state (fingerprints and the
`updated` time of each collection); only `tools/sync.py` writes it.

### Publishing

CI publishes with the org-wide OIDC role: `.github/workflows/sync.yml`
(daily, when the bucket listing changed) and `.github/workflows/publish.yml`
(on every push to main, uploading only changed files). To publish by hand from a
machine with the Source Cooperative CLI login, through the
`source-coop-proxy` profile that `catalog.publish.yaml` names (its
`credential_process` runs `source-coop creds`). Do not export the CLI's
credentials into the environment: `tools/publish.py` then drops the profile,
and with it the proxy endpoint, and the upload goes to AWS S3 and fails.

```bash
env -u AWS_PROFILE -u AWS_ACCESS_KEY_ID .venv/bin/python tools/upload_data.py --confirm
env -u AWS_PROFILE -u AWS_ACCESS_KEY_ID .venv/bin/python tools/publish.py --confirm
```

Upload data before metadata, then commit `tools/upstream.json`,
`catalog/catalog.json` and `catalog/*/collection.json`: CI rebuilds from the
published listing and fails on any difference from git. Neither script
deletes. This repository does not use `portolan push`.

### Gates

`PATH=$PWD/.venv/bin:$PATH GHCN_QUERY_LOCAL=1 python tests/run_all.py`
before a publish (rashid and stac-node-validator on PATH). Every claim in a `catalog/**/AGENTS.md` is quoted
from NOAA's documentation or measured, and every SQL fence and claim check is
run by `tests/test_queries.py` (locally with `GHCN_QUERY_LOCAL=1` against the
staging tree, in CI against the bucket). Do not write data-derived counts in
prose: point at `table:row_count` or give a query.

### Conformance allow-list

`ACCEPTED` in `tests/test_conformance.py` is empty. Never add an entry
without a row in `docs/conformance.md`.
