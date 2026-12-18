#!/usr/bin/env python3
"""CLI tool to sync kubeconform CRD JSON schemas from live GKE clusters.

Queries configured Kubernetes clusters via kubectl and generates
kubeconform-compatible JSON schemas for matching CRDs into output_dir.
"""

from __future__ import annotations

import argparse
import copy
import fnmatch
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

from openapi2jsonschema import additional_properties, replace_int_or_string

DEFAULT_CONFIG_FILE = "clusters.yaml"
DEFAULT_OUTPUT_DIR = "api-platform"
DEFAULT_FILENAME_FORMAT = "{kind}-{group}-{version}"


def load_config(path: Path) -> dict[str, Any]:
    """Load YAML configuration from path."""
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Expected a YAML mapping in {path}")
    return data


def matches_crd(
    crd_name: str,
    group: str,
    include_groups: list[str],
    include_crds: list[str],
    exclude_groups: list[str],
) -> bool:
    """Return True if a CRD should be synced based on group/name filter rules."""
    if crd_name in include_crds:
        return True
    if any(fnmatch.fnmatchcase(group, pattern) for pattern in exclude_groups):
        return False
    return any(fnmatch.fnmatchcase(group, pattern) for pattern in include_groups)


def crd_to_schemas(
    crd: dict[str, Any],
    filename_format: str = DEFAULT_FILENAME_FORMAT,
    deny_root_additional_properties: bool = False,
) -> list[tuple[str, dict[str, Any]]]:
    """Convert a single CRD dict into (filename, json_schema) pairs for kubeconform."""
    spec = crd.get("spec") or {}
    group = spec.get("group")
    kind = (spec.get("names") or {}).get("kind")
    if not group or not kind:
        return []

    group_prefix = group.split(".")[0]
    results: list[tuple[str, dict[str, Any]]] = []

    def _convert(raw_schema: dict[str, Any], version_name: str) -> tuple[str, dict[str, Any]]:
        filename = (
            filename_format.format(
                kind=kind,
                group=group_prefix,
                fullgroup=group,
                version=version_name,
            ).lower()
            + ".json"
        )
        schema = copy.deepcopy(raw_schema)
        schema = additional_properties(schema, skip=not deny_root_additional_properties)
        schema = replace_int_or_string(schema)
        return os.path.basename(filename), schema

    versions = spec.get("versions") or []
    legacy_schema = (spec.get("validation") or {}).get("openAPIV3Schema")

    if versions:
        for ver in versions:
            ver_name = ver.get("name")
            if not ver_name:
                continue
            raw_schema = (ver.get("schema") or {}).get("openAPIV3Schema") or legacy_schema
            if raw_schema:
                results.append(_convert(raw_schema, ver_name))
    elif legacy_schema and spec.get("version"):
        results.append(_convert(legacy_schema, spec["version"]))

    return results


