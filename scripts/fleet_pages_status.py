#!/usr/bin/env python3
"""Check every CultureBotAI Mech's published GitHub Pages revision against main.

The report is deliberately based on GitHub's remote state, not local clones:

* fleet membership comes from claw's manifest, which is the authority. The
  organization is *also* listed, and any Mech-named repository publishing a site
  without being a manifest member is reported as such rather than quietly folded
  in -- that gap is a finding, not a detail. AntibioticMech and HabitatMech were
  both in it when this was written; both have since been admitted;
* the published revision comes from the newest successful ``github-pages``
  deployment;
* freshness compares that revision with the current default-branch head; and
* the public site is requested independently, because a successful deployment
  record does not prove that the URL is reachable now.

"Behind by N commits" on its own is a poor answer to "is the site current".
Measured across the fleet, every Mech was one commit behind and in every case
the commit changed `.env.example`, a justfile recipe or a vendored script --
nothing the published site is built from. A site is only *stale* when main
carries changes to the files it is served from, so the compare is intersected
with the Pages source path GitHub reports (``source.path`` for a branch-served
site). Where that cannot be determined -- a site built by a workflow from
inputs only the workflow knows -- the report says the narrowing was not
possible rather than guessing.

A deployment that is queued or in progress is also not staleness: it is the
newest commit being published right now, and reporting it as STALE would train
a reader to ignore the column.

Exit codes: 0 all discovered Pages sites are current and reachable, 1 at least
one finding or incomplete repo check, 2 discovery/usage failure.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from kg_microbe_fleet import load_fleet_manifest  # noqa: E402
from kg_microbe_fleet.roots import (  # noqa: E402
    MechRootError,
    resolve_mech_root,
)
from kg_microbe_fleet.roots import (  # noqa: E402
    claw_root as default_claw_root,
)
from kg_microbe_pages.budgets import BudgetError, NativeBudgetCheck, load_budgets  # noqa: E402
from kg_microbe_pages.budgets import audit as audit_pages_budget  # noqa: E402
from kg_microbe_site.contract import check_site, site_asset_base, site_base_path  # noqa: E402
from kg_microbe_site.contrast import check_stylesheet  # noqa: E402

DEFAULT_ORG = "CultureBotAI"
DEFAULT_REPO_LIMIT = 300
DEFAULT_DEPLOYMENT_LIMIT = 20
FLEET_PATTERN = re.compile(r"(?i)mech$")
SUITE_SITE_REPO = "CultureBotAI.github.io"
SUITE_SITE_PAGE_PATH = "mechs/"
PREFERRED_ORDER = (
    "CultureMech",
    "MediaIngredientMech",
    "CommunityMech",
    "TraitMech",
    "proteintraitsmech",
    "HabitatMech",
    "CellStructureMech",
    "AntibioticMech",
)


class ApiError(RuntimeError):
    """A GitHub API response that could not be used."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class GitHubClient:
    def __init__(
        self,
        token: str | None = None,
        timeout: float = 20,
        use_gh_cli: bool | None = None,
    ):
        self.token = token
        self.timeout = timeout
        self.api_root = "https://api.github.com"
        self.use_gh_cli = (
            bool(shutil.which("gh")) if use_gh_cli is None and not token else bool(use_gh_cli)
        )

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "culturebotai-fleet-pages-status",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _gh_api_json(self, path: str) -> Any:
        endpoint = path.removeprefix(self.api_root) if path.startswith(self.api_root) else path
        try:
            proc = subprocess.run(
                [
                    "gh",
                    "api",
                    "-H",
                    "Accept: application/vnd.github+json",
                    "-H",
                    "X-GitHub-Api-Version: 2022-11-28",
                    endpoint,
                ],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ApiError(str(exc)) from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or f"gh api exited {proc.returncode}").strip()
            match = re.search(r"HTTP (\d{3})", detail)
            code = int(match.group(1)) if match else None
            raise ApiError(detail, code)
        try:
            return json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise ApiError(str(exc)) from exc

    def json(self, path: str) -> Any:
        if self.use_gh_cli and not self.token:
            return self._gh_api_json(path)
        url = path if path.startswith("https://") else self.api_root + path
        request = urllib.request.Request(url, headers=self._headers())
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if not self.token and exc.code in (401, 403, 429) and shutil.which("gh"):
                return self._gh_api_json(path)
            try:
                body = json.loads(exc.read().decode("utf-8", "replace"))
                detail = body.get("message", str(exc))
            except (json.JSONDecodeError, AttributeError):
                detail = str(exc)
            raise ApiError(f"HTTP {exc.code}: {detail}", exc.code) from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise ApiError(str(exc)) from exc

    def live(self, url: str) -> tuple[int | None, str, str | None]:
        headers = {"User-Agent": "culturebotai-fleet-pages-status"}
        request = urllib.request.Request(url, headers=headers, method="HEAD")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.status, response.geturl(), None
        except urllib.error.HTTPError as exc:
            if exc.code == 405:
                request = urllib.request.Request(url, headers=headers, method="GET")
                try:
                    with urllib.request.urlopen(request, timeout=self.timeout) as response:
                        return response.status, response.geturl(), None
                except urllib.error.HTTPError as get_exc:
                    return get_exc.code, get_exc.geturl(), None
                except (urllib.error.URLError, TimeoutError) as get_exc:
                    return None, url, str(get_exc)
            return exc.code, exc.geturl(), None
        except (urllib.error.URLError, TimeoutError) as exc:
            return None, url, str(exc)


