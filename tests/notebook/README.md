# Notebook engine and window

`check.py ICEBLOOD` starts `iceblood notebook --engine` and talks to it as the window does (messages in
`pkg/notebook/wire.blood`): results, errors with their place in the cell, the row limit, the sidebar's names,
completion, cancellation, and the engine's end when its window goes away. It opens no window and needs nothing
but Python. `tests/quick.sh` runs it.

`launch.sh DIR` opens the window of the build in `DIR` and fails if it closes. On macOS it also measures a screenshot
with `buttons.py`: the window's own buttons have to be native, at most 22 points below the top, and level with the
title bar's controls. CI runs it at 80, 100, and 140% zoom.

`app.sh APP` starts a copy of the Mac app from another folder, without a file and with files, and checks the window titles.
