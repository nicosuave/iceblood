# The interactive shell

```sh
python tests/shell/check.py ./iceblood
```

`check.py` runs the shell on a pseudo-terminal and compares the screen that [pyte](https://github.com/selectel/pyte) draws from its
output: line editing, completion, highlighting, wrapping, history, Ctrl-C during queries and while rows are printed, dot commands, and output formats. It also runs
scripts from a pipe. 10 seconds, no Windows (no `pty`). `terminal.py` has the terminal.
Completion from REST catalogs is in `../rest-catalog/attach.py`.