@dataclass
class RepoStatus:
    repo: str
    default_branch: str
    pages_enabled: bool
    manifest_member: bool = False
    site_url: str | None = None
    live_http: int | None = None
    live_url: str | None = None
    main_sha: str | None = None
    published_sha: str | None = None
    published_at: str | None = None
    deployment_state: str | None = None
    latest_attempt_state: str | None = None
    build_type: str | None = None
    source_path: str | None = None
    freshness: str = "UNKNOWN"
    commits_behind: int | None = None
    site_files_changed: int | None = None
    site_paths_known: bool = False
    detail: str | None = None
    error: str | None = None


def _repo_order(name: str) -> tuple[int, str]:
    try:
        return PREFERRED_ORDER.index(name), ""
    except ValueError:
        return len(PREFERRED_ORDER), name.casefold()


def manifest_repo_names() -> set[str]:
    """The Mech repositories claw's manifest declares, by GitHub name.

    The manifest is the authority on membership (CLAUDE.md). Organization
    discovery is the wider net, and the difference between the two is reported
    rather than silently merged.
    """
    try:
        manifest = load_fleet_manifest()
    except Exception:  # noqa: BLE001 - a missing manifest must not hide sites
        return set()
    return {mech.github.split("/")[-1].casefold() for mech in manifest.mechs.values()}


