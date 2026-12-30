FROM --platform=$BUILDPLATFORM debian:trixie-slim AS files
ARG ICEBLOOD_VERSION
ARG ICEBLOOD_SHA256
ADD --checksum=sha256:${ICEBLOOD_SHA256} \
    https://github.com/nicosuave/iceblood/releases/download/v${ICEBLOOD_VERSION}/iceblood-${ICEBLOOD_VERSION}-linux-x86_64.tar.gz /release.tar.gz
RUN mkdir /release && tar -xzf /release.tar.gz -C /release
# As process 1, iceblood ignores SIGTERM.
ADD --checksum=sha256:c5b0666b4cb676901f90dfcb37106783c5fe2077b04590973b885950611b30ee --chmod=755 \
    https://github.com/krallin/tini/releases/download/v0.19.0/tini-static-amd64 /tini

# glibc and CA certificates, no shell
FROM gcr.io/distroless/cc-debian13:nonroot
COPY --from=files /tini /release/iceblood /usr/local/bin/
COPY init.sql /etc/iceblood/init.sql
EXPOSE 8123
ENTRYPOINT ["/usr/local/bin/tini", "--", "/usr/local/bin/iceblood", "serve", "--listen", "0.0.0.0:8123", "--init", "/etc/iceblood/init.sql"]
