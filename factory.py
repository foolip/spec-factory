#!/usr/bin/env python

import argparse, os, subprocess, uuid, json, requests, urllib.parse

OBSOLETE_FILES = [".travis.yml", "deploy_key.enc", "CONTRIBUTING.md", "PULL_REQUEST_TEMPLATE.md"]
TEMPLATES = {}
TEMPLATE_PARTS = {}
DB = json.loads(requests.get("https://github.com/whatwg/sg/raw/main/db.json").text)
FACTORY_DB = {}

def read_file(file):
    return open(file, "r", encoding="utf-8", newline="\n").read()

def write_file(file, contents):
    dirs = os.path.dirname(file)
    if dirs:
        os.makedirs(dirs, exist_ok=True)
    open(file, "w", encoding="utf-8", newline="\n").write(contents)

def href_to_shortname(href):
    return href[len("https://"):href.index(".")]

def find_files_with_extension(extension, recurse=True):
    paths = []
    for root, dirs, files in os.walk("."):
        for file in files:
            if file.endswith(extension):
                path = os.path.relpath(os.path.join(root, file), start=".")
                paths.append(path)
        if not recurse:
            del dirs[:]
    return paths


def gather_files(extension):
    files = {}
    for path in find_files_with_extension(extension):
        files[path] = read_file(path)
    return files


def copy_and_fill_templates(variables):
    output = {}
    for template in TEMPLATES:
        output_name = template[:-len(".template")]
        output_contents = TEMPLATES[template]
        if output_name == "README.md":
            if variables["readme"]:
                output_contents += "\n" + TEMPLATE_PARTS[variables["readme"]]
            if os.path.isfile("READMEEND.md"):
                output_contents += "\n" + read_file("READMEEND.md")
        output[output_name] = fill_template(output_contents, variables)
    return output

def fill_template(contents, variables):
    for variable, data in variables.items():
        if variable in ("not_these_templates", "readme"):
            continue
        elif variable == "extra_files" and data != "":
            data = "\n\tEXTRA_FILES=\"{}\" \\".format(data)
        elif variable == "bikeshed_indent_size":
            data = str(data)
        elif variable == "bikeshed_max_line_length" and data != "":
            data = "\nmax_line_length = {}".format(data)
        elif variable == "build_with_node" and data != "":
            data = """
    - uses: actions/setup-node@v4
      with:
        node-version: 20
    - run: npm install"""
        elif variable == "post_build_step" and data != "":
            data = "\n\tPOST_BUILD_STEP='{}' \\".format(data)
        elif variable == ".gitignore":
            output = ""
            for entry in data:
                output += "\n{}".format(entry)
            data = output
        elif variable == "extra_implementers":
            output = ""
            for entry in data:
                output += "\n   * {}: …".format(entry)
            data = output
        elif variable == "a11y-check":
            output = ""
            if data:
                output = "\n- [ ] Corresponding [HTML AAM](https://w3c.github.io/html-aam/) & [ARIA in HTML](https://w3c.github.io/html-aria/) issues & PRs:"
            data = output
        contents = contents.replace("@@{}@@".format(variable), data)
    return contents


def update_files(shortname, name, in_main=False):
    os.chdir("../{}".format(shortname))

    variables = {
        "source": "source",
        "shortname": shortname,
        "h1": name,
        "extra_files": "",
        "bikeshed_indent_size": 1,
        "bikeshed_max_line_length": "",
        "build_with_node": "",
        "post_build_step": "",
        ".gitignore": [],
        "not_these_templates": None,
        "extra_implementers": [],
        "a11y-check": False,
        "readme": None
    }
    if shortname in FACTORY_DB:
        variables.update(FACTORY_DB[shortname])


    # HTML does not use Bikeshed (yet). We do want some output for comparison purposes
    if variables["shortname"] != "html":
        [bs_file] = find_files_with_extension(".bs", recurse=False)
        bs = bs_file[:-len(".bs")]
        variables["bs"] = bs
        variables["source"] = bs + ".bs"

    files = copy_and_fill_templates(variables)

    if in_main:
        subprocess.run(["git", "checkout", "main"], capture_output=True)
        subprocess.run(["git", "pull"], capture_output=True)

    for file in files:
        if variables["not_these_templates"] and file in variables["not_these_templates"]:
            continue
        write_file(file, files[file])
    for file in OBSOLETE_FILES:
        if os.path.isfile(file):
            os.remove(file)

    os.chdir(".")