def _list_org_repos(client: GitHubClient, org: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    page = 1
    # Paginate the entire organization before applying the Mech limit. Stopping
    # after ``repo_limit`` arbitrary org repos can miss Mechs that GitHub lists
    # later, while still claiming discovery was complete.
    while True:
        query = urllib.parse.urlencode(
            {"type": "all", "per_page": 100, "page": page}
        )
        batch = client.json(f"/orgs/{urllib.parse.quote(org)}/repos?{query}")
        if not isinstance(batch, list):
            raise ApiError("organization repository response was not a list")
        found.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return found


def _filter_mech_repos(
    found: list[dict[str, Any]], repo_limit: int
) -> tuple[list[dict[str, Any]], bool]:
    mechs = [repo for repo in found if FLEET_PATTERN.search(repo.get("name", ""))]
    mechs.sort(key=lambda repo: _repo_order(repo["name"]))
    return mechs[:repo_limit], len(mechs) > repo_limit


def _find_suite_repo(
    found: list[dict[str, Any]], org: str
) -> dict[str, Any] | None:
    candidates = {f"{org}.github.io".casefold(), SUITE_SITE_REPO.casefold()}
    for repo in found:
        if str(repo.get("name", "")).casefold() in candidates:
            return repo
    return None


def discover_repos(
    client: GitHubClient, org: str, repo_limit: int
) -> tuple[list[dict[str, Any]], bool]:
    """Return Mech repositories and whether org discovery exceeded the limit."""
    return _filter_mech_repos(_list_org_repos(client, org), repo_limit)


def _status_for_deployment(
    client: GitHubClient, org: str, repo: str, deployment_id: int
) -> dict[str, Any] | None:
    statuses = client.json(
        f"/repos/{urllib.parse.quote(org)}/{urllib.parse.quote(repo)}"
        f"/deployments/{deployment_id}/statuses?per_page=100"
    )
    return statuses[0] if statuses else None


def _classify_comparison(comparison: dict[str, Any]) -> tuple[str, int | None, str | None]:
    """Classify ``published...main`` using GitHub's compare response."""
    status = comparison.get("status")
    if status == "identical":
        return "CURRENT", 0, None
    if status == "ahead":
        behind = int(comparison.get("ahead_by", 0))
        return "STALE", behind, f"main is {behind} commit(s) ahead of the published site"
    if status == "behind":
        count = int(comparison.get("behind_by", 0))
        return "DEPLOYED_AHEAD", None, f"published revision is {count} commit(s) ahead of main"
    if status == "diverged":
        return "DIVERGED", None, "published revision and main have diverged"
    return "UNKNOWN", None, f"unrecognized compare status: {status!r}"


def _site_files(comparison: dict[str, Any], result: "RepoStatus") -> int | None:
    """How many changed files the published site is actually built from.

    None when that cannot be answered -- a workflow-built site assembles its
    inputs in ways only the workflow knows, and guessing there would turn an
    honest "unknown" into a confident wrong number.
    """
    files = comparison.get("files")
    if files is None or not result.site_paths_known:
        return None
    if not result.source_path:
        # The whole repository is served, so every changed file is site content.
        return len(files)
    prefix = result.source_path + "/"
    return sum(1 for f in files if str(f.get("filename", "")).startswith(prefix))


def check_repo(
    client: GitHubClient,
    org: str,
    repo_data: dict[str, Any],
    deployment_limit: int,
    check_live: bool = True,
    live_subpath: str = "",
) -> RepoStatus:
    repo = repo_data["name"]
    branch = repo_data.get("default_branch") or "main"
    result = RepoStatus(
        repo=repo,
        default_branch=branch,
        manifest_member=bool(repo_data.get("_manifest_member")),
        pages_enabled=bool(repo_data.get("has_pages")),
    )
    if not result.pages_enabled:
        result.freshness = "NO_PAGES"
        result.detail = "GitHub reports Pages is not enabled"
        return result

    try:
        # The /pages endpoint gives the served path and the build type. Without
        # it the site URL is a guess and the compare cannot be narrowed.
        try:
            pages = client.json(
                f"/repos/{urllib.parse.quote(org)}/{urllib.parse.quote(repo)}/pages"
            )
            result.build_type = pages.get("build_type")
            result.site_url = pages.get("html_url") or result.site_url
            source = pages.get("source") or {}
            path = (source.get("path") or "").strip("/")
            if result.build_type == "legacy":
                # "/" means the whole repository is served, which narrows nothing.
                result.source_path = path or ""
                result.site_paths_known = True
        except ApiError:
            pass

        branch_data = client.json(
            f"/repos/{urllib.parse.quote(org)}/{urllib.parse.quote(repo)}"
            f"/branches/{urllib.parse.quote(branch, safe='')}"
        )
        result.main_sha = branch_data["commit"]["sha"]

        query = urllib.parse.urlencode(
            {"environment": "github-pages", "per_page": deployment_limit}
        )
        deployments = client.json(
            f"/repos/{urllib.parse.quote(org)}/{urllib.parse.quote(repo)}/deployments?{query}"
        )
        if not deployments:
            result.detail = "Pages is enabled but no github-pages deployment was found"
            result.freshness = "UNKNOWN"
            return result

        successful: tuple[dict[str, Any], dict[str, Any]] | None = None
        for index, deployment in enumerate(deployments):
            status = _status_for_deployment(client, org, repo, deployment["id"])
            state = status.get("state") if status else "unknown"
            if index == 0:
                result.latest_attempt_state = state
            if state == "success":
                successful = deployment, status or {}
                break

        if successful is None:
            result.deployment_state = result.latest_attempt_state
            result.detail = (
                f"no successful deployment among the newest {len(deployments)} attempt(s)"
            )
            result.freshness = "UNKNOWN"
            return result

        deployment, status = successful
        result.deployment_state = status.get("state")
        result.published_sha = deployment.get("sha")
        result.published_at = status.get("updated_at") or deployment.get("updated_at")
        base_url = status.get("environment_url") or result.site_url or (
            f"https://{org.casefold()}.github.io/{repo}/"
        )
        if live_subpath:
            result.site_url = base_url.rstrip("/") + "/" + live_subpath.lstrip("/")
        else:
            result.site_url = base_url

        if result.published_sha == result.main_sha:
            result.freshness = "CURRENT"
            result.commits_behind = 0
        elif result.published_sha and result.main_sha:
            compare = client.json(
                f"/repos/{urllib.parse.quote(org)}/{urllib.parse.quote(repo)}"
                f"/compare/{result.published_sha}...{result.main_sha}"
            )
            result.freshness, result.commits_behind, result.detail = _classify_comparison(
                compare
            )
            if result.freshness == "STALE":
                touched = _site_files(compare, result)
                result.site_files_changed = touched
                if touched == 0 and result.site_paths_known:
                    result.freshness = "CURRENT_CONTENT"
                    result.detail = (
                        f"{result.commits_behind} commit(s) behind, none touching "
                        f"{result.source_path + '/' if result.source_path else 'the served tree'}"
                    )
                elif touched and result.site_paths_known:
                    result.detail = (
                        f"{result.commits_behind} commit(s) behind, {touched} "
                        f"changing files the site is served from"
                    )

        if result.latest_attempt_state in ("queued", "in_progress") and result.freshness in (
            "STALE",
            "CURRENT_CONTENT",
        ):
            result.freshness = "DEPLOYING"
            result.detail = (
                f"a deployment is {result.latest_attempt_state}; the newest commit "
                f"is publishing now"
            )

        if check_live and result.site_url:
            result.live_http, result.live_url, live_error = client.live(result.site_url)
            if live_error:
                result.detail = "; ".join(filter(None, [result.detail, live_error]))
    except (ApiError, KeyError, TypeError, ValueError) as exc:
        result.error = str(exc)[:300]
    return result


def collect_local_audits(claw_root: Path | None = None) -> list[dict[str, Any]]:
    """Run local page_budgets and site_contract audits across manifest Mechs."""
    resolved_claw = claw_root.resolve() if claw_root is not None else default_claw_root()
    manifest = load_fleet_manifest()
    audits: list[dict[str, Any]] = []
    for key in sorted(manifest.mechs):
        mech = manifest.mechs[key]
        budget_cap = mech.capabilities.get("page_budgets")
        contract_cap = mech.capabilities.get("site_contract")
        budget_enabled = bool(budget_cap and budget_cap.is_enabled)
        contract_enabled = bool(contract_cap and contract_cap.is_enabled)
        if not budget_enabled and not contract_enabled:
            continue
        row: dict[str, Any] = {
            "mech": key,
            "repo": mech.github.split("/")[-1],
            "configured": False,
            "page_budgets_enabled": budget_enabled,
            "site_contract_enabled": contract_enabled,
            "budget_ok": None,
            "budget_total_bytes": None,
            "budget_total_files": None,
            "budget_failures": [],
            "budget_note": None,
            "site_contract_ok": None,
            "site_html_pages": None,
            "site_stylesheets": None,
            "site_finding_counts": {},
            "site_notes": [],
            "error": None,
        }
        try:
            root = resolve_mech_root(key, claw_root=resolved_claw)
            row["configured"] = True
        except MechRootError as exc:
            row["error"] = str(exc)
            audits.append(row)
            continue

        if budget_enabled and budget_cap is not None:
            try:
                budgets = load_budgets(root / budget_cap.settings["budgets_path"])
                site_dir = root / budget_cap.settings["site_path"]
                metrics, failures = audit_pages_budget(site_dir, budgets)
                row["budget_total_bytes"] = metrics.get("total_bytes")
                row["budget_total_files"] = metrics.get("total_files")
                row["budget_failures"] = list(failures)
                row["budget_ok"] = len(failures) == 0
            except NativeBudgetCheck as exc:
                row["budget_note"] = str(exc)
            except (BudgetError, OSError, KeyError) as exc:
                row["budget_ok"] = False
                row["budget_failures"] = [str(exc)]

        if contract_enabled and contract_cap is not None:
            site_dir = root / contract_cap.settings["site_path"]
            if not site_dir.is_dir():
                row["site_contract_ok"] = False
                row["site_finding_counts"] = {"MISSING_SITE_DIR": 1}
            else:
                allowed = list(contract_cap.settings.get("allowed_hosts", ()))
                declared_root = contract_cap.settings.get("published_root")
                published = (root / declared_root).resolve() if declared_root else None
                if published is not None and not published.is_dir():
                    row["site_contract_ok"] = False
                    row["site_finding_counts"] = {"MISSING_PUBLISHED_ROOT": 1}
                else:
                    pages = sorted(site_dir.rglob("*.html"))
                    stylesheets = sorted(site_dir.rglob("*.css"))
                    findings = check_site(
                        site_dir,
                        allowed_hosts=allowed,
                        pages=pages,
                        published_root=published,
                        base_path=site_base_path(mech),
                        asset_base=site_asset_base(mech),
                    )
                    contrast = []
                    for sheet in stylesheets:
                        contrast.extend(check_stylesheet(sheet))
                    counts: Counter[str] = Counter(f.code for f in findings)
                    counts.update(c.code for c in contrast if not c.is_note)
                    row["site_notes"] = [str(c) for c in contrast if c.is_note]
                    row["site_html_pages"] = len(pages)
                    row["site_stylesheets"] = len(stylesheets)
                    row["site_finding_counts"] = dict(sorted(counts.items()))
                    row["site_contract_ok"] = len(counts) == 0
        audits.append(row)
    return audits


def collect(
    client: GitHubClient,
    org: str = DEFAULT_ORG,
    repo_limit: int = DEFAULT_REPO_LIMIT,
    deployment_limit: int = DEFAULT_DEPLOYMENT_LIMIT,
    check_live: bool = True,
    with_local_audits: bool = False,
    claw_root: Path | None = None,
) -> dict[str, Any]:
    all_repos = _list_org_repos(client, org)
    repos, truncated = _filter_mech_repos(all_repos, repo_limit)
    suite_repo = _find_suite_repo(all_repos, org)
    members = manifest_repo_names()
    for repo in repos:
        repo["_manifest_member"] = repo["name"].casefold() in members
    results = [
        check_repo(client, org, repo, deployment_limit, check_live)
        for repo in repos
    ]
    suite_status = (
        check_repo(
            client,
            org,
            suite_repo,
            deployment_limit,
            check_live,
            live_subpath=SUITE_SITE_PAGE_PATH,
        )
        if suite_repo is not None
        else None
    )
    payload: dict[str, Any] = {
        "org": org,
        "repo_limit": repo_limit,
        "repo_listing_truncated": truncated,
        "repos_discovered": len(repos),
        "manifest_members": sorted(members),
        "publishing_non_members": sorted(
            repo["name"] for repo in repos
            if not repo["_manifest_member"] and repo.get("has_pages")
        ),
        "suite_site": asdict(suite_status) if suite_status is not None else None,
        "results": [asdict(result) for result in results],
    }
    if with_local_audits:
        payload["local_audits"] = collect_local_audits(claw_root=claw_root)
    return payload


def result_is_healthy(result: dict[str, Any], check_live: bool = True) -> bool:
    if result["error"] or result["freshness"] not in ("CURRENT", "CURRENT_CONTENT"):
        return False
    if result["latest_attempt_state"] not in ("success", "queued", "in_progress"):
        return False
    if check_live and not (
        result["live_http"] is not None and 200 <= result["live_http"] < 400
    ):
        return False
    return True


def local_audit_is_healthy(audit_row: dict[str, Any]) -> bool:
    if not audit_row.get("configured"):
        return False
    if audit_row.get("page_budgets_enabled") and not audit_row.get("budget_ok"):
        if audit_row.get("budget_ok") is False or not audit_row.get("budget_note"):
            return False
    if audit_row.get("site_contract_enabled") and not audit_row.get("site_contract_ok"):
        return False
    return True


def report_is_healthy(data: dict[str, Any], check_live: bool = True) -> bool:
    suite_site = data.get("suite_site")
    suite_ok = suite_site is None or result_is_healthy(suite_site, check_live)
    local_audits = data.get("local_audits")
    local_ok = local_audits is None or all(
        local_audit_is_healthy(row) for row in local_audits
    )
    return (
        bool(data["results"])
        and not data["repo_listing_truncated"]
        and suite_ok
        and local_ok
        and all(result_is_healthy(result, check_live) for result in data["results"])
    )


def _format_row(result: dict[str, Any], check_live: bool) -> str:
    if result["live_http"] is not None:
        live = str(result["live_http"])
    elif check_live:
        live = "ERR"
    else:
        live = "SKIP"
    deploy = result["latest_attempt_state"] or "-"
    freshness = result["freshness"]
    behind = result["commits_behind"]
    touched = result["site_files_changed"]
    if freshness == "CURRENT_CONTENT":
        freshness = f"current ({behind} behind)"
    elif freshness == "STALE" and touched:
        freshness = f"STALE ({touched} file(s))"
    elif behind:
        freshness += f" ({behind})"
    sha = (result["published_sha"] or "-")[:8]
    url = result["live_url"] or result["site_url"] or "-"
    return f"{result['repo']:<23} {live:<5} {deploy:<12} {freshness:<22} {sha:<10} {url}"


def _format_notes(result: dict[str, Any]) -> str | None:
    notes = []
    if result["error"]:
        notes.append(f"ERROR: {result['error']}")
    if result["detail"]:
        notes.append(result["detail"])
    if result["latest_attempt_state"] not in (None, "success", "queued", "in_progress"):
        notes.append(f"latest deployment attempt is {result['latest_attempt_state']}")
    if result["freshness"] == "STALE" and not result["site_paths_known"]:
        notes.append(
            "built by a workflow, so the change set could not be narrowed to "
            "site sources -- treat the commit count as an upper bound"
        )
    if not notes:
        return None
    return f"  {result['repo']}: " + "; ".join(notes)


def render(data: dict[str, Any], check_live: bool = True) -> str:
    results = data["results"]
    lines = [
        f"GitHub Pages freshness across {data['org']} Mechs",
        "",
        f"{'REPO':<23} {'LIVE':<5} {'DEPLOY':<12} {'SITE VS MAIN':<22} {'PUBLISHED':<10} URL",
    ]
    for result in results:
        lines.append(_format_row(result, check_live))

    suite_site = data.get("suite_site")
    if suite_site is not None:
        lines.extend(["", "Suite site (X-Mech overview)", _format_row(suite_site, check_live)])

    local_audits = data.get("local_audits")
    if local_audits is not None:
        lines.extend(
            [
                "",
                "Local Pages Budget & Site Contract Audits",
                f"{'MECH':<23} {'BUDGET':<10} {'FILES':<8} {'BYTES':<12} {'CONTRACT':<10} {'HTML':<6} {'CSS':<5} FINDINGS",
            ]
        )
        for row in local_audits:
            if not row.get("configured"):
                lines.append(
                    f"{row['mech']:<23} {'UNCONF':<10} {'-':<8} {'-':<12} {'UNCONF':<10} {'-':<6} {'-':<5} {row.get('error') or 'not configured'}"
                )
                continue
            b_state = (
                ("PASS" if row["budget_ok"] else "FAIL")
                if row["page_budgets_enabled"]
                else "N/A"
            )
            if row.get("budget_note"):
                b_state = "NATIVE"
            c_state = (
                ("PASS" if row["site_contract_ok"] else "FAIL")
                if row["site_contract_enabled"]
                else "N/A"
            )
            files_s = str(row["budget_total_files"]) if row["budget_total_files"] is not None else "-"
            bytes_s = str(row["budget_total_bytes"]) if row["budget_total_bytes"] is not None else "-"
            html_s = str(row["site_html_pages"]) if row["site_html_pages"] is not None else "-"
            css_s = str(row["site_stylesheets"]) if row["site_stylesheets"] is not None else "-"
            findings_parts = []
            if row["budget_failures"]:
                findings_parts.extend(row["budget_failures"])
            if row["site_finding_counts"]:
                findings_parts.extend(
                    f"{code}={n}" for code, n in row["site_finding_counts"].items()
                )
            findings_s = "; ".join(findings_parts) if findings_parts else "clean"
            lines.append(
                f"{row['mech']:<23} {b_state:<10} {files_s:<8} {bytes_s:<12} {c_state:<10} {html_s:<6} {css_s:<5} {findings_s}"
            )

            if row.get("budget_note"):
                lines.append(f"  NOTE {row['budget_note']}")
            lines.extend(f"  NOTE {note}" for note in row.get("site_notes", ()))

    lines.extend(["", "Coverage"])
    outside = data.get("publishing_non_members") or []
    if outside:
        lines.append(
            f"  publishing but NOT fleet-manifest members: {', '.join(outside)} "
            f"-- membership is the manifest's to declare (see the Mech standard, "
            f"Tier 1.12)"
        )
    enabled = sum(result["pages_enabled"] for result in results)
    current = sum(
        result["freshness"] in ("CURRENT", "CURRENT_CONTENT") for result in results
    )
    healthy = sum(result_is_healthy(result, check_live) for result in results)
    lines.append(
        f"  discovered {data['repos_discovered']} Mech repos; "
        f"Pages enabled={enabled}; site content current={current}; healthy={healthy}"
    )
    if data["repo_listing_truncated"]:
        lines.append(
            f"  WARNING: discovery exceeded --repo-limit ({data['repo_limit']}); "
            "entire Mech repos may be missing"
        )
    all_rows = [*results, *([suite_site] if suite_site is not None else [])]
    for result in all_rows:
        note = _format_notes(result)
        if note:
            lines.append(note)
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", default=DEFAULT_ORG)
    parser.add_argument("--repo-limit", type=int, default=DEFAULT_REPO_LIMIT)
    parser.add_argument(
        "--deployment-limit", type=int, default=DEFAULT_DEPLOYMENT_LIMIT
    )
    parser.add_argument("--timeout", type=float, default=20)
    parser.add_argument("--no-live-check", action="store_true")
    parser.add_argument(
        "--with-local-audits",
        action="store_true",
        help="Run local kg-microbe-pages audit and kg-microbe-site check on configured Mechs",
    )
    parser.add_argument(
        "--claw-root",
        type=Path,
        default=None,
        help="Explicit claw root for resolving local Mech checkouts with --with-local-audits",
    )
    parser.add_argument("--json", action="store_true", dest="as_json")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.repo_limit < 1 or not 1 <= args.deployment_limit <= 100 or args.timeout <= 0:
        print("limits and timeout must be positive; --deployment-limit cannot exceed 100", file=sys.stderr)
        return 2
    token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
    client = GitHubClient(token=token, timeout=args.timeout)
    try:
        data = collect(
            client,
            org=args.org,
            repo_limit=args.repo_limit,
            deployment_limit=args.deployment_limit,
            check_live=not args.no_live_check,
            with_local_audits=args.with_local_audits,
            claw_root=args.claw_root,
        )
    except ApiError as exc:
        print(f"ERROR: fleet discovery failed: {exc}", file=sys.stderr)
        return 2
    if args.as_json:
        print(json.dumps(data, indent=2, sort_keys=True))
    else:
        print(render(data, check_live=not args.no_live_check))
    return 0 if report_is_healthy(data, check_live=not args.no_live_check) else 1


if __name__ == "__main__":
    raise SystemExit(main())
