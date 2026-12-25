#!/usr/bin/env python

import argparse, functools, os, subprocess, uuid, json, requests, urllib.parse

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


# Repository settings on GitHub, for --check-settings and --update-settings.
# Each check takes whether to fix problems and "whatwg/<shortname>", and
# returns the problems that remain.

REQUIRED_CHECKS = ["Build", "Participation"]
# Rulesets with names ending in this are spec-factory's; others are left alone.
MANAGED = " (via spec-factory, do not edit)"


def gh_api(*args, input=None, allow_404=False):
    command = ["gh", "api", *args]
    if input is not None:
        command += ["--input", "-"]
        input = json.dumps(input)
    result = subprocess.run(command, input=input, capture_output=True, text=True)
    if result.returncode != 0:
        if allow_404 and "HTTP 404" in result.stderr:
            return None
        raise RuntimeError(f"gh api {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def gh_json(*args, **kwargs):
    output = gh_api(*args, **kwargs)
    return None if output is None else json.loads(output)


def gh_list(path):
    return [item for page in gh_json(path, "--paginate", "--slurp") for item in page]


def contains(expected, actual):
    """Whether `actual` has everything in `expected`. GitHub adds defaults."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and contains(v, actual[k]) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(expected) == len(actual) and all(
            any(contains(e, a) for a in actual) for e in expected)
    return expected == actual


def standard(shortname):
    """A standard and its workstream in db.json."""
    for workstream in DB["workstreams"]:
        for entry in workstream["standards"]:
            if href_to_shortname(entry["href"]) == shortname:
                return entry, workstream
    raise RuntimeError(f"{shortname} isn't in db.json")


def editor_logins(repo):
    editors = standard(repo.split("/")[1])[1]["editors"]
    unmapped = [e["name"] for e in editors if not e.get("github")]
    if unmapped:
        raise RuntimeError(f"no \"github\" in whatwg/sg's db.json for {', '.join(unmapped)}")
    return sorted({e["github"] for e in editors})


@functools.cache
def user_id(login):
    return gh_json(f"users/{login}")["id"]


@functools.cache
def organization_owners():
    return {m["login"] for m in gh_list("orgs/whatwg/members?role=admin&per_page=100")}


def check_bot_access(update, repo):
    # whatbot needs write access to report the Participation check.
    permission = gh_api(f"repos/{repo}/collaborators/whatbot/permission", "--jq", ".permission").strip()
    if permission in ("admin", "write"):
        return []
    if not update:
        return [f"whatbot has {permission} access, needs write"]
    gh_api("-X", "PUT", f"repos/{repo}/collaborators/whatbot", "-f", "permission=push")
    print(f"  fixed: gave whatbot write access (was {permission})")
    return []


def check_no_admins(update, repo):
    # Admins can change the rulesets and the production environment, so only
    # organization owners should be. Only reported, as fixing it takes access
    # away from people.
    owners = organization_owners()
    admins = sorted(u["login"] for u in gh_list(f"repos/{repo}/collaborators?affiliation=direct&per_page=100")
                    if u["permissions"]["admin"] and u["login"] not in owners)
    teams = sorted(f"team {t['slug']}" for t in gh_list(f"repos/{repo}/teams?per_page=100")
                   if t["permission"] == "admin")
    return [f"admin access, which only organization owners should have: {', '.join(admins + teams)}"] if admins + teams else []


def pull_request_rule(approvals):
    return {"type": "pull_request", "parameters": {
        "required_approving_review_count": approvals,
        "dismiss_stale_reviews_on_push": False,
        "require_code_owner_review": False,
        "require_last_push_approval": False,
        "required_review_thread_resolution": False,
    }}


def desired_rulesets(repo):
    # A bypass applies to a whole ruleset, so the review requirement, which
    # editors can bypass when merging a pull request, is a ruleset of its own.
    rulesets = {
        "default": ([
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {"type": "required_linear_history"},
            pull_request_rule(0),
            {"type": "required_status_checks", "parameters": {
                "strict_required_status_checks_policy": False,
                "required_status_checks": [{"context": c} for c in REQUIRED_CHECKS],
            }},
        ], []),
        "approval": ([pull_request_rule(1)], [
            {"actor_type": "User", "actor_id": user_id(login), "bypass_mode": "pull_request"}
            for login in editor_logins(repo)]),
    }
    return {name + MANAGED: {
        "name": name + MANAGED, "target": "branch", "enforcement": "active", "bypass_actors": bypass,
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}}, "rules": rules,
    } for name, (rules, bypass) in rulesets.items()}


def check_branch_protection(update, repo):
    # Before the first --update-settings, make sure pull requests report
    # REQUIRED_CHECKS, or none can be merged.
    desired = desired_rulesets(repo)
    existing = {r["name"]: r["id"] for r in gh_json(f"repos/{repo}/rulesets")
                if r["source_type"] == "Repository" and r["name"].endswith(MANAGED)}
    problems = []
    for name, wanted in desired.items():
        if name in existing and contains(wanted, gh_json(f"repos/{repo}/rulesets/{existing[name]}")):
            continue
        if not update:
            problems.append(f"ruleset {name!r} is {'different' if name in existing else 'missing'}")
        elif name in existing:
            gh_api("-X", "PUT", f"repos/{repo}/rulesets/{existing[name]}", input=wanted)
            print(f"  fixed: updated the ruleset {name!r}")
        else:
            gh_api("-X", "POST", f"repos/{repo}/rulesets", input=wanted)
            print(f"  fixed: created the ruleset {name!r}")
    return problems + [f"ruleset {name!r} isn't in factory.py; delete it by hand"
                       for name in sorted(set(existing) - set(desired))]


def check_environment(update, repo):
    # whatwg/deploy only gives upload credentials to jobs in the production
    # environment, which only runs from main, once an editor approves.
    path = f"repos/{repo}/environments/production"
    logins = editor_logins(repo)
    wanted = {
        "reviewers": [("User", login) for login in logins],
        "prevent_self_review": False,
        "wait_timer": 0,
        "can_admins_bypass": False,
        "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True},
    }
    current = gh_json(path, allow_404=True)
    if current is None and not update:
        return ["no production environment"]
    current = current or {}
    rules = {r["type"]: r for r in current.get("protection_rules", [])}
    reviewers = rules.get("required_reviewers", {})
    actual = {
        "reviewers": sorted((r["type"], r["reviewer"].get("login")) for r in reviewers.get("reviewers", [])),
        "prevent_self_review": reviewers.get("prevent_self_review", False),
        "wait_timer": rules.get("wait_timer", {}).get("wait_timer", 0),
        "can_admins_bypass": current.get("can_admins_bypass", True),
        "deployment_branch_policy": current.get("deployment_branch_policy"),
    }
    different = [key for key in wanted if actual[key] != wanted[key]]
    problems = []
    if different and not update:
        problems.append(f"production environment's {', '.join(different)} differ")
    elif different:
        gh_api("-X", "PUT", path, input={**wanted, "reviewers": [{"type": "User", "id": user_id(l)} for l in logins]})
        print(f"  fixed: set up the production environment ({', '.join(different)})")

    # Only the branch main (as a branch, so that a tag named main doesn't count).
    policies = gh_json(f"{path}/deployment-branch-policies")["branch_policies"]
    others = [p for p in policies if (p["type"], p["name"]) != ("branch", "main")]
    if others or len(policies) == len(others):
        if not update:
            problems.append("production environment doesn't allow just the main branch")
        else:
            for policy in others:
                gh_api("-X", "DELETE", f"{path}/deployment-branch-policies/{policy['id']}")
            if len(policies) == len(others):
                gh_api("-X", "POST", f"{path}/deployment-branch-policies", "-f", "name=main", "-f", "type=branch")
            print("  fixed: allowed just the main branch")
    return problems


def standard_host(shortname):
    return urllib.parse.urlsplit(standard(shortname)[0]["href"]).hostname


def check_site_property(update, repo):
    # whatwg/deploy uploads to the site in the "site" custom property, which
    # only organization owners can set, so it's only checked.
    expected = standard_host(repo.split("/")[1])
    value = {v["property_name"]: v["value"] for v in gh_json(f"repos/{repo}/properties/values")}.get("site")
    return [] if value == expected else [f"\"site\" custom property is {value or 'unset'}, needs {expected}"]


def check_site_property_everywhere(shortnames):
    # Repository admins mustn't be able to set it, and no repository may have
    # a value that isn't its own.
    schema = gh_json("orgs/whatwg/properties/schema/site")
    problems = []
    if schema.get("values_editable_by") != "org_actors":
        problems.append("\"site\" custom property is editable by repository admins")
    if schema["value_type"] != "string" or schema.get("default_value"):
        problems.append("\"site\" custom property isn't a string without a default")
    expected = {f"whatwg/{s}": standard_host(s) for s in shortnames}
    expected["whatwg/whatwg.org"] = "whatwg.org"
    for repo in gh_list("orgs/whatwg/properties/values?per_page=100"):
        value = {v["property_name"]: v["value"] for v in repo["properties"]}.get("site")
        name = repo["repository_full_name"]
        if value and value != expected.get(name):
            problems.append(f"{name} has \"site\" {value}, should have {expected.get(name, 'none')}")
    return problems


REPO_CHECKS = [check_bot_access, check_no_admins, check_branch_protection, check_environment, check_site_property]


def settings(shortnames, update, everywhere=False):
    """Returns whether all settings are (now) right. With everywhere (--all),
    also checks the organization."""
    checks = [("whatwg", lambda: check_site_property_everywhere(shortnames))] if everywhere else []
    checks += [(f"whatwg/{s}", lambda check=check, s=s: check(update, f"whatwg/{s}"))
               for s in shortnames for check in REPO_CHECKS]
    ok = True
    printed = None
    for name, check in checks:
        if name != printed:
            print(name)
            printed = name
        try:
            problems = check()
        except RuntimeError as e:
            problems = [str(e)]
        for problem in problems:
            print(f"  problem: {problem}")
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
