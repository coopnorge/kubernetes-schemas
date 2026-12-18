#!/usr/bin/env python3
"""Unit tests for sync_cluster_schemas.py (compatible with both pytest and unittest)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sync_cluster_schemas as scs


def _sample_crd(
    name: str,
    group: str,
    kind: str,
    versions: list[tuple[str, bool, dict | None]],
) -> dict:
    return {
        "apiVersion": "apiextensions.k8s.io/v1",
        "kind": "CustomResourceDefinition",
        "metadata": {"name": name},
        "spec": {
            "group": group,
            "names": {"kind": kind},
            "versions": [
                {
                    "name": vname,
                    "served": served,
                    **({"schema": {"openAPIV3Schema": schema}} if schema is not None else {}),
                }
                for vname, served, schema in versions
            ],
        },
    }


class TestSyncClusterSchemas(unittest.TestCase):
    def test_matches_crd_filters(self) -> None:
        include_groups = ["auto.gke.io", "*.istio.io", "*.k8s.elastic.co"]
        include_crds = ["iampolicies.iam.cnrm.cloud.google.com"]
        exclude_groups = ["*.upbound.io", "internal.istio.io"]

        self.assertTrue(
            scs.matches_crd(
                "allowlistsynchronizers.auto.gke.io",
                "auto.gke.io",
                include_groups,
                include_crds,
                exclude_groups,
            )
        )
        self.assertTrue(
            scs.matches_crd(
                "virtualservices.networking.istio.io",
                "networking.istio.io",
                include_groups,
                include_crds,
                exclude_groups,
            )
        )
        self.assertTrue(
            scs.matches_crd(
                "iampolicies.iam.cnrm.cloud.google.com",
                "iam.cnrm.cloud.google.com",
                include_groups,
                include_crds,
                exclude_groups,
            )
        )
        # Excluded group takes precedence over glob match
        self.assertFalse(
            scs.matches_crd(
                "foos.internal.istio.io",
                "internal.istio.io",
                include_groups,
                include_crds,
                exclude_groups,
            )
        )
        # Unmatched group is ignored
        self.assertFalse(
            scs.matches_crd(
                "buckets.storage.cnrm.cloud.google.com",
                "storage.cnrm.cloud.google.com",
                include_groups,
                include_crds,
                exclude_groups,
            )
        )

    def test_crd_to_schemas_transforms_openapi(self) -> None:
        crd = _sample_crd(
            "allowlistsynchronizers.auto.gke.io",
            "auto.gke.io",
            "AllowlistSynchronizer",
            [
                (
                    "v1",
                    True,
                    {
                        "type": "object",
                        "properties": {
                            "spec": {
                                "type": "object",
                                "properties": {
                                    "port": {"format": "int-or-string"},
                                },
                            }
                        },
                    },
                )
            ],
        )
        schemas = scs.crd_to_schemas(crd)
        self.assertEqual(len(schemas), 1)
        filename, schema = schemas[0]
        self.assertEqual(filename, "allowlistsynchronizer-auto-v1.json")
        self.assertEqual(schema["properties"]["spec"]["additionalProperties"], False)
        self.assertEqual(
            schema["properties"]["spec"]["properties"]["port"],
            {"oneOf": [{"type": "string"}, {"type": "integer"}]},
        )

    def test_main_end_to_end_and_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            cfg_path = root / "clusters.yaml"
            out_dir = root / "api-platform"

            cfg_path.write_text(
                "\n".join(
                    [
                        f"output_dir: {out_dir}",
                        "clusters:",
                        "  management-prod:",
                        "    context: ctx-mgmt",
                        "  api-production:",
                        "    context: ctx-api",
                        "include_groups:",
                        "  - auto.gke.io",
                        "  - workers.spacelift.io",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            allowlist_crd = _sample_crd(
                "allowlistsynchronizers.auto.gke.io",
                "auto.gke.io",
                "AllowlistSynchronizer",
                [("v1", True, {"type": "object", "properties": {"spec": {"type": "object", "properties": {}}}})],
            )
            spacelift_crd = _sample_crd(
                "workerpools.workers.spacelift.io",
                "workers.spacelift.io",
                "WorkerPool",
                [("v1beta1", True, {"type": "object", "properties": {"spec": {"type": "object"}}})],
            )
            ignored_crd = _sample_crd(
                "buckets.storage.cnrm.cloud.google.com",
                "storage.cnrm.cloud.google.com",
                "StorageBucket",
                [("v1beta1", True, {"type": "object"})],
            )

            def fake_fetch(context: str | None = None, kubeconfig: str | None = None):
                if context == "ctx-mgmt":
                    return [allowlist_crd, spacelift_crd, ignored_crd]
                return [allowlist_crd, ignored_crd]

            with mock.patch.object(scs, "fetch_cluster_crds", side_effect=fake_fetch):
                # Dry-run writes nothing
                rc = scs.main(["--config", str(cfg_path), "--dry-run"])
                self.assertEqual(rc, 0)
                self.assertFalse(out_dir.exists())

                # Real run writes schemas
                rc = scs.main(["--config", str(cfg_path)])
                self.assertEqual(rc, 0)

            self.assertTrue((out_dir / "allowlistsynchronizer-auto-v1.json").exists())
            self.assertTrue((out_dir / "workerpool-workers-v1beta1.json").exists())
            self.assertFalse((out_dir / "storagebucket-storage-v1beta1.json").exists())
            loaded = json.loads((out_dir / "allowlistsynchronizer-auto-v1.json").read_text(encoding="utf-8"))
            self.assertEqual(loaded["properties"]["spec"]["additionalProperties"], False)


if __name__ == "__main__":
    unittest.main()