def create_pr(shortname):
    os.chdir("../{}".format(shortname))

    subprocess.run(["git", "add", "-A"], capture_output=True)
    if b"Changes to be committed" in subprocess.run(["git", "status"], capture_output=True).stdout:
        branch = "meta-template/{}".format(uuid.uuid1())
        subprocess.run(["git", "checkout", "-b", branch], capture_output=True)
        subprocess.run(["git", "commit", "-m", "Meta: update repository files\n\nSee https://github.com/whatwg/spec-factory for details."], capture_output=True)
        subprocess.run(["git", "push", "-u", "origin", branch], capture_output=True)
        subprocess.run(["gh", "pr", "create", "-f"])

    os.chdir(".")


# Repository settings on GitHub, checked by --check-settings and fixed by
# --update-settings. Each check takes whether to fix it and the repository
# ("whatwg/<shortname>"), and returns a list of problems that remain.

ORG = "whatwg"
BOT = "whatbot"
REQUIRED_CHECKS = ["Build", "Participation"]

# The default branch of each standard is protected by repository rulesets
# whose names end in MANAGED (any others are left alone). A ruleset's bypass
# list applies to all its rules, so they're split up:
#
#   "default ..."           no deletion, no force pushes, linear history, pull
#                           requests, required checks; no bypass
#   "approval ..."          1 approving review, which the standard's editors
#                           (per whatwg/sg's db.json) can bypass on pull
#                           requests: they can merge their own pull requests,
#                           but still not push directly or skip the checks
#
# Anything a standard needs beyond these, like more required checks, goes in
# rulesets of its own, made by hand. Classic branch protection is left alone.
MANAGED = " (via spec-factory, do not edit)"
DEFAULT_RULESET = "default" + MANAGED
APPROVAL_RULESET = "approval" + MANAGED
BRANCH = {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}}


def gh_api(*args, input=None, allow_404=False):
    """Runs `gh api`; with allow_404, returns None for a 404."""
    command = ["gh", "api", *args]
    if input is not None:
        command += ["--input", "-"]
        input = json.dumps(input)
    result = subprocess.run(command, input=input, capture_output=True, text=True)
    if result.returncode != 0:
        if allow_404 and "HTTP 404" in result.stderr:
            return None
        raise RuntimeError("gh api {}: {}".format(" ".join(args), result.stderr.strip()))
    return result.stdout


def gh_json(*args, **kwargs):
    output = gh_api(*args, **kwargs)
    return None if output is None else json.loads(output)


