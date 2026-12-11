#!/usr/bin/env bash
# Brings the server up to date with GitHub and keeps the edits made on the server.
# ./update.sh        the server's version wins where both sides changed the same lines
# ./update.sh theirs GitHub's version wins there
set -u
cd "$(dirname "$0")" || exit 1
WIN="${1:-ours}"
case "$WIN" in ours|theirs) ;; *) echo "Usage: ./update.sh [ours|theirs]   (ours = the server wins, the default)"; exit 1;; esac

git rev-parse --git-dir >/dev/null 2>&1 || { echo "This folder is not a git clone."; exit 1; }
[ -f .git/MERGE_HEAD ] && { echo "A merge was left unfinished: finishing it with the server's version."; git checkout --ours . 2>/dev/null; git add -A; git commit -q -m "Finish the merge (server version)" ; }
git rebase --abort >/dev/null 2>&1; git stash list | grep -q . && echo "Note: there are old stashes (git stash list); they are untouched."

BRANCH="$(git rev-parse --abbrev-ref HEAD)"
git config user.name  >/dev/null 2>&1 || git config user.name  "DBT server"
git config user.email >/dev/null 2>&1 || git config user.email "server@localhost"

# 1. keep the server's own changes
git add -A
if ! git diff --cached --quiet; then
  git commit -q -m "Edits made on the server, $(date '+%Y-%m-%d %H:%M')" && echo "Saved the edits made on the server (in a commit of its own)."
fi

# 2. fetch and merge
git fetch -q origin || { echo "Could not reach GitHub."; exit 1; }
REMOTE="origin/$BRANCH"
git rev-parse -q --verify "$REMOTE" >/dev/null || { echo "GitHub has no branch $BRANCH."; exit 1; }
BASE="$(git merge-base HEAD "$REMOTE")"
BOTH="$(comm -12 <(git diff --name-only "$BASE" HEAD | sort) <(git diff --name-only "$BASE" "$REMOTE" | sort))"
BEFORE="$(git rev-parse HEAD)"
if ! git merge -q --no-edit -X "$WIN" "$REMOTE" >/tmp/dbt-merge.log 2>&1; then
  # what is left (one side deleted a file the other changed, ...): take the chosen side for everything and finish
  git checkout "--$WIN" . >/dev/null 2>&1
  git add -A
  git commit -q --no-edit >/dev/null 2>&1 || { cat /tmp/dbt-merge.log; echo "The update could not be finished: nothing was lost (git merge --abort goes back)."; exit 1; }
fi

# 3. report
echo
CHANGED="$(git diff --name-only "$BEFORE" HEAD)"
if [ -z "$CHANGED" ]; then echo "Already up to date."; else echo "Updated from GitHub:"; echo "$CHANGED" | sed 's/^/   /'; fi
if [ -n "$BOTH" ]; then
  [ "$WIN" = ours ] && W="the server's version of the shared lines was kept" || W="GitHub's version of the shared lines was taken"
  echo; echo "Changed on BOTH sides ($W): look at these:"; echo "$BOTH" | sed 's/^/   /'
fi
echo; echo "Now restart the application (python app.py, or the service that runs it) and reload the pages."
