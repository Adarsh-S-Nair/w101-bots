# Repository workflow

After each completed change, run the relevant checks, commit only the files or
hunks for that change, and push the commit to the current branch's upstream
before reporting completion. For `master`, push to `origin/master`.

Verify that the remote branch points to the local commit. If the push fails,
preserve the local work and tell the user what remains unpushed. Never force
push to resolve a rejected update.