def contains(expected, actual):
    """Whether everything in `expected` is also in `actual`. GitHub adds
    fields with default values, so an exact comparison would fail."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and contains(v, actual[k]) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(expected) == len(actual) and all(
            any(contains(e, a) for a in actual) for e in expected)
    return expected == actual


def pull_request_rule(approvals):
    return {"type": "pull_request", "parameters": {
        "required_approving_review_count": approvals,
        "dismiss_stale_reviews_on_push": False,
        "require_code_owner_review": False,
        "require_last_push_approval": False,
        "required_review_thread_resolution": False,
    }}


def standard(shortname):
    """A standard and its workstream, from db.json."""
    for workstream in DB["workstreams"]:
        for entry in workstream["standards"]:
            if href_to_shortname(entry["href"]) == shortname:
                return entry, workstream
    raise RuntimeError("{} isn't in db.json".format(shortname))


def editor_logins(shortname):
    """The GitHub logins of the editors of a standard's workstream, sorted.
    Raises if db.json lacks any."""
    editors = standard(shortname)[1]["editors"]
    unmapped = [e["name"] for e in editors if not e.get("github")]
    if unmapped:
        raise RuntimeError("no \"github\" in whatwg/sg's db.json for: {}".format(", ".join(unmapped)))
    return sorted({e["github"] for e in editors})


USER_IDS = {}


def user_id(login):
    if login not in USER_IDS:
        USER_IDS[login] = gh_json("users/{}".format(login))["id"]
    return USER_IDS[login]


def ruleset(name, rules, bypass_actors=()):
    return {"name": name, "target": "branch", "enforcement": "active",
            "bypass_actors": list(bypass_actors), "conditions": BRANCH, "rules": rules}


def desired_rulesets(repo):
    """The rulesets a standard's repository should have, by name. Raises if
    db.json is missing something."""
    logins = editor_logins(repo.split("/")[1])
    rulesets = {}
    rulesets[DEFAULT_RULESET] = ruleset(DEFAULT_RULESET, [
        {"type": "deletion"},
        {"type": "non_fast_forward"},
        {"type": "required_linear_history"},
        pull_request_rule(0),
        {"type": "required_status_checks", "parameters": {
            "strict_required_status_checks_policy": False,
            "required_status_checks": [{"context": c} for c in REQUIRED_CHECKS],
        }},
    ])
    rulesets[APPROVAL_RULESET] = ruleset(APPROVAL_RULESET, [pull_request_rule(1)], [
        {"actor_type": "User", "actor_id": user_id(login), "bypass_mode": "pull_request"}
        for login in logins])
    return rulesets


def check_bot_access(update, repo):
    """whatbot reports the Participation check (a commit status), which needs
    write access."""
    permission = gh_api("repos/{}/collaborators/{}/permission".format(repo, BOT), "--jq", ".permission").strip()
    if permission in ("admin", "write"):
        return []
    if update:
        gh_api("-X", "PUT", "repos/{}/collaborators/{}".format(repo, BOT), "-f", "permission=push")
        print("  fixed: gave {} write access (was {})".format(BOT, permission))
        return []
    return ["{} has {} access, needs write".format(BOT, permission)]


def check_branch_protection(update, repo):
    """The default branch is protected by the rulesets from desired_rulesets.
    Others whose names end in MANAGED are reported, to be deleted by hand.
    Requiring checks that pull requests don't report would block merging, so
    a new standard's pull requests need to report REQUIRED_CHECKS first."""
    desired = desired_rulesets(repo)
    existing = {r["name"]: r["id"] for r in gh_json("repos/{}/rulesets".format(repo))
                if r.get("source_type") == "Repository" and r["name"].endswith(MANAGED)}
    problems = []
    for name, wanted in desired.items():
        if name not in existing:
            if not update:
                problems.append("no ruleset {!r}".format(name))
                continue
            gh_api("-X", "POST", "repos/{}/rulesets".format(repo), input=wanted)
            print("  fixed: created the ruleset {!r}".format(name))
        elif not contains(wanted, gh_json("repos/{}/rulesets/{}".format(repo, existing[name]))):
            if not update:
                problems.append("ruleset {!r} differs from factory.py".format(name))
                continue
            gh_api("-X", "PUT", "repos/{}/rulesets/{}".format(repo, existing[name]), input=wanted)
            print("  fixed: updated the ruleset {!r}".format(name))
    for name in sorted(set(existing) - set(desired)):
        problems.append("ruleset {!r} isn't in factory.py; delete it by hand".format(name))
    return problems


# The deploy job (see .github/workflows/build.yml.template) runs in this
# environment, and whatwg/deploy only gives upload credentials to jobs in it.
# GitHub runs the job only from the main branch, and only once one of the
# standard's editors approves it; repository admins can't bypass that (GitHub
# lets them by default). There are no secrets in it.
ENVIRONMENT = "production"
MAX_REVIEWERS = 6  # GitHub's limit


