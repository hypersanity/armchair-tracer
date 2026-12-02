#!/bin/zsh
# Armchair Tracer: double-click this file in Finder to remove the bridge. It runs exactly what the README's command
# does, from this folder: /usr/bin/python3 host/install.py uninstall, and nothing else. It never removes cards (that is
# python3 host/install.py remove-cards, which asks you to type yes in Terminal), the folder itself, Codex, Claude Code
# or their logins. Read it before you allow it: it is a script from this repository, and macOS asks you to allow it
# once (the README says how).
cd "${0:A:h}" || exit 1
/usr/bin/python3 host/install.py uninstall
rc=$?
echo
if [ $rc -eq 0 ]; then
  echo "Done: the bridge was removed; the lines above say what was removed and what was left. You can close this window."
else
  echo "Not done (exit $rc): read the lines above; each names the next step. You can close this window."
fi
if [ -t 0 ]; then
  read -r "?Press Return to close this window. "
fi
exit $rc
