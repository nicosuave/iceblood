# The image for lucene.py: a Java runtime and Lucene beside whatever BASE has, which must be glibc Linux with Python, pyarrow and numpy, and
# able to run iceblood, so that one container runs both in turns. docker build --build-arg BASE=... -t iceblood-lucene tests/fts/lucene
ARG BASE=python:3.13-slim-trixie
FROM eclipse-temurin:25-jdk-noble@sha256:4b8048a40721206a8880e8cd3a6a699fb3d94be4afb5c8ff587bbd8b303149a1 AS java
WORKDIR /opt/lucene
ADD --checksum=sha256:13a83b0285b887009bc9f5c02bef91638bf762dc43a74b612cb0cbcc8fe9606c https://repo1.maven.org/maven2/org/apache/lucene/lucene-core/10.6.1/lucene-core-10.6.1.jar lucene-core.jar
COPY Bench.java .
RUN javac -Xlint:-options -cp lucene-core.jar -d classes Bench.java

FROM ${BASE}
COPY --from=java /opt/java/openjdk /opt/java
COPY --from=java /opt/lucene /opt/lucene
ENV PATH=/opt/java/bin:$PATH
