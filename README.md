# kubernetes-schemas (Deprecated)

> [!WARNING]
> **This repository is deprecated.**
>
> **[`coopnorge/k8s-schemas`](https://github.com/coopnorge/k8s-schemas)** (internal) is the new default repository for Coop Kubernetes CRD schemas, `.pallet` schemas, and Helm cluster capabilities used by `coopnorge/mage`.
>
> Please do not add new schemas here. This public repository is kept frozen only for legacy consumers (such as `coopnorge/github-workflow-kubernetes-validation`) until they migrate to `coopnorge/mage` and `coopnorge/k8s-schemas`.

---

## Legacy Usage

Here we hosted schemas of the APIs in our Kubernetes clusters for validating manifests.

To update schemas in the legacy setup, check if the schemas are defined in `fetch-schemas-api-platform.sh`.
Then build the Docker image:

```bash
docker build -t python-bats .
```

Then run:

```bash
docker run -v $(pwd):/src --workdir=/src -it python-bats bash
```

In the container, run:

```bash
./fetch-schemas-api-platform.sh <dest>
```
