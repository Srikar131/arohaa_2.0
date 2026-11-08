# AWS Mumbai (ap-south-1) Terraform

This directory will hold the Infrastructure-as-Code for production, written in **Sprint 4**
(Doc 08 §3 and §4). Nothing is here yet, and no cloud resource exists.

## What it will contain

Everything is pinned to `ap-south-1` (FR-02, Doc 08), and no failover path leaves India:

- EKS for the control plane and API (`arohha-core-api`) across `ap-south-1a`, `1b` and `1c`.
- An auto-scaling group for voice workers (`arohha-voice-workers`).
- The GPU pool for self-hosted India-only fallback models (`arohha-sovereign-gpu`), once the
  fallbacks in SC-148 to SC-151 are confirmed.
- PostgreSQL 16 (RDS, Multi-AZ) and Redis 7.2 Cluster (ElastiCache, Multi-AZ).
- S3 buckets, with call recordings and LoRA checkpoints kept separate (SC-112).
- KMS keys for per-principal encryption, once the erasure design (SC-040) is approved.

## Rules

- **Never run `terraform apply`** without the Founder's explicit written approval. Terraform
  may be written and validated, but applying it creates paid cloud resources.
- Sizing in Doc 08 §3 is a starting point. Instance types and counts are confirmed against
  the cost model and measured load before anything is applied.
- Secrets never go in Terraform files or state in plain text.
