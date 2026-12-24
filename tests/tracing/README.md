# Traces and profiles

`check.py ICEBLOOD S3SIM OTELCOL` runs iceblood with `--profile`, `--profile-output` and the `OTEL_` variables, and reads the spans
back through a real OpenTelemetry Collector. It takes ten seconds and checks that

- each statement gives one tree of spans, with times that fit into each other, in the command line and across the server's processes
- requests in a profile are those that the simulated store counted
- no value of the SQL, credential or query id is in any span, unless `ICEBLOOD_TRACE_SQL=full` asks for the values
- `traceparent`, `tracestate` and the samplers are followed
- answers are the same, and as fast, when the collector is slow, gone, refuses, fails or is busy.

```sh
blood build iceblood.main --release -o iceblood && blood build s3sim_app.main --release -o s3sim
python tests/tracing/check.py ./iceblood ./s3sim ./otelcol
```

`otelcol` is any build of the collector with the `otlp` receiver and the `otlphttp` exporter, such as the
[released one](https://github.com/open-telemetry/opentelemetry-collector-releases/releases). It was run with 0.167.0, built by
`go run go.opentelemetry.io/collector/cmd/builder@v0.167.0`.

`stopped.py ICEBLOOD` needs neither. It stops statements by SIGINT, SIGTERM, Ctrl-C in the shell, a cancel in the server and an error, while they
compute, or read from or write to a store that takes requests and never answers. Each time the profile has to be there within a second (it
takes 5 to 50 ms), marked as incomplete, with the step that ran and the requests without an answer, and traces have to leave.

`overhead.py BEFORE AFTER LAKE QUERIES` compares the CPU and wall time of two builds, and of the second one with traces on, over a directory
of queries. `ROUNDS` (6) says how often. `sink.py` is the stand-in for a collector that both use.
