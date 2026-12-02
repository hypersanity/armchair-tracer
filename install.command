#!/bin/zsh
# Armchair Tracer: double-click this file in Finder to set up the bridge. It runs, from this folder,
# /usr/bin/python3 host/install.py install --finder: the README's install command (then the doctor) plus --finder, which
# lets install ask once (yes/no) whether to use the Codex inside the ChatGPT or Codex app when no codex is on your PATH;
# nothing else. Install records Codex, and Claude Code when it finds it. Read it before you allow it: it is a script
# from this repository, and macOS asks you to allow it once (the README says how).
cd "${0:A:h}" || exit 1
/usr/bin/python3 host/install.py install --finder
rc=$?
echo
if [ $rc -eq 0 ]; then
  echo "Done: the bridge is installed and the doctor passed. Reload any open YouTube tab. You can close this window."
else
  echo "Not done (exit $rc): read the lines above; each names the next step. You can close this window."
fi
if [ -t 0 ]; then
  read -r "?Press Return to close this window. "
fi
exit $rc
