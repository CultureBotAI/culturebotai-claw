# Historical PR263 retirement command provenance

Prepared 2026-11-30 UTC for [EdgeMech issue228](https://github.com/CultureBotAI/EdgeMech/issues/228).

Purpose: retain reviewable source provenance for the explicitly authorized retirement
of one historical EdgeMech PR263 worktree and its original local branch, after the
repaired PR merged into its declared dependency branch. This document adds no
executable helper, cleanup framework, replay mode or authorization.

Inputs were the exact user release, the coordinator's no-active-use confirmation,
the original worktree at `10ee54cdd8a9f44e4bbe017159ba70d846dbe246`, associated Git
metadata, and verified ancestry into the actual merged destination
`79f2d8043121bfedce98a83382189aa312258854`. The old checkout was not advanced to the
repaired head. Outputs were private full pax archives, a history bundle, manifests,
extraction/readback results, an additive locator map, a recovery ref, and the final
retirement receipt. All other worktree registrations and local heads were preserved.

The original bytes, native command events and private bindings remain in the
private campaign archive. **Every source block below is a non-executed, redacted
projection or explicitly bounded excerpt of those historical commands.** It is
not the program that ran and must not be represented as such. The original
commands ran once through native execution; no mutation was replayed to prepare
this document. Commands, comparisons and artifacts that are omitted from an
excerpt remain in the complete private capture.

## Source and result binding

| Private artifact role | SHA256 |
|---|---|
| Twenty completed native command events covering archival, verification, retirement and receipts | `a355e14913d4c6f9e706201de7c415a5f84044f291ed3b0e19d6c0970f308e85` |
| Exact native retirement execution event | `daa4dcda62ab3fbe07855f439fbdd811b917bafcea0195ba30d16adb02260009` |
| Exact executed retirement shell source, including inline Python | `12b4da81f64ff137036cdcac5317386fbd58fb2bde9b4b0437f5deb42db9916c` |
| User release | `f100ffbf50fe03c81e165cca286b30840662abbb31295850b072ddd63fc7f5a1` |
| Coordinator no-active-use confirmation | `c64a02bb0d68c7f9697f118edfd1f472fd8cc6cbaeaa73236e26d0ccc7671d37` |
| Prepared retirement plan | `f2ab42ee140fde255b87a921f21e068c9951188c797b84eecac2026805e2e6d9` |
| Verified locator map | `8fc362805f6fc307f89a8f13df7f1f177f7d3828f21e1b1bd6f5b8d4317456d5` |
| Final retirement result | `ff474be3f9c9a051e3225aff31d4717fa0bdd0c0b4702c44b84a5b753b584217` |
| Full worktree pax archive | `eb53777fd6ae305d50aa04984af970102b066932ef235d5049ccf989665fa652` |
| Associated worktree Git metadata pax archive | `58f36205e4a1698040619d5bdccb45bba2f00a97aac2170f40dbed16e2edac24` |
| Complete original history bundle | `bc60ced7a0d47331aa01853abb8ffb0c8f77678cf58c34cba87367ed9d26de69` |

The native retirement `CommandExecution` completed at
2026-11-30T01:34:37.061Z with status `completed`, exit0 and duration0.566955375s.
Its retained output records recovery-ref creation, ordinary `git worktree remove`
and expected-old-value `update-ref --no-deref -d`, each exit0. No force removal or
remote mutation occurred. The exact native identifier and full output stay private;
the event digest above binds them. The surrounding display truncated the middle
of verbose output; it did not remove those terminal operation lines or the native
completion record.

The final source/readback checks cover 3,214 worktree regular files plus seven
worktree-metadata files, 21 unchanged symlink strings and three nested fixture Git
directories. Paths, modes, owner/group observations, mtimes, flags, link counts and
xattr observations matched; recorded ACL entry counts were zero. Earlier
extraction-container mtime, ACL-listing column spacing and path-order comparisons
failed and were retained before the corrected comparisons passed. These failures
were not rewritten as initial success. Absolute symlinks were not rewritten; the
archive is forensic evidence, not a runnable relocated checkout.

## Bounded archive and verification source excerpts

The historical shell variables `C`, `D`, `T`, `G` and `CO` bound private campaign,
archive, worktree, worktree-metadata and coordinator roots. Those private bindings
are deliberately omitted. The following blocks preserve selected source statements
and their order; they do not contain a complete command that was executed.

The archival producer completed at2026-11-30T01:27:20.325Z, exit0. It had already
created an exclusive private output directory and checked the tracked/index state.
It captured source bytes and metadata without Git-ignore filtering:

```text
for pair in "worktree|$T" "git-metadata|$G"; do
  label=${pair%%|*}
  source_root=${pair#*|}
  (cd "$source_root" && find . -print0 | LC_ALL=C sort -z) > "$D/original-manifests/$label.paths0"
  (cd "$source_root" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 shasum -a 256) > "$D/original-manifests/$label.files.sha256"
  (cd "$source_root" && find . -print0 | LC_ALL=C sort -z | xargs -0 stat -f '%N|%p|%u|%g|%Fm|%Sf|%l') > "$D/original-manifests/$label.metadata.txt"
  (cd "$source_root" && find . -type l -print0 | LC_ALL=C sort -z | while IFS= read -r -d '' link; do printf '%s\0' "$link"; readlink "$link"; done) > "$D/original-manifests/$label.symlinks.bin"
  (cd "$source_root" && find . -print0 | LC_ALL=C sort -z | xargs -0 /bin/ls -lde) > "$D/original-manifests/$label.acls.txt"
  (cd "$source_root" && find . -print0 | LC_ALL=C sort -z | xargs -0 /usr/bin/xattr -ls) > "$D/original-manifests/$label.xattrs.txt"
  (set -C; /usr/bin/tar --format pax --mac-metadata --fflags -cpf - -C "$source_root" . > "$D/$label.pax.tar") 2> "$D/$label.archive.stderr"
  /usr/bin/tar --mac-metadata --fflags -xpf "$D/$label.pax.tar" -C "$D/readback/$label" 2> "$D/$label.extract.stderr"
done
shasum -a 256 "$D/worktree.pax.tar" "$D/git-metadata.pax.tar" > "$D/archives.sha256"
```

The final complete archive/readback comparison completed at01:29:49.993Z, exit0.
These are exact statements from its loop; manifest regeneration between them is
omitted from this bounded excerpt and retained in the private command capture:

```text
  (cd "$readback_root" && shasum -a 256 -c "$D/original-manifests/$label.files.sha256") > "$D/$label.readback-hashes-final.txt"
  (cd "$source_root" && shasum -a 256 -c "$D/original-manifests/$label.files.sha256") > "$D/$label.source-recheck-hashes-final.txt"
```

```text
  for suffix in paths0 metadata.txt symlinks.bin xattrs.txt; do cmp "$D/original-manifests/$label.$suffix" "$D/readback-manifests-final/$label.$suffix"; done
  diff -b "$D/original-manifests/$label.acls.txt" "$D/readback-manifests-final/$label.acls.txt"
  awk '/^[[:space:]]+[0-9]+:/ {n++} END {print n+0}' "$D/original-manifests/$label.acls.txt" > "$D/$label.acl-entry-count.txt"
```

The later immediate-source preflight sorted the retained path lists before
comparison, used `%.9Fm` in the metadata observation, and checked the clean tracked
state again. Its final completion at01:34:10.710Z was exit0. These additional
observations remain in the private capture; no preflight result is inferred merely
from archive creation.

## Exact retirement source with explicit redactions

Only private path literals and the private recovery-ref literal are replaced with
angle-bracket tokens in this projection. The original40-line shell source is bound
above. It invoked the existing CLAW APIs directly; it did not execute a newly saved
helper file or produce the later jq result receipt itself.

```text
PYTHONDONTWRITEBYTECODE=1 GIT_OPTIONAL_LOCKS=0 .venv/bin/python -B - <<'PY'
import subprocess
from pathlib import Path
from plugins.lock_manager import LockManager
from plugins.repository_settings import RepositorySettings
co = Path('<COORDINATOR_ROOT>')
target = co / '<OLD_WORKTREE_RELATIVE_PATH>'
d = Path('<PRIVATE_ARCHIVE_ROOT>')
old = '10ee54cdd8a9f44e4bbe017159ba70d846dbe246'
branch = 'refs/heads/campaign/science-intake-deadline-20261129'
def git(root, *args):
    result = subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, timeout=20)
    print('git', str(root), *args, 'EXIT', result.returncode, flush=True)
    if result.stdout: print(result.stdout, end='', flush=True)
    if result.stderr: print(result.stderr, end='', flush=True)
    result.check_returncode()
    return result.stdout.strip()
resolved = RepositorySettings.from_environment(config={'repositories': {'edgemech': {'path': str(target)}}}, environ={}).get_target('edgemech')
assert Path(resolved.path).resolve() == target.resolve()
with LockManager().lock('edgemech', 'retire-released-old-pr263-worktree-20261130', timeout=180):
    assert git(target, 'rev-parse', '--show-toplevel') == str(target)
    assert git(target, 'rev-parse', 'HEAD') == old
    assert git(target, 'symbolic-ref', 'HEAD') == branch
    assert git(target, 'remote', 'get-url', 'origin') == 'https://github.com/CultureBotAI/EdgeMech.git'
    assert git(target, 'rev-parse', '--path-format=absolute', '--git-common-dir') == str(co / '.git')
    assert not git(target, 'status', '--porcelain=v1', '--untracked-files=all')
    flags = git(target, 'ls-files', '-v')
    assert all(line.startswith('H ') for line in flags.splitlines())
    assert not git(target, 'ls-files', '--unmerged')
    meta = co / '<OLD_WORKTREE_GIT_METADATA_RELATIVE_PATH>'
    assert not any((meta / name).exists() for name in ('index.lock','locked','MERGE_HEAD','rebase-merge','rebase-apply','CHERRY_PICK_HEAD','BISECT_LOG'))
    git(co, 'merge-base', '--is-ancestor', old, '79f2d8043121bfedce98a83382189aa312258854')
    refs = git(co, 'worktree', 'list', '--porcelain')
    assert refs.count('branch ' + branch + '\n') == 1
    git(co, 'update-ref', '<PRIVATE_RECOVERY_REF>', old, '0' * 40)
    git(co, 'worktree', 'remove', str(target))
    assert not target.exists() and not target.is_symlink()
    git(co, 'update-ref', '--no-deref', '-d', branch, old)
print('RETIRED_EXACT_OLD_PR263_WORKTREE_AND_LOCAL_BRANCH')
PY
```

## jq receipt producers and final readback

The locator/plan producer completed at01:30:38.180Z, exit0. This exact bounded
excerpt produced the symlink locator input to the larger locator map; private
binding assignments and the remainder of that jq object are omitted:

```text
(cd "$T" && find . -type l -print0 | LC_ALL=C sort -z | while IFS= read -r -d '' link; do target=$(readlink "$link"); jq -n --arg path "$link" --arg target "$target" --arg original "$T" --arg extracted "$D/readback/worktree" '{relative_path:$path,original_target_string:$target,extracted_link_target_unchanged:true,mapped_target_locator:(if ($target|startswith($original+"/")) then $extracted+($target|ltrimstr($original)) else $target end)}'; done) | jq -s . > "$D/symlink-locators.json"
```

The final result producer completed at01:35:27.916Z, exit0. Below is its original
jq command with only the private recovery-ref string redacted. The booleans record
already observed results; jq did not execute cleanup or prove those statements:

```text
jq -n --arg completed_at "$(cat "$D/retirement-verified-at.txt")" --arg archive_root "$D" '{schema:"m5-private-retirement-result/v1", status:"RETIRED_VERIFIED", verified_at_utc:$completed_at,archive_root:$archive_root,old_head:"10ee54cdd8a9f44e4bbe017159ba70d846dbe246",recovery_ref:"<PRIVATE_RECOVERY_REF>",worktree_removed:true,git_registration_removed:true,local_branch_compare_deleted:true,ordinary_remove_exit:0,compare_delete_exit:0,force_used:false,remote_mutations:false,all_other_worktree_registrations_unchanged:true,all_other_local_heads_unchanged:true,source_regular_files_verified:3221,symlink_strings_preserved:21,nested_fixture_git_roots_preserved:3,original_historical_locators_rewritten:false,four_saves_repeated:false,logical_archive_bytes_not_disk_reclaim:true,plan:"RETIREMENT-PLAN.json",locators:"LOCATOR-MAP.json",preservation_comparison_note:"Initial immediate path check used unsorted find output; sorting to the original manifest order passed. Earlier extraction-container mtime and ls column spacing observations are retained; final metadata comparison passed."}' > "$D/RETIREMENT-RESULT.json"
jq -e '.status=="RETIRED_VERIFIED" and .all_other_local_heads_unchanged' "$D/RETIREMENT-RESULT.json"
shasum -a 256 "$D/RETIREMENT-RESULT.json"
```

Separate native readback at01:34:54.405Z verified exact path/ref absence, retained
recovery tip and the remaining registrations. The result producer also compared
all other local heads to the before-list after excluding only the named ref.
Independent review subsequently checked live registration/head lists against the
saved after-lists and the retained preservation logs. No scientific assessment,
production coverage, other merge or deployment to main follows from retirement.

## Review boundary

This companion requires its own independent source-equivalence and privacy review.
The earlier review of the three-file supervisor metadata writer does not cover it.
At preparation, CLAW PR1301 was OPEN at
`749350baac010151f08015956b9d51965626587b`, with base
`5669421db46a6e6142479caecd761dc57928ac78`. Its original three reviewed files are
unchanged. This additive historical provenance does not expand the writer's fixed
three-target API or its authority, and grants no merge permission.
