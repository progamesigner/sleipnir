ARG COMPOSER_VERSION=latest
ARG UBUNTU_VERSION=latest
ARG UV_VERSION=latest

FROM ubuntu:${UBUNTU_VERSION} AS devcontainers

ARG DEVCONTAINERS_REF=main

RUN apt-get update \
 && apt-get install --no-install-recommends --yes ca-certificates git \
 && rm -rf /var/lib/apt/lists/*

RUN git init --quiet /tmp/devcontainers \
 && git -C /tmp/devcontainers fetch --quiet --depth=1 https://github.com/progamesigner/devcontainers.git "${DEVCONTAINERS_REF}" \
 && git -C /tmp/devcontainers checkout --quiet FETCH_HEAD

FROM ubuntu:${UBUNTU_VERSION} AS fetcher

RUN apt-get update \
 && apt-get install --no-install-recommends --yes ca-certificates curl tar unzip xz-utils \
 && rm -rf /var/lib/apt/lists/*

FROM ubuntu:${UBUNTU_VERSION} AS installer

RUN apt-get update \
 && apt-get install --no-install-recommends --yes ca-certificates curl gnupg jq tar unzip xz-utils \
 && rm -rf /var/lib/apt/lists/*

FROM fetcher AS s6

ARG TARGETARCH

ARG S6_OVERLAY_VERSION=none

RUN case "${TARGETARCH}" in \
        amd64) S6_ARCH=x86_64 ;; \
        arm64) S6_ARCH=aarch64 ;; \
        *) echo "unsupported architecture: ${TARGETARCH}" >&2 ; exit 1 ;; \
    esac \
 && mkdir -p /opt/s6 \
 && curl -fsSL -o /tmp/s6-noarch.tar.xz https://github.com/just-containers/s6-overlay/releases/download/v${S6_OVERLAY_VERSION}/s6-overlay-noarch.tar.xz \
 && curl -fsSL -o /tmp/s6-arch.tar.xz https://github.com/just-containers/s6-overlay/releases/download/v${S6_OVERLAY_VERSION}/s6-overlay-${S6_ARCH}.tar.xz \
 && tar -C /opt/s6 -Jxpf /tmp/s6-noarch.tar.xz \
 && tar -C /opt/s6 -Jxpf /tmp/s6-arch.tar.xz \
 && rm -f /tmp/s6-noarch.tar.xz /tmp/s6-arch.tar.xz

FROM fetcher AS lofn

ARG TARGETARCH

ARG LOFN_VERSION=none

RUN case "${TARGETARCH}" in \
        amd64|arm64) ;; \
        *) echo "unsupported architecture: ${TARGETARCH}" >&2 ; exit 1 ;; \
    esac \
 && cd /tmp \
 && curl -fsSL -o SHA256SUMS https://github.com/progamesigner/lofn/releases/download/v${LOFN_VERSION}/SHA256SUMS \
 && curl -fsSL -o lofn_v${LOFN_VERSION}_linux_${TARGETARCH} https://github.com/progamesigner/lofn/releases/download/v${LOFN_VERSION}/lofn_v${LOFN_VERSION}_linux_${TARGETARCH} \
 && grep "  lofn_v${LOFN_VERSION}_linux_${TARGETARCH}\$" SHA256SUMS | sha256sum --check --strict - \
 && install -D -m 0755 lofn_v${LOFN_VERSION}_linux_${TARGETARCH} /usr/local/bin/lofn \
 && /usr/local/bin/lofn version \
 && rm -f SHA256SUMS lofn_v${LOFN_VERSION}_linux_${TARGETARCH}

FROM fetcher AS skirnir

ARG TARGETARCH

ARG SKIRNIR_VERSION=none

RUN case "${TARGETARCH}" in \
        amd64|arm64) ;; \
        *) echo "unsupported architecture: ${TARGETARCH}" >&2 ; exit 1 ;; \
    esac \
 && cd /tmp \
 && curl -fsSL -o SHA256SUMS https://github.com/progamesigner/skirnir/releases/download/v${SKIRNIR_VERSION}/SHA256SUMS \
 && curl -fsSL -o skirnir_v${SKIRNIR_VERSION}_linux_${TARGETARCH} https://github.com/progamesigner/skirnir/releases/download/v${SKIRNIR_VERSION}/skirnir_v${SKIRNIR_VERSION}_linux_${TARGETARCH} \
 && grep "  skirnir_v${SKIRNIR_VERSION}_linux_${TARGETARCH}\$" SHA256SUMS | sha256sum --check --strict - \
 && install -D -m 0755 skirnir_v${SKIRNIR_VERSION}_linux_${TARGETARCH} /usr/local/bin/skirnir \
 && /usr/local/bin/skirnir version \
 && rm -f SHA256SUMS skirnir_v${SKIRNIR_VERSION}_linux_${TARGETARCH}

FROM fetcher AS syn

ARG TARGETARCH

ARG SYN_VERSION=none

RUN case "${TARGETARCH}" in \
        amd64|arm64) ;; \
        *) echo "unsupported architecture: ${TARGETARCH}" >&2 ; exit 1 ;; \
    esac \
 && cd /tmp \
 && curl -fsSL -o SHA256SUMS https://github.com/progamesigner/syn/releases/download/v${SYN_VERSION}/SHA256SUMS \
 && curl -fsSL -o syn_v${SYN_VERSION}_linux_${TARGETARCH} https://github.com/progamesigner/syn/releases/download/v${SYN_VERSION}/syn_v${SYN_VERSION}_linux_${TARGETARCH} \
 && grep "  syn_v${SYN_VERSION}_linux_${TARGETARCH}\$" SHA256SUMS | sha256sum --check --strict - \
 && install -D -m 0755 syn_v${SYN_VERSION}_linux_${TARGETARCH} /usr/local/bin/syn \
 && /usr/local/bin/syn version \
 && rm -f SHA256SUMS syn_v${SYN_VERSION}_linux_${TARGETARCH}

FROM fetcher AS supercronic

ARG TARGETARCH

ARG SUPERCRONIC_VERSION=none

RUN curl -fsSL -o /tmp/supercronic https://github.com/aptible/supercronic/releases/download/v${SUPERCRONIC_VERSION}/supercronic-linux-${TARGETARCH} \
 && install -m 0755 /tmp/supercronic /supercronic \
 && rm -f /tmp/supercronic

FROM fetcher AS osewa

ARG TARGETARCH

ARG OSEWA_VERSION=none

RUN case "${TARGETARCH}" in \
        amd64|arm64) ;; \
        *) echo "unsupported architecture: ${TARGETARCH}" >&2 ; exit 1 ;; \
    esac \
 && cd /tmp \
 && curl -fsSL -o SHA256SUMS https://github.com/rjyo/osewa/releases/download/v${OSEWA_VERSION}/SHA256SUMS \
 && curl -fsSL -o osewa-linux-${TARGETARCH}.gz https://github.com/rjyo/osewa/releases/download/v${OSEWA_VERSION}/osewa-linux-${TARGETARCH}.gz \
 && grep "  osewa-linux-${TARGETARCH}.gz\$" SHA256SUMS | sha256sum --check --strict - \
 && gzip -dc osewa-linux-${TARGETARCH}.gz > osewa \
 && install -D -m 0755 osewa /usr/local/bin/osewa \
 && rm -f SHA256SUMS osewa-linux-${TARGETARCH}.gz osewa

FROM fetcher AS tailscale

ARG TARGETARCH

ARG TAILSCALE_VERSION=none

RUN mkdir -p /opt/tailscale/usr/local/bin \
 && curl -fsSL -o /tmp/tailscale.tgz https://pkgs.tailscale.com/stable/tailscale_${TAILSCALE_VERSION}_${TARGETARCH}.tgz \
 && tar -C /tmp -xzf /tmp/tailscale.tgz --strip-components=1 tailscale_${TAILSCALE_VERSION}_${TARGETARCH}/tailscale tailscale_${TAILSCALE_VERSION}_${TARGETARCH}/tailscaled \
 && install -m 0755 /tmp/tailscale /tmp/tailscaled /opt/tailscale/usr/local/bin/ \
 && rm -f /tmp/tailscale.tgz /tmp/tailscale /tmp/tailscaled

FROM fetcher AS vscode

ARG VSCODE_COMMIT=latest
ARG TARGETARCH

RUN case "${TARGETARCH}" in \
        amd64) CODE_ARCH=x64 ;; \
        arm64) CODE_ARCH=arm64 ;; \
    esac \
 && mkdir -p /opt/vscode/usr/local/bin \
 && case "${VSCODE_COMMIT}" in \
        latest) CODE_RELEASE=latest ;; \
        *) CODE_RELEASE=commit:${VSCODE_COMMIT} ;; \
    esac \
 && curl -fsSL -o /tmp/code.tgz https://update.code.visualstudio.com/${CODE_RELEASE}/cli-linux-${CODE_ARCH}/stable \
 && tar -C /opt/vscode/usr/local/bin -xzf /tmp/code.tgz \
 && rm -f /tmp/code.tgz

FROM installer AS devtools

ARG DEVTOOLS_COSIGN_VERSION=latest
ARG DEVTOOLS_CLOUDFLARED_VERSION=none
ARG DEVTOOLS_TAILSCALE_VERSION=none

COPY --from=devcontainers /tmp/devcontainers/features/devtools /tmp/devcontainers/features/devtools

RUN CLOUDFLARED="${DEVTOOLS_CLOUDFLARED_VERSION}" COSIGN="${DEVTOOLS_COSIGN_VERSION}" TAILSCALE="${DEVTOOLS_TAILSCALE_VERSION}" bash /tmp/devcontainers/features/devtools/install.sh

FROM installer AS github-cli

ARG GITHUB_CLI_VERSION=latest

COPY --from=devcontainers /tmp/devcontainers/features/github-cli /tmp/devcontainers/features/github-cli

RUN VERSION="${GITHUB_CLI_VERSION}" bash /tmp/devcontainers/features/github-cli/install.sh

FROM installer AS kubectl

ARG KUBECTL_VERSION=latest

COPY --from=devcontainers /tmp/devcontainers/features/kubernetes /tmp/devcontainers/features/kubernetes

RUN KUBECTL="${KUBECTL_VERSION}" KUSTOMIZE=none HELM=none bash /tmp/devcontainers/features/kubernetes/install.sh

FROM installer AS k9s

ARG K9S_VERSION=latest

COPY --from=devcontainers /tmp/devcontainers/features/k9s /tmp/devcontainers/features/k9s

RUN VERSION="${K9S_VERSION}" bash /tmp/devcontainers/features/k9s/install.sh

FROM installer AS herdr

ARG HERDR_VERSION=latest

COPY --from=devcontainers /tmp/devcontainers/features/herdr /tmp/devcontainers/features/herdr

RUN --mount=type=secret,id=github_token \
    GITHUB_TOKEN="$(cat /run/secrets/github_token 2>/dev/null || true)" \
    VERSION="${HERDR_VERSION}" BRIDGE=false bash /tmp/devcontainers/features/herdr/install.sh

FROM installer AS herdr-core

ARG TARGETARCH

ARG HERDR_CORE_VERSION=none

RUN case "${TARGETARCH}" in \
        amd64) HC_TARGET=linux-x86_64 ;; \
        arm64) HC_TARGET=linux-aarch64 ;; \
        *) echo "unsupported architecture: ${TARGETARCH}" >&2 ; exit 1 ;; \
    esac \
 && curl -fsSL -o /tmp/manifest.json https://releases.herdr.dev/core/${HERDR_CORE_VERSION}/manifest.json \
 && HC_URL="$(jq -er --arg target "${HC_TARGET}" '.targets[$target].url' /tmp/manifest.json)" \
 && HC_SHA256="$(jq -er --arg target "${HC_TARGET}" '.targets[$target].sha256' /tmp/manifest.json)" \
 && curl -fsSL -o /tmp/herdr-core.tar.gz "${HC_URL}" \
 && echo "${HC_SHA256}  /tmp/herdr-core.tar.gz" | sha256sum --check --strict - \
 && tar -C /tmp -xzf /tmp/herdr-core.tar.gz herdr-core \
 && install -D -m 0755 /tmp/herdr-core /usr/local/bin/herdr-core \
 && /usr/local/bin/herdr-core --version \
 && rm -f /tmp/manifest.json /tmp/herdr-core.tar.gz /tmp/herdr-core

FROM fetcher AS rex

ARG REX_VERSION=none

# Rex's release API serves only the latest archive; its signed apt repository serves a pinned one
RUN install -d -m 0755 /etc/apt/keyrings \
 && curl -fsSL -o /etc/apt/keyrings/rex-archive-keyring.gpg https://pkgs.superlogical.com/rex/keys/rex-archive-keyring.gpg \
 && install -d /tmp/rex-apt \
 && printf '%s\n' \
        'Types: deb' \
        'URIs: https://pkgs.superlogical.com/rex/apt' \
        'Suites: stable' \
        'Components: main' \
        'Signed-By: /etc/apt/keyrings/rex-archive-keyring.gpg' \
        > /tmp/rex-apt/rex.sources \
 && apt-get update -o Dir::Etc::SourceList=/dev/null -o Dir::Etc::SourceParts=/tmp/rex-apt \
 && cd /tmp \
 && apt-get download -o Dir::Etc::SourceList=/dev/null -o Dir::Etc::SourceParts=/tmp/rex-apt rex=${REX_VERSION} \
 && dpkg-deb -x /tmp/rex_${REX_VERSION}_*.deb /opt/rex \
 && /opt/rex/usr/bin/rex version \
 && rm -rf /tmp/rex_*.deb /tmp/rex-apt /var/lib/apt/lists/*

FROM installer AS moshi

ARG MOSHI_VERSION=latest

COPY --from=devcontainers /tmp/devcontainers/features/moshi /tmp/devcontainers/features/moshi

RUN VERSION="${MOSHI_VERSION}" BRIDGE=false CLIPBOARD=false bash /tmp/devcontainers/features/moshi/install.sh

FROM composer/composer:${COMPOSER_VERSION}-bin AS composer

FROM installer AS docker-cli

ARG DOCKER_VERSION=latest
ARG DOCKER_BUILDX_VERSION=latest
ARG DOCKER_COMPOSE_VERSION=latest

ENV _REMOTE_USER=ubuntu

COPY --from=devcontainers /tmp/devcontainers/features/docker /tmp/devcontainers/features/docker

RUN VERSION="${DOCKER_VERSION}" \
    BUILDX="${DOCKER_BUILDX_VERSION}" \
    COMPOSE="${DOCKER_COMPOSE_VERSION}" \
    SOCKETUSER=root \
    bash /tmp/devcontainers/features/docker/install.sh

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM installer AS lang-bun

ARG BUN_VERSION=latest

ENV _REMOTE_USER=ubuntu
ENV _REMOTE_USER_HOME=/home/ubuntu

COPY --from=devcontainers /tmp/devcontainers/features/bun /tmp/devcontainers/features/bun

RUN VERSION="${BUN_VERSION}" bash /tmp/devcontainers/features/bun/install.sh

FROM installer AS lang-deno

ARG DENO_VERSION=latest

ENV _REMOTE_USER=ubuntu
ENV _REMOTE_USER_HOME=/home/ubuntu

COPY --from=devcontainers /tmp/devcontainers/features/deno /tmp/devcontainers/features/deno

RUN VERSION="${DENO_VERSION}" bash /tmp/devcontainers/features/deno/install.sh

FROM installer AS lang-go

ARG GO_VERSION=none

ENV _REMOTE_USER=ubuntu
ENV _REMOTE_USER_HOME=/home/ubuntu

COPY --from=devcontainers /tmp/devcontainers/features/go /tmp/devcontainers/features/go

RUN sed -i \
        -e 's#tar -xz -f /tmp/go.tar.gz -C ${GOROOT} --strip-components=1#tar -xz -f /tmp/go.tar.gz -C ${GOROOT} --strip-components=1 --exclude="go/test/*" --exclude="go/test"#' \
        /tmp/devcontainers/features/go/install.sh \
 && VERSION="${GO_VERSION}" bash /tmp/devcontainers/features/go/install.sh

FROM installer AS lang-node

ARG NODE_VERSION=none

ENV _REMOTE_USER=ubuntu
ENV _REMOTE_USER_HOME=/home/ubuntu

COPY --from=devcontainers /tmp/devcontainers/features/node /tmp/devcontainers/features/node

RUN VERSION="${NODE_VERSION}" bash /tmp/devcontainers/features/node/install.sh

FROM installer AS lang-php

ARG PHP_VERSION=none

ENV _REMOTE_USER=ubuntu
ENV _REMOTE_USER_HOME=/home/ubuntu

COPY --from=devcontainers /tmp/devcontainers/features/php /tmp/devcontainers/features/php

RUN sed -i \
        -e '/--disable-phar/d' \
        -e 's/docker-php-ext-install gd phar/docker-php-ext-install gd/' \
        -e 's/docker-php-ext-enable opcache sodium/docker-php-ext-enable sodium/' \
        /tmp/devcontainers/features/php/install.sh \
 && VERSION="${PHP_VERSION}" bash /tmp/devcontainers/features/php/install.sh

FROM installer AS lang-python

ARG PYTHON_VERSION=none

ENV _REMOTE_USER=ubuntu
ENV _REMOTE_USER_HOME=/home/ubuntu

COPY --from=devcontainers /tmp/devcontainers/features/python /tmp/devcontainers/features/python

RUN sed -i \
        -e '/tar -xJ -f \/tmp\/python.tar.xz -C \/usr\/src\/python --strip-components=1/a\    rm -rf /usr/src/python/Lib/test /usr/src/python/Lib/idlelib/idle_test' \
        /tmp/devcontainers/features/python/install.sh \
 && VERSION="${PYTHON_VERSION}" bash /tmp/devcontainers/features/python/install.sh

FROM installer AS lang-rust

ARG RUST_VERSION=none

ENV _REMOTE_USER=ubuntu
ENV _REMOTE_USER_HOME=/home/ubuntu

COPY --from=devcontainers /tmp/devcontainers/features/rust /tmp/devcontainers/features/rust

RUN sed -i \
        -e 's#RUST_COMPONENTS=\$(cat /tmp/rust/components)#RUST_COMPONENTS=$(grep -vE "^rust-docs(-json-preview)?$|^llvm-tools-preview$" /tmp/rust/components)#' \
        /tmp/devcontainers/features/rust/install.sh \
 && VERSION="${RUST_VERSION}" bash /tmp/devcontainers/features/rust/install.sh

FROM installer AS agent-antigravity-cli

ARG ANTIGRAVITY_CLI_VERSION=latest
# Changes every build so the final stage cannot reuse an old copy of a latest install.
ARG AGENT_BUILD_ID

COPY --from=devcontainers /tmp/devcontainers/features/antigravity-cli /tmp/devcontainers/features/antigravity-cli

RUN VERSION="${ANTIGRAVITY_CLI_VERSION}" bash /tmp/devcontainers/features/antigravity-cli/install.sh

FROM installer AS agent-copilot

ARG COPILOT_VERSION=latest
ARG AGENT_BUILD_ID

COPY --from=devcontainers /tmp/devcontainers/features/copilot-cli /tmp/devcontainers/features/copilot-cli

RUN VERSION="${COPILOT_VERSION}" bash /tmp/devcontainers/features/copilot-cli/install.sh

FROM installer AS agent-opencode

ARG OPENCODE_VERSION=latest
ARG AGENT_BUILD_ID

COPY --from=devcontainers /tmp/devcontainers/features/opencode /tmp/devcontainers/features/opencode

RUN VERSION="${OPENCODE_VERSION}" bash /tmp/devcontainers/features/opencode/install.sh

FROM installer AS agent-claude-code

ARG CLAUDE_CODE_VERSION=latest
ARG AGENT_BUILD_ID

ENV _REMOTE_USER=ubuntu
ENV _REMOTE_USER_HOME=/home/ubuntu

COPY --from=lang-node /usr/local/ /usr/local/
COPY --from=devcontainers /tmp/devcontainers/features/claude-code /tmp/devcontainers/features/claude-code

RUN VERSION="${CLAUDE_CODE_VERSION}" bash /tmp/devcontainers/features/claude-code/install.sh

FROM installer AS agent-codex

ARG CODEX_VERSION=latest
ARG AGENT_BUILD_ID

ENV _REMOTE_USER=ubuntu
ENV _REMOTE_USER_HOME=/home/ubuntu

COPY --from=lang-node /usr/local/ /usr/local/
COPY --from=devcontainers /tmp/devcontainers/features/codex /tmp/devcontainers/features/codex

RUN VERSION="${CODEX_VERSION}" bash /tmp/devcontainers/features/codex/install.sh

FROM devtools AS public

ENV DEBIAN_FRONTEND=noninteractive

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN apt-get update \
 && apt-get install --no-install-recommends --yes \
        bubblewrap \
        build-essential \
        ca-certificates \
        curl \
        git \
        gnupg \
        iproute2 \
        iptables \
        jq \
        less \
        libargon2-1 \
        libpng16-16t64 \
        libsodium23 \
        libxml2-16 \
        locales \
        mosh \
        openssh-client \
        procps \
        python3 \
        ripgrep \
        slirp4netns \
        sudo \
        tar \
        unzip \
        vim \
        wget \
        xz-utils \
        zip \
        zsh \
 && rm -rf /var/lib/apt/lists/*

COPY --from=s6 /opt/s6/ /
COPY --from=tailscale /opt/tailscale/ /
COPY --from=composer /composer /usr/local/bin/composer
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker-cli /usr/local/libexec/docker/cli-plugins/ /usr/local/libexec/docker/cli-plugins/
COPY --from=github-cli /usr/local/bin/gh /usr/local/bin/gh
COPY --from=kubectl /usr/local/bin/kubectl /usr/local/bin/kubectl
COPY --from=k9s /usr/local/bin/k9s /usr/local/bin/k9s
COPY --from=herdr /usr/local/bin/herdr /usr/local/bin/herdr
COPY --from=herdr-core /usr/local/bin/herdr-core /usr/local/bin/herdr-core
COPY --from=osewa /usr/local/bin/osewa /usr/local/bin/osewa
COPY --from=lofn /usr/local/bin/lofn /usr/local/bin/lofn
COPY --from=skirnir /usr/local/bin/skirnir /usr/local/bin/skirnir
COPY --from=syn /usr/local/bin/syn /usr/local/bin/syn
COPY --from=supercronic /supercronic /usr/local/bin/supercronic
COPY --from=uv /uv /uvx /usr/local/bin/
COPY --from=lang-bun /usr/local/bin/bun /usr/local/bin/bun
COPY --from=lang-deno /usr/local/bin/deno /usr/local/bin/deno
COPY --from=lang-go /usr/local/go /usr/local/go
COPY --from=lang-go /opt/go /opt/go
COPY --from=lang-node /usr/local/ /usr/local/
COPY --from=lang-php /usr/local/ /usr/local/
COPY --from=lang-python /usr/local/ /usr/local/
COPY --from=lang-rust /usr/local/ /usr/local/
COPY --from=agent-codex /usr/local/share/codex /usr/local/share/codex
COPY --from=agent-copilot /usr/local/share/copilot-cli /usr/local/share/copilot-cli
COPY --from=agent-opencode /usr/local/share/opencode /usr/local/share/opencode

RUN set -eu ; \
    for directory in codex copilot-cli opencode ; do \
        chown -R ubuntu:ubuntu /usr/local/share/${directory} ; \
    done \
 && ln -s herdr-core /usr/local/bin/hc \
 && for binary in herdr herdr-core osewa tailscale tailscaled uv uvx ; do \
        if [ -e /usr/local/bin/${binary} ] ; then chown ubuntu:ubuntu /usr/local/bin/${binary} ; fi ; \
    done \
 && install -d -o ubuntu -g ubuntu -m 0755 /usr/local/agent-cli /usr/local/agent-cli/bin /usr/local/npm /usr/local/npm/bin /usr/local/npm/lib /usr/local/uv /usr/local/uv/bin /usr/local/uv/tools ; \
    export PATH=/usr/local/go/bin:/opt/go/bin:/usr/local/bin:/usr/local/agent-cli/bin:/usr/local/npm/bin:/usr/local/uv/bin:/usr/local/share/antigravity-cli/bin:/usr/local/share/claude-code/bin:/usr/local/share/codex/bin:/usr/local/share/copilot-cli/bin:/usr/local/share/opencode/bin:${PATH} ; \
    missing="" ; \
    for binary in bun cc codex composer copilot cargo deno docker gh go hc herdr herdr-core k9s kubectl make node npm opencode osewa php python3 rustc sudo tailscale tailscaled uv uvx ; do \
        command -v "${binary}" > /dev/null 2>&1 || missing="${missing} ${binary}" ; \
    done ; \
    if [ -n "${missing}" ] ; then echo "missing binaries:${missing}" >&2 ; exit 1 ; fi ; \
    docker buildx version > /dev/null ; \
    docker compose version > /dev/null ; \
    echo "all expected binaries present" \
 && printf 'ubuntu ALL=(ALL) NOPASSWD:ALL\n' > /etc/sudoers.d/ubuntu \
 && chmod 0440 /etc/sudoers.d/ubuntu \
 && visudo --check --quiet --file /etc/sudoers.d/ubuntu \
 && mkdir -p /home/ubuntu/workspaces /var/lib/tailscale /run/tailscale \
 && chown ubuntu:ubuntu /home/ubuntu/workspaces /var/lib/tailscale /run/tailscale \
 && groupadd --gid 2375 docker \
 && usermod --append --groups docker --shell /usr/bin/zsh ubuntu

COPY rootfs/ /

ENV HOME=/home/ubuntu
ENV LANG=C.utf8
ENV LC_ALL=C.utf8
ENV PATH=/home/ubuntu/.local/bin:/usr/local/go/bin:/opt/go/bin:/usr/local/bin:/usr/local/agent-cli/bin:/usr/local/npm/bin:/usr/local/uv/bin:/usr/local/share/antigravity-cli/bin:/usr/local/share/claude-code/bin:/usr/local/share/codex/bin:/usr/local/share/copilot-cli/bin:/usr/local/share/opencode/bin:/command:/usr/bin:/bin:/usr/sbin:/sbin
ENV SHELL=/usr/bin/zsh

# Tailscale SSH skips the image ENV and the pod env; give its zsh sessions the same locale, PATH and pod env as s6
RUN printf '%s\n' \
        '' \
        '# Sleipnir: the image environment for SSH sessions' \
        "export LANG=\"\${LANG:-${LANG}}\" LC_ALL=\"\${LC_ALL:-${LC_ALL}}\"" \
        "[[ -n \$SSH_CONNECTION && :\$PATH: != *:/command:* ]] && export PATH=\"${PATH}\"" \
        '# Sleipnir: the pod environment s6 saved at boot, for variables the SSH session lacks' \
        'if [[ -n $SSH_CONNECTION && -d /run/s6/basedir/env ]]; then' \
        '    for _sleipnir_f in /run/s6/basedir/env/*(N.r); do' \
        '        _sleipnir_n=${_sleipnir_f:t}' \
        '        case $_sleipnir_n in PWD|HOME|SHELL|PATH|S6_KEEP_ENV|TS_AUTHKEY) continue ;; esac' \
        '        [[ -n ${(P)_sleipnir_n+x} ]] || export "$_sleipnir_n=$(<$_sleipnir_f)"' \
        '    done' \
        '    unset _sleipnir_f _sleipnir_n' \
        'fi' \
        >> /etc/zsh/zshenv

ENV CARGO_HOME=/usr/local/cargo
ENV DOCKER_HOST=unix:///run/docker/docker.sock
ENV GOPATH=/opt/go
ENV GOROOT=/usr/local/go

ENV NPM_CONFIG_PREFIX=/usr/local/npm
ENV S6_KEEP_ENV=1
ENV SLEIPNIR_WORKSPACE=/home/ubuntu/workspaces
ENV TS_STATE_DIR=/var/lib/tailscale
ENV UV_TOOL_BIN_DIR=/usr/local/uv/bin
ENV UV_TOOL_DIR=/usr/local/uv/tools

ENV SLEIPNIR_ENABLE_CODE_TUNNEL=0
ENV SLEIPNIR_ENABLE_DOTFILES=0
ENV SLEIPNIR_ENABLE_HERDR=1
ENV SLEIPNIR_ENABLE_HERDR_CORE=1
ENV SLEIPNIR_ENABLE_HERMOD=0
ENV SLEIPNIR_ENABLE_MOSHI=0
ENV SLEIPNIR_ENABLE_OSEWA=1
ENV SLEIPNIR_ENABLE_RC_AGY=0
ENV SLEIPNIR_ENABLE_RC_CLAUDE=0
ENV SLEIPNIR_ENABLE_RC_CODEX=0
ENV SLEIPNIR_ENABLE_REX=0
ENV SLEIPNIR_ENABLE_SCHEDULER=0
ENV SLEIPNIR_ENABLE_SKIRNIR=0
ENV SLEIPNIR_ENABLE_TAILSCALE=0

ENV SLEIPNIR_SCHEDULER_CRONTAB=/etc/sleipnir/scheduler/crontab
ENV SLEIPNIR_SCHEDULER_WORKDIR=/home/ubuntu

ENV SLEIPNIR_SKIRNIR_CONFIG=/etc/skirnir/config.yaml

ENV SLEIPNIR_TAILSCALE_TUN=tailscale0

EXPOSE 24544
EXPOSE 7322/tcp 7322/udp

ENTRYPOINT ["/init"]

FROM public AS proprietary

COPY --from=vscode /opt/vscode/ /
COPY --from=moshi /usr/local/bin/moshi-hook /usr/local/bin/moshi-hook
COPY --from=rex /opt/rex/usr/bin/ /usr/bin/
COPY --from=rex /opt/rex/usr/share/terminfo/ /usr/share/terminfo/
COPY --from=rex /opt/rex/etc/ssh/ssh_config.d/50-rex.conf /etc/ssh/ssh_config.d/50-rex.conf
COPY --from=agent-antigravity-cli /usr/local/share/antigravity-cli /usr/local/share/antigravity-cli
COPY --from=agent-claude-code /usr/local/share/claude-code /usr/local/share/claude-code

RUN chown -R ubuntu:ubuntu /usr/local/share/antigravity-cli /usr/local/share/claude-code \
 && chown ubuntu:ubuntu /usr/local/bin/code /usr/local/bin/moshi-hook

ENV SLEIPNIR_ENABLE_MOSHI=1
