# Notebook engine

`check.py ICEBLOOD` starts `iceblood notebook --engine` and talks to it as the window does (messages in
`pkg/notebook/wire.blood`): results, errors with their place in the cell, the row limit, the sidebar's names,
completion, cancellation, and the engine's end when its window goes away. It opens no window and needs nothing
but Python. `tests/quick.sh` runs it.