def check_environment(update, repo):
    logins = editor_logins(repo.split("/")[1])
    if len(logins) > MAX_REVIEWERS:
        return ["{} editors, but an environment can only have {} reviewers".format(len(logins), MAX_REVIEWERS)]
    path = "repos/{}/environments/{}".format(repo, ENVIRONMENT)
    wanted = {
        "reviewers": [("User", login) for login in logins],
        "prevent_self_review": False,
        "wait_timer": 0,
        "can_admins_bypass": False,
        "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True},
    }
    current = gh_json(path, allow_404=True)
    if current is None and not update:
        return ["no {} environment".format(ENVIRONMENT)]
    rules = {r["type"]: r for r in (current or {}).get("protection_rules", [])}
    reviewers = rules.get("required_reviewers", {})
    actual = {
        "reviewers": sorted((r.get("type"), r["reviewer"].get("login")) for r in reviewers.get("reviewers", [])),
        "prevent_self_review": reviewers.get("prevent_self_review", False),
        "wait_timer": rules.get("wait_timer", {}).get("wait_timer", 0),
        "can_admins_bypass": (current or {}).get("can_admins_bypass", True),
        "deployment_branch_policy": (current or {}).get("deployment_branch_policy"),
    }
    different = [key for key in wanted if actual[key] != wanted[key]]
    problems = []
    if different:
        if not update:
            problems.append("{} environment's {} differ from factory.py".format(ENVIRONMENT, ", ".join(different)))
        else:
            gh_api("-X", "PUT", path, input={**wanted, "reviewers": [{"type": "User", "id": user_id(login)}
                                                                    for login in logins]})
            print("  fixed: set up the {} environment ({})".format(
                ENVIRONMENT, "it was missing" if current is None else ", ".join(different)))

    # Exactly one branch policy: the branch main (type branch, so that a tag
    # named main doesn't match).
    policies_path = "{}/deployment-branch-policies".format(path)
    policies = gh_json(policies_path)["branch_policies"]
    allowed = [(p.get("type"), p["name"]) for p in policies]
    if allowed != [("branch", "main")]:
        if not update:
            problems.append("{} environment allows {}, not just the main branch".format(
                ENVIRONMENT, ", ".join("{} {}".format(*a) for a in allowed) or "nothing"))
        else:
            for policy in policies:
                if (policy.get("type"), policy["name"]) != ("branch", "main"):
                    gh_api("-X", "DELETE", "{}/{}".format(policies_path, policy["id"]))
            if ("branch", "main") not in allowed:
                gh_api("-X", "POST", policies_path, "-f", "name=main", "-f", "type=branch")
            print("  fixed: allowed just the main branch (was {})".format(
                ", ".join("{} {}".format(*a) for a in allowed) or "nothing"))
    return problems


# whatwg/deploy gives a repository upload credentials for the site in its
# "site" custom property: a standard's host, like fullscreen.spec.whatwg.org,
# or "whatwg.org" for whatwg/whatwg.org's sites. Only organization owners can
# set it (through the organization, which needs the admin:org scope), so this
# only checks it.
PROPERTY = "site"
SITE_REPOSITORY = ("whatwg/whatwg.org", "whatwg.org")


def standard_host(shortname):
    """A standard's host, from its href in db.json."""
    return urllib.parse.urlsplit(standard(shortname)[0]["href"]).hostname


def check_site_property(update, repo):
    expected = standard_host(repo.split("/")[1])
    values = {v["property_name"]: v["value"] for v in gh_json("repos/{}/properties/values".format(repo))}
    if values.get(PROPERTY) == expected:
        return []
    return ["the \"{}\" custom property is {}, not {}; an organization owner needs to set it (whatwg/deploy "
            "won't give it upload credentials until then)".format(PROPERTY, values.get(PROPERTY) or "unset", expected)]


def check_site_property_everywhere(shortnames):
    """Organization-wide: the property is only editable by organization actors,
    every value belongs to the repository it's on (a standard's own host, or
    whatwg.org for whatwg/whatwg.org), and no value is on two repositories.
    Returns problems."""
    problems = []
    try:
        schema = gh_json("orgs/{}/properties/schema/{}".format(ORG, PROPERTY))
    except RuntimeError as e:
        return ["couldn't read the \"{}\" custom property: {}".format(PROPERTY, e)]
    if schema.get("values_editable_by", "org_actors") != "org_actors":
        problems.append("repository admins can set the \"{}\" custom property, so any of them could deploy to any "
                        "site; only organization actors should".format(PROPERTY))
    if schema.get("value_type") != "string" or schema.get("default_value") not in (None, ""):
        problems.append("the \"{}\" custom property should be a string with no default value (a default would "
                        "give every repository a site)".format(PROPERTY))
    try:
        pages = json.loads(gh_api("orgs/{}/properties/values".format(ORG), "--paginate", "--slurp"))
    except RuntimeError as e:
        return problems + ["couldn't list repositories' custom properties: {}".format(e)]
    expected = {"{}/{}".format(ORG, s): standard_host(s) for s in shortnames}
    expected[SITE_REPOSITORY[0]] = SITE_REPOSITORY[1]
    seen = {}
    for repo in (r for page in pages for r in page):
        name = repo["repository_full_name"]
        value = {v["property_name"]: v["value"] for v in repo["properties"]}.get(PROPERTY)
        if not value:
            continue
        if value in seen:
            problems.append("{} and {} both have \"{}\" {}".format(seen[value], name, PROPERTY, value))
        seen[value] = name
        if expected.get(name) != value:
            problems.append("{} has \"{}\" {}, but {}".format(
                name, PROPERTY, value, "should have {}".format(expected[name]) if name in expected
                else "isn't a standard in whatwg/sg's db.json, or whatwg/whatwg.org"))
    return problems


