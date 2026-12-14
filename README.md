# kubernetes-schemas

Here we host JSON schemas of the Kubernetes CRDs in Coop's clusters so offline manifest validation (`kubeconform` in `coop-mage`) matches our live GKE clusters.

## Syncing CRD Schemas from Live Clusters (Recommended)

`sync_cluster_schemas.py` queries the clusters configured in `clusters.yaml` via `kubectl` and generates `kubeconform`-compatible JSON schemas into `api-platform/`.

### Prerequisites
- Python 3 + `PyYAML` (`pip install -r requirements.txt`)
- `kubectl` configured with contexts for the target clusters (or `gcloud` when using `--use-gcloud`)

### Usage

```bash
# Sync all clusters defined in clusters.yaml
./sync_cluster_schemas.py

# Sync a single configured cluster
./sync_cluster_schemas.py --cluster management-prod

# Sync an ad-hoc kubectl context
./sync_cluster_schemas.py --context <kubectl-context>

# Fetch temporary kubeconfig credentials via gcloud (useful for CI)
./sync_cluster_schemas.py --use-gcloud

# Preview without writing files
./sync_cluster_schemas.py --dry-run

# Continue if some local kubeconfig contexts are unreachable
./sync_cluster_schemas.py --skip-unreachable
```

### Running Tests

```bash
pytest
# or with stdlib unittest:
python3 -m unittest -v test_sync_cluster_schemas.py
```

## Legacy Manual Script (`fetch-schemas-api-platform.sh`)

To run the legacy URL-based fetcher inside Docker:

```bash
docker build -t python-bats .
docker run -v $(pwd):/src --workdir=/src -it python-bats bash
./fetch-schemas-api-platform.sh <dest>
```
