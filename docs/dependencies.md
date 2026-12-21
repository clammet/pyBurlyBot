# Dependency pinning and automation

Application dependencies and build tools are pinned; a self-hosted Renovate run
turns upstream releases into PRs, CI proves them, and green non-major PRs
merge themselves.

## What is pinned where

| What | Pinned by | File |
|---|---|---|
| Python packages (direct) | `==` version | `requirements.in`, `requirements-dev.in` |
| Python packages (all, incl. transitive) | version + sha256 hashes | `requirements.txt`, `requirements-dev.txt` (compiled lockfiles) |
| Docker base image | tag + digest | `Dockerfile` |
| GitHub Actions | commit SHA (+ version comment) | `.github/workflows/*.yml` |
| Renovate itself | version + digest, tested centrally | shared repo-automation runner |
| Trivy engine | exact version + checksum | shared security-scan action |
| Buildx / BuildKit | exact version / version + digest | `.github/workflows/*.yml` |

The yuzuyu deployment follows our own published application tag without a second
age delay. Third-party base images and build tools are pinned and aged before
publication. `docker-compose.yml` here is local/dev and builds from source.
OS packages installed from authenticated distribution repositories remain fresh
at rebuild time; the base digest does not freeze subsequent apt operations.

## Editing dependencies by hand

Edit the `.in` file (never the compiled `.txt`), then recompile:

```sh
.venv/bin/uv pip compile --universal --generate-hashes --python-version=3.15 --output-file=requirements.txt requirements.in
.venv/bin/uv pip compile --universal --generate-hashes --python-version=3.15 --constraint=requirements.txt --output-file=requirements-dev.txt requirements-dev.in
```

`uv` is a hashed development dependency. `uv.toml` excludes releases younger
than three days during resolution, including transitives. Keep the equals-form flags. Renovate's pip-compile manager re-runs the
command it finds in each lockfile's header and rejects space-separated
option arguments, so `--python-version 3.15` breaks Python updates entirely.

`--universal` makes one lockfile serve both the macOS dev venv and the Linux
container; `--generate-hashes` puts pip into hash-verifying mode everywhere the
file is installed (image build, container entrypoint, updaterelaunch's
in-process `pip install`, CI). Renovate re-runs the exact command recorded in
each lockfile's header.

Dev deps compile with `-c requirements.txt` so transitives shared with runtime
resolve to the same versions (both files install into one venv in CI).

## Renovate (self-hosted)

`.github/workflows/renovate.yml` runs Renovate hourly under a repo-owned
GitHub App; repo behavior lives in `.github/renovate.json5`.
The cron requests a run at 27 minutes past each hour UTC. GitHub can
delay or skip scheduled runs, so these are not delivery guarantees.

The Docker tag names the full Python patch and Debian variant; the digest pins
its actual bytes. Even a full version tag can be rebuilt. The shared runner
retains observed digests for three days, allowing an older mature candidate to
land even when the tag has moved again. Missing observation history starts a new
window. The new behavior begins after the shared runner release is adopted.

The shared Renovate runner caps Docker Hub lookups at ten pages. This avoids
anonymous pagination failures that discard release timestamps and leave image
updates pending indefinitely. The cap covers the 1,000 most recently updated tags
per image; revisit it if we start tracking older tags.

### Python runtime upgrades

The digest-pinned Python image in `Dockerfile` drives runtime upgrades. Renovate
does not update the CI Python version independently. When an image update is
eligible, its post-upgrade task runs `python_runtime.py --write` to synchronize
the Python pin in `.github/actions/ci-test/action.yml`, Ruff's target (one
Python minor behind), and the documented lockfile compilation commands. A Python
minor upgrade regenerates both hashed lockfiles for the new minor, then formats
Python files for the new Ruff target. Package pins in the `.in` files remain unchanged.

The runner permits only the three exact commands needed to create a project
venv, install hashed development dependencies, and run the synchronizer.
Docker digest observations still need three days of history. CI checks that
all Python settings and lockfile compilation targets agree with `Dockerfile`,
so a partial update cannot pass the required `test` check.

For a manual runtime change, edit `Dockerfile`, then run
`.venv/bin/python python_runtime.py --write`. To check without editing, run
`.venv/bin/python python_runtime.py --check`.

The `automation-updates` preset exempts shared repository automation releases
from the usual release-age delay. Required CI and action digest review still
apply; other dependencies retain their age requirements.

- App permissions: Contents RW, Pull requests RW, Workflows RW (action digest
  bumps edit workflow files), Checks R, Commit statuses R, Dependabot alerts R,
  Metadata R, Issues RW (dependency dashboard).