def _run_cmd(cmd: list[str], env: dict[str, str] | None = None) -> str:
    proc = subprocess.run(cmd, check=False, capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        stderr = proc.stderr.strip() or proc.stdout.strip()
        raise RuntimeError(f"Command {' '.join(cmd)} failed (exit {proc.returncode}): {stderr}")
    return proc.stdout


def fetch_cluster_crds(
    context: str | None = None,
    kubeconfig: str | None = None,
) -> list[dict[str, Any]]:
    """Query all CRDs from a cluster using kubectl."""
    base_cmd = ["kubectl"]
    if kubeconfig:
        base_cmd.extend(["--kubeconfig", kubeconfig])
    if context:
        base_cmd.extend(["--context", context])

    crds_out = _run_cmd(base_cmd + ["get", "crd", "-o", "json"])
    crds_payload = json.loads(crds_out)
    return crds_payload.get("items") or []


def fetch_gcloud_kubeconfig(
    cluster: str,
    location: str,
    project: str,
    kubeconfig_path: str,
) -> None:
    """Populate a temporary kubeconfig file using gcloud container clusters get-credentials."""
    env = os.environ.copy()
    env["KUBECONFIG"] = kubeconfig_path
    _run_cmd(
        [
            "gcloud",
            "container",
            "clusters",
            "get-credentials",
            cluster,
            "--location",
            location,
            "--project",
            project,
        ],
        env=env,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Sync Kubernetes CRD JSON schemas from live clusters.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(DEFAULT_CONFIG_FILE),
        help=f"Path to clusters YAML config (default: {DEFAULT_CONFIG_FILE})",
    )
    parser.add_argument(
        "--cluster",
        action="append",
        dest="clusters",
        help="Cluster name from config to sync (repeatable; defaults to all configured clusters)",
    )
    parser.add_argument(
        "--context",
        help="Ad-hoc kubectl context to query directly instead of clusters from config",
    )
    parser.add_argument(
        "--use-gcloud",
        action="store_true",
        help="Fetch temporary kubeconfig credentials via `gcloud container clusters get-credentials`",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Directory to write JSON schema files (overrides output_dir in config)",
    )
    parser.add_argument(
        "--filename-format",
        help="Schema filename format without .json (overrides filename_format in config)",
    )
    parser.add_argument(
        "--skip-unreachable",
        action="store_true",
        help="Warn and continue if a cluster cannot be reached (fails only if all clusters fail)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be updated without writing any files",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_config(args.config) if args.config.exists() else {}

    output_dir: Path = args.output_dir or Path(config.get("output_dir", DEFAULT_OUTPUT_DIR))
    filename_format: str = args.filename_format or config.get(
        "filename_format", DEFAULT_FILENAME_FORMAT
    )
    include_groups: list[str] = list(config.get("include_groups") or [])
    include_crds: list[str] = list(config.get("include_crds") or [])
    exclude_groups: list[str] = list(config.get("exclude_groups") or [])
    deny_root_additional = bool(os.getenv("DENY_ROOT_ADDITIONAL_PROPERTIES"))

    targets: dict[str, dict[str, Any]] = {}
    if args.context:
        targets[args.context] = {"context": args.context}
    else:
        configured: dict[str, dict[str, Any]] = config.get("clusters") or {}
        if not configured:
            print(f"Error: no clusters defined in {args.config}", file=sys.stderr)
            return 1
        selected_names = args.clusters or list(configured.keys())
        for name in selected_names:
            if name not in configured:
                print(f"Error: cluster '{name}' not found in {args.config}", file=sys.stderr)
                return 1
            targets[name] = configured[name]

    succeeded_clusters = 0
    schemas_by_filename: dict[str, dict[str, Any]] = {}

    for name, target in targets.items():
        try:
            if args.use_gcloud and not args.context:
                with tempfile.NamedTemporaryFile(prefix="kubeconfig-", delete=True) as tmp:
                    fetch_gcloud_kubeconfig(
                        cluster=target["cluster"],
                        location=target["location"],
                        project=target["project"],
                        kubeconfig_path=tmp.name,
                    )
                    all_crds = fetch_cluster_crds(kubeconfig=tmp.name)
            else:
                all_crds = fetch_cluster_crds(context=target.get("context"))
        except Exception as exc:  # noqa: BLE001
            if args.skip_unreachable:
                print(f"Warning: skipping cluster '{name}': {exc}", file=sys.stderr)
                continue
            print(f"Error querying cluster '{name}': {exc}", file=sys.stderr)
            return 1

        succeeded_clusters += 1
        matched_crds = [
            crd
            for crd in all_crds
            if matches_crd(
                crd_name=(crd.get("metadata") or {}).get("name", ""),
                group=(crd.get("spec") or {}).get("group", ""),
                include_groups=include_groups,
                include_crds=include_crds,
                exclude_groups=exclude_groups,
            )
        ]

        cluster_schema_count = 0
        for crd in matched_crds:
            for filename, schema in crd_to_schemas(
                crd,
                filename_format=filename_format,
                deny_root_additional_properties=deny_root_additional,
            ):
                schemas_by_filename[filename] = schema
                cluster_schema_count += 1

        print(
            f"[{name}] matched_crds={len(matched_crds)}/{len(all_crds)}, "
            f"schemas={cluster_schema_count}"
        )

    if succeeded_clusters == 0:
        print("Error: no clusters were successfully queried", file=sys.stderr)
        return 1

    if args.dry_run:
        print(f"[dry-run] Would write {len(schemas_by_filename)} schema file(s) to {output_dir}")
        return 0

    output_dir.mkdir(parents=True, exist_ok=True)
    for filename in sorted(schemas_by_filename):
        dest = output_dir / filename
        dest.write_text(json.dumps(schemas_by_filename[filename], indent=2) + "\n", encoding="utf-8")

    print(f"Wrote {len(schemas_by_filename)} schema file(s) to {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
