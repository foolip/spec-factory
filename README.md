This repository enables repositories of WHATWG standards to be organized centrally to a certain extent. This is useful for the support files (the files with the `.template` and `.template-part` extensions), which are often nearly identical and prone to errors.

`factory.py` takes care of updating existing WHATWG standard repositories. It assumes they are in parallel directories using their "shortname" as directory name. `factory.json` supplies data for a exceptional cases.

`factory.py --check-settings --all` checks the GitHub settings of the standard repositories, and `--update-settings` fixes them. This needs `gh`, with admin access to update. The settings are: write access for whatbot, no admins besides organization owners (only reported), and two rulesets protecting the default branch, allowing editors to bypass the review requirement. Anything else a standard needs goes in a separate ruleset, set up by hand.