- Actions variable `RENOVATE_APP_CLIENT_ID` (the app's Client ID; public) and
  secret `RENOVATE_APP_PRIVATE_KEY`.
- The dependency dashboard issue lists everything pending, including majors
  waiting on a human.

## Merge policy

- PR CI runs `test` and `docker-build` on every pull request. `test` runs
  Ruff and mypy against the lockfiles. `docker-build` builds the runtime image
  and runs unit tests inside it. Main CI runs the same jobs after a push.
  Unit tests use the image's non-root user, Python venv,
  runtime dependencies and OS timezone data, with external networking disabled.
  Both jobs are required status checks in the `main` ruleset.
- Publication waits for CI, builds its final runtime image, runs the unit suite
  inside it, then pushes that same image without rebuilding. This also applies
  to manual rebuilds; a failed test prevents both publication tags from being
  pushed.
- Renovate sets GitHub auto-merge on minor/patch/pin/digest/lockfile PRs; they
  merge only after the required checks pass. A red check leaves the PR open
  for a human — that is the designed failure path, not a fault.
- Majors never automerge. Python minor and patch upgrades automerge after
  synchronization, release-age requirements, and required CI checks pass.
- Repo settings: auto-merge allowed, head branches deleted on merge.
- The ruleset requires PRs on `main` with 0 approvals (solo repo; an approval
  requirement would deadlock automerge), blocks force-pushes and deletion, and
  gives repository admins bypass so direct pushes to `main` (the bot
  self-updates from it) keep working.

## Dependabot's role

Alerts only (`.github/dependabot.yml`). Alerts and the dependency graph are
enabled; Dependabot version-update and security-update PRs are disabled.
Renovate reads the alerts through its app token and raises the fix PRs
(labeled `security`), so there is one PR pipeline, not two.

## CVE scanning

`.github/workflows/image-scan.yml` runs Trivy daily against the published
`ghcr.io/clammet/pyburlybot:latest` — OS packages and the baked venv — for
CVEs disclosed between merges. It also runs after image builds, scanning the
published `latest` tag configured in `.github/maintenance.json`. The scan is a
post-publication notification, not a deployment or PR merge gate.

HIGH/CRITICAL findings that outlast the remediation window appear in one
maintenance issue. An empty fixed-version field means the scanner has no fixed
version recorded for the scanned package/release, not that no upstream patch
exists. The issue includes the scanner's status, including deferred fixes.
When a previously unfixed, unsuppressed finding gains a fixed version, the next
scan requests one uncached image rebuild. The issue body updates as findings
change, without separate comments or fix-availability notifications. Subscribe
to the issue for GitHub closure notifications. It closes automatically when a
complete scan has no findings requiring attention; scanner failures cannot
close it.

### Ignoring a reviewed finding

Edit `.trivyignore.yaml` in the repository root. The scan workflow checks out
this file and applies it before generating the JSON report, SARIF upload, and
maintenance decisions. Ignored findings do not appear in the maintenance issue
or trigger rebuilds when a fix becomes available. Normal dependency updates
continue. Exceptions can resolve findings without installing a patch, so issue
closure does not imply that all underlying packages were patched.
GitHub's **Dismiss alert** button only changes the portal's alert state; it
does not tell Trivy to ignore a finding.

For a table row such as `setuptools | CVE-2025-47273`, also read the
**Installed Version** column. For version `70.3.0`, add an entry like this
under the existing `vulnerabilities:` list (this example is already present):

```yaml
  - id: CVE-2025-47273
    purls:
      - pkg:pypi/setuptools@70.3.0
    statement: >-
      pip vendors only pkg_resources from setuptools. The vulnerable
      setuptools.package_index.PackageIndex code is absent from the image.
```

- `id`: copy the exact CVE or GHSA identifier from the finding.
- `purls`: identify the package and installed version. For Python packages,
  use `pkg:pypi/NAME@VERSION`. Other ecosystems have different formats; copy
  `PkgIdentifier.PURL` from a Trivy JSON report rather than guessing.
- `statement`: record why this particular vulnerability does not apply, or
  why its risk is accepted. The statement is documentation, not a filter.
- Optional `expired_at: YYYY-MM-DD`: stop ignoring the finding on that date
  so it is assessed again. Without this field the entry does not expire.

Keep all entries under one `vulnerabilities:` key. An entry matches both the
advisory and the package/version; it does not ignore future advisories for
the whole package. Use the installed version, not the advisory's fixed
version. See [Trivy's ignore-file reference](https://trivy.dev/docs/v0.74/guide/configuration/filtering/#trivyignoreyaml)
for additional filters, including paths.

Commit and merge the file change into `main`. The post-publication scan or
the next daily scan will pick it up. To scan immediately after merging, use
**Actions → Maintenance security scan → Run workflow**, selecting `main`. Use a new run,
not a rerun of an old run, which uses its original commit. To undo an
exception, remove its list entry and merge that change.

The initial three exceptions cover pip's bundled setuptools 70.3.0 and
msgpack 1.1.2, investigated on September 4, 2026. The affected setuptools
code and msgpack C extension were absent. Trivy reports these through an
embedded inventory without package paths, so the rules also match a
standalone installation of the same package/version. Reassess these entries
if either package becomes an application dependency; they are not blanket
claims that those packages are safe.

Three additional exceptions reviewed on September 16, 2026 cover seven Debian
package findings in the image scanned by Actions run 34965972761. They cover
Perl's unused Archive::Tar parser (CVE-2026-9538), the absent systemd-homed
executable (CVE-2026-16742), and a curl command-line-only bug reported against
libcurl (CVE-2026-12064). The file records exact package PURLs and evidence.
These exceptions expire on December 15, 2026 for reassessment. Other advisories
and package versions remain visible. If an exception expires while its finding
is still present, normal maintenance tracking resumes with a new remediation
window. Unreviewed util-linux, ncurses, ACL, libcurl and Expat findings remain
active; these exceptions alone will not close issue #143.
