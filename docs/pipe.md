# Pipe protocol

`iceblood pipe` is a session over standard input and output, for language bindings that run the engine as a subprocess. The [Python](python.md) and [Node.js](node.md) packages use it. To query from other machines, or from several clients, use the [HTTP server](server.md).

It takes the [catalog and execution options](cli.md#catalog-and-output-options) of the CLI. The session keeps attached catalogs, secrets, `USE`, settings, temporary tables, and an open transaction. It ends when standard input is closed: a running statement is cancelled and an open transaction is rolled back.

## Frames

Both directions consist of frames: a length in 8 bytes, little-endian, and that many bytes.

| Direction | Frames |
|---|---|
| Engine, once at startup | `{"protocol":1,"version":"iceblood 0.1.0 (15bc42b0)"}`, with `error` if the startup file or a credential fails; the engine then exits |
| Client, request | `{"id":1,"sql":"SELECT ...","stop":0}`, then the parameters: an [Arrow IPC stream of one row](protocol.md#parameters), or an empty frame |
| Client, cancel | `{"id":0,"sql":"","stop":1}` cancels request `1`, then an empty frame. Ignored if the request is over |
| Engine, reply | A head: `{"transaction":false,"rows":2,"types":["INTEGER"]}`. `types` are SQL types, and absent if the statement has no result. A failed request has `error` instead, and no more frames |
| Engine, result | After a head with `types`: the Arrow IPC schema message, each record batch message, an empty frame, and `{"done":true}`, with `error` if the rows before it are incomplete |

- **Requests**: Ids are positive and increasing. Requests are answered in order, one at a time.
- **Input limits**: A request including both frame headers can be at most 256 MiB. Up to 4,096 requests and 256 MiB can wait behind the running request. A cancel takes no place in that queue. Exceeding a limit ends the session with exit code 1 and a diagnostic on standard error.
- **Scripts**: The SQL can have several statements separated by semicolons. The reply is that of the last one, which also takes the parameters. The first error ends the script.
- **Record batches**: Up to 65,536 rows, uncompressed, without dictionaries. Types are [those of the server](protocol.md#types).
- **Memory**: Rows go out while the client reads. A result that exceeds `--memory` is read back from the spill directory in pieces.
- **Errors**: `{"message":"there is no column nope","sqlstate":"42000","line":1,"column":8}`, with the [codes of the server](protocol.md#errors).

Start the engine in a process group of its own, or Ctrl-C in a terminal ends it together with the client's query.
