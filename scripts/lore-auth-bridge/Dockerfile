FROM ubuntu:26.04 AS build
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential ca-certificates curl \
    && rm -rf /var/lib/apt/lists/* \
    && curl --proto '=https' --tlsv1.2 -fsSLo /tmp/rustup-init.sh https://sh.rustup.rs \
    && sh /tmp/rustup-init.sh -y --profile minimal --default-toolchain 1.99.1 --no-modify-path \
    && rm /tmp/rustup-init.sh
ENV PATH="/root/.cargo/bin:${PATH}"
WORKDIR /src
COPY Cargo.toml Cargo.lock ./
COPY crates/ crates/
COPY third_party/ third_party/
RUN cargo build --locked --release -p lore-auth-server -p lore-authctl

FROM ubuntu:26.04
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /src/target/release/lore-auth-server /usr/local/bin/lore-auth-server
COPY --from=build /src/target/release/lore-authctl /usr/local/bin/lore-authctl
USER 10001:10001
ENTRYPOINT ["/usr/local/bin/lore-auth-server"]
CMD ["--config", "/etc/lore-auth/lore-auth.yaml"]