OWNERS = []


def organization_owners():
    if not OWNERS:
        OWNERS.extend(m["login"] for page in json.loads(gh_api(
            "orgs/{}/members?role=admin&per_page=100".format(ORG), "--paginate", "--slurp")) for m in page)
    return OWNERS


def check_no_admins(update, repo):
    """Nobody but the organization's owners (who are admins everywhere) has
    admin access, directly or through a team. A repository's admins can change
    its rulesets and its production environment, which amounts to deploying
    anything to its site. Only checked, as fixing it takes access away from
    people: give them maintain or write instead."""
    owners = organization_owners()
    users = json.loads(gh_api("repos/{}/collaborators?affiliation=direct&per_page=100".format(repo),
                              "--paginate", "--slurp"))
    admins = sorted(u["login"] for page in users for u in page
                    if u.get("permissions", {}).get("admin") and u["login"] not in owners)
    teams = json.loads(gh_api("repos/{}/teams?per_page=100".format(repo), "--paginate", "--slurp"))
    admin_teams = sorted(t["slug"] for page in teams for t in page if t.get("permission") == "admin")
    problems = []
    if admins:
        problems.append("admin access, which only organization owners should have: {}".format(", ".join(admins)))
    if admin_teams:
        problems.append("admin access through teams: {}".format(", ".join(admin_teams)))
    return problems


REPO_CHECKS = [check_bot_access, check_no_admins, check_branch_protection, check_environment, check_site_property]


def settings(shortnames, update, everywhere=False):
    """Returns whether all settings are (now) correct. With everywhere (for
    --all), also checks the organization."""
    ok = True
    if everywhere:
        print(ORG)
        problems = check_site_property_everywhere(shortnames)
        for problem in problems:
            print("  problem: {}".format(problem))
        ok = not problems
    for shortname in shortnames:
        repo = "{}/{}".format(ORG, shortname)
        print(repo)
        for check in REPO_CHECKS:
            try:
                problems = check(update, repo)
            except RuntimeError as e:
                problems = [str(e)]
            for problem in problems:
                print("  problem: {}".format(problem))
            ok = ok and not problems
    return ok


def all_shortnames():
    return [href_to_shortname(standard["href"])
            for workstream in DB["workstreams"] for standard in workstream["standards"]]


def update_all_standards(create_prs = False):
    for workstream in DB["workstreams"]:
        for standard in workstream["standards"]:
            shortname = href_to_shortname(standard["href"])

            update_files(shortname, standard["name"], True)

            if create_prs:
                 create_pr(shortname)


def main():
    global TEMPLATES, FACTORY_DB, TEMPLATE_PARTS

    TEMPLATES = gather_files(".template")
    FACTORY_DB = json.loads(read_file("factory.json"))
    TEMPLATE_PARTS = gather_files(".template-part")

    parser = argparse.ArgumentParser()
    parser.add_argument("--single", nargs=2, type=str, metavar=("<shortname>", "<h1>"), help="generate a single standard, e.g., --single xhr XMLHttpRequest")
    parser.add_argument("--all", action="store_true", help="generate all standards (as per SG's db.json)")
    parser.add_argument("--create-prs", action="store_true", help="create PRs; can only be used in combination with --all")
    parser.add_argument("--check-settings", action="store_true", help="instead of files, check the GitHub repository settings (needs gh); use with --all or --single")
    parser.add_argument("--update-settings", action="store_true", help="instead of files, fix the GitHub repository settings (needs gh, with admin access); use with --all or --single")
    args = parser.parse_args()

    if args.check_settings or args.update_settings:
        if args.all:
            shortnames = all_shortnames()
        elif args.single:
            shortnames = [args.single[0]]
        else:
            parser.print_help()
            exit(1)
        exit(0 if settings(shortnames, args.update_settings, everywhere=args.all) else 1)

    if args.single and not args.create_prs:
        update_files(args.single[0], args.single[1])
    elif args.all:
        update_all_standards(args.create_prs)
    else:
        parser.print_help()
        exit(1)
    exit(0)

main()
