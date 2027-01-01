# Notebook engine and window

`check.py ICEBLOOD` starts `iceblood notebook --engine` and talks to it as the window does (messages in
`pkg/notebook/wire.blood`): results, errors with their place in the cell, rows and arrangements of results that the engine
keeps, the sidebar's names, completion, cancellation, and the engine's end when its window goes away. It opens no window and needs nothing
but Python; `ipc.py` reads the Arrow streams. `tests/quick.sh` runs it.

`launch.sh DIR` opens the window of the build in `DIR` and fails if it closes. On macOS it also measures a screenshot
with `buttons.py`: the window's own buttons have to be native, at most 22 points below the top, and level with the
title bar's controls. CI runs it at 80, 100, and 140% zoom.

`saves.py DIR` edits notebooks in the window by keys and checks the files: how often typing is saved, new notebooks, changes by
other programs, a window that is killed while it saves, and the versions that are kept. CI runs it on macOS.

`page.py DIR` opens the browser's version, which `apps/notebook/web/build.sh DIR` makes, in Chromium: a notebook runs, cells
further down wait until they are in view, the end of a long result is fetched, *Stop* works, and the sidebar opens over the page of a narrow
window, with and without JavaScript Promise Integration. It also checks IME input, accessible actions and reads from two
retained results after spilling to the session's memory volume. CI doesn't run it, as it doesn't build the modules.

`player.py DIR` opens the same build as X plays it in a post: in nested frames of another site with X's sandbox and sizes (516 and 564
points wide, measured on x.com), and at a phone's size. The first chart has to be whole in the frame, and the page around it keeps the
keyboard and gets the wheel at the notebook's end. `cards.py DIR` takes the pictures that X shows before, `card.png` beside each page; run
it before a deploy.

`app.sh APP` starts a copy of the Mac app from another folder, without a file and with files, and checks the window titles.
