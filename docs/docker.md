# Let agents build and run containers

The image includes the Docker CLI, Buildx and Compose at the versions pinned in `versions`, but no Docker daemon. It expects a `docker:dind-rootless` sidecar in the same pod and connects through the Unix socket at `/run/docker/docker.sock` (`DOCKER_HOST`). An agent can then use the normal workflow without pushing an intermediate image:

```sh
docker build -t app:test .
docker run --rm app:test
docker compose up -d
```

## Security

Docker-in-Docker requires `privileged`, including the rootless variant. Treat each Sleipnir pod as a trusted development worker, apply CPU, memory, PID and ephemeral-storage limits, and schedule it on a dedicated node pool when repositories are not fully trusted. Rootless dockerd reduces the privileges of nested containers, but it does not remove the outer sidecar's Kubernetes privilege boundary.

Do not mount the Kubernetes node's Docker or containerd socket, and do not expose port 2375.

## Sidecar

Run the sidecar with an explicit Unix-only host. This example pins one Docker release; the CLI in the image works with a daemon of a different version.

```yaml
securityContext:
  fsGroup: 1000
containers:
- name: docker
  image: docker:29.8.1-dind-rootless
  command:
  - dockerd-rootless.sh
  args:
  - --host=unix:///run/user/1000/docker.sock
  securityContext:
    privileged: true
    runAsUser: 1000
    runAsGroup: 1000
  readinessProbe:
    exec:
      command: [docker, --host, unix:///run/user/1000/docker.sock, info]
  volumeMounts:
  - name: docker-socket
    mountPath: /run/user/1000
  - name: docker-data
    mountPath: /home/rootless/.local/share/docker
  - name: workspace
    mountPath: /home/ubuntu/workspaces
volumes:
- name: docker-socket
  emptyDir: {}
- name: docker-data
  emptyDir:
    sizeLimit: 20Gi
```

The explicit `dockerd-rootless.sh` command bypasses the official DinD entrypoint's automatic TCP listener. Do not replace it with the default entrypoint.

## Mounts

Mount the same socket `emptyDir` at `/run/user/1000` in the sidecar and at `/run/docker` in Sleipnir.

Mount the workspace at `SLEIPNIR_WORKSPACE` (default `/home/ubuntu/workspaces`) in both containers too. The daemon resolves bind-mount source paths, so `docker run -v "$PWD:/app" ...` only works when both containers see the same absolute path.

Give the daemon data directory `/home/rootless/.local/share/docker` a size-limited local `emptyDir`. Do not put Docker's graph data on the shared workspace volume. Losing this volume when the pod is replaced is intentional: repositories remain on their own volume, while containers, images and build cache are disposable.

## Rootful sidecar

For a rootful sidecar using `--group=docker`, the image adds `ubuntu` to a `docker` group with GID 2375. The socket's group must match this GID. This membership keeps Docker access working after `s6-setuidgid` or an SSH login rebuilds the user's groups. Kubernetes `supplementalGroups` alone does not survive that switch.
