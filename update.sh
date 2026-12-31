#!/usr/bin/env bash
# Install the newest paper-to-sim zip from the Windows Downloads folder, commit, push and deploy.
# Everything is inside main() so that bash has read it all before this file replaces itself.
main() {
  set -e
  cd "$(dirname "${BASH_SOURCE[0]}")"
  local zip name dir
  zip=$(ls -t /mnt/c/Users/debaj/Downloads/paper-to-sim-v*.zip 2>/dev/null | head -1)
  [ -n "$zip" ] || { echo "No paper-to-sim zip in Downloads."; exit 1; }
  name=$(basename "$zip" .zip)
  echo "Installing $name"
  git add -A
  git diff --cached --quiet || git commit -qm "Save my work before $name"
  dir=$(mktemp -d)
  unzip -q "$zip" -d "$dir"
  cp -r "$dir"/paper-to-sim/. .
  rm -rf "$dir"
  git checkout -q HEAD -- backend/eval/cases.json # the zip has an old copy; papers added here stay
  git add -A
  git diff --cached --quiet || git commit -qm "Update to $name"
  git push origin "$(git branch --show-current)"
  ./deploy.sh
}
main "$@"
exit
