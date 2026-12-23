This repository enables repositories of WHATWG standards to be organized centrally to a certain extent. This is useful for the support files (the files with the `.template` and `.template-part` extensions), which are often nearly identical and prone to errors.

`factory.py` takes care of updating existing WHATWG standard repositories. It assumes they are in parallel directories using their "shortname" as directory name. `factory.json` supplies data for a exceptional cases.

## Repository settings

`factory.py --check-settings --all` checks the GitHub settings of the standards' repositories, and `factory.py --update-settings --all` fixes them (both also work with `--single <shortname> <h1>` instead of `--all`). They need `gh`, logged in as someone with admin access for `--update-settings`, and exit with status 1 if a problem remains. In each standard's repository:

- `whatbot` has write access, which it needs to report the Participation check.
- Nobody but the organization's owners has admin access, directly or through a team. A repository's admins can change its rulesets and its `production` environment, which amounts to being able to deploy anything to its site. This is only reported, as fixing it takes access away from people: give them maintain or write instead (`./access-report.py` shows who has what everywhere).
- The default branch is protected by these repository rulesets, as defined in `factory.py`, and no other rulesets whose names end in “(via spec-factory, do not edit)” exist (other rulesets are left alone):
  - `default (via spec-factory, do not edit)`: no deletion, no force pushes, linear history, a pull request, and the `Build` and `Participation` checks passing. Nobody can bypass it. It's only created once the latest merged pull request reports the required checks, as otherwise no pull request could be merged.
  - `approval (via spec-factory, do not edit)`: 1 approving review, which the standard's workstream editors (per whatwg/sg's `db.json`) can bypass on pull requests: they can merge their own pull requests, but not push directly or skip the checks. (A bypass applies to every rule in its ruleset, which is why this is separate.) Their GitHub accounts come from the `github` field in `db.json`; anyone without one is reported, and the repository is left unchanged.
- `"settings"` in `factory.json` adjusts these per standard:
  - `"extra_required_checks": ["Test"]`: checks required in addition to `Build` and `Participation`.
  - `"require_up_to_date": true`: branches must be up to date with the default branch before merging.
- The default branch has no classic branch protection left, which the rulesets replace. It's only deleted once all the rules above are in effect. Reading it needs admin access; otherwise it's skipped.
- Its `site` custom property is the standard's host from `db.json` (e.g. `fullscreen.spec.whatwg.org`), which [whatwg/deploy](https://github.com/whatwg/deploy) gives upload credentials for. Only organization owners can set it, so this is only checked; an owner sets it in the repository's or the organization's settings.
- A `production` environment exists, which the workflow's deploy job runs in and which [whatwg/deploy](https://github.com/whatwg/deploy) requires before it gives upload credentials. GitHub runs the deploy job only from the `main` branch (the environment's only deployment branch policy) and only once one of the standard's editors approves it (its required reviewers, at most 6), and administrators can't bypass that (GitHub's default lets them). It holds no secrets.

With `--all`, the organization is checked too: the `site` custom property must only be editable by organization actors (otherwise any repository admin could deploy to any site), every value must be the one its repository should have (a standard's host, or `whatwg.org` on whatwg/whatwg.org), and no value may be on two repositories.

A new standard is covered by running `--update-settings` for it, and an organization owner setting its `site` custom property.

To see how all the organization's repositories are protected today (organization rulesets, and per repository its classic branch protection, its own rulesets whether active or not, and the rules in effect), grouped by identical protection of the default branch, run `./branch-protection-report.py` (`--json` for the raw data, `--include-archived` to include archived repositories). Reading classic protection needs admin access.

To see who can write to each repository (directly, through teams, or as an organization owner), and which repositories fewer than two people can write to, run `./access-report.py` (`--min`, `--bots` and `--json` adjust it). It needs admin access to the repositories and `gh` with the `read:org` scope.
