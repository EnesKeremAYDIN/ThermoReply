FROM ubuntu:22.04@sha256:9abcaffc92a5279fff3a6a41635c0800ea33e528425fb389658806476e7defde
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates build-essential python3 curl bzip2 file \
    libc6-i386 lib32z1 libncurses5 libtinfo5 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /work
