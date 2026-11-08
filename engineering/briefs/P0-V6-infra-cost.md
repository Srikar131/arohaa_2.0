# P0-V6: AWS and GCP availability and cost check

**Owner:** Role 08 (Senior SRE)
**Read:** Docs 05, 08, 10, 12; `engineering/spec-corrections.md`; `engineering/briefs/README.md`
**May change:** `engineering/vendor-check/06-infra-cost.md` only
**Goal:** Confirm the Doc 08 infrastructure exists in Indian regions and work out what it costs per month before any call is made.

## Questions

1. Is each instance type available in `ap-south-1`: `c7g.xlarge`, `c7i.2xlarge`, `g6e.2xlarge`, RDS `db.r7g.large` (PostgreSQL 16, Multi-AZ), ElastiCache `cache.r7g.large` (Redis 7.2 cluster mode, Multi-AZ)? Is `g6e.2xlarge` really one NVIDIA L40S with 48 GB (Doc 08:39)? Is `ap-south-2` (Hyderabad) able to host the failover pieces (EKS, RDS, ElastiCache, GPU)?
2. On-demand hourly prices in `ap-south-1` from official AWS pricing for each of those, plus EKS control plane, NAT gateway, load balancers, S3 Standard and Glacier Instant Retrieval, KMS, data egress. Use the official price API or pricing page and note the date. One-year savings-plan prices where published.
3. GPU quota: what must a new AWS account do to get G-family quota in Mumbai, and how long does it usually take, according to AWS documentation?
4. Monthly fixed cost at Doc 08 §3 sizing, as a table: item, count, hourly, monthly at 730 hours, in USD and in INR at a stated exchange rate taken from an official source (RBI reference rate) with its date. Separate these: always-on platform, always-on GPUs, and per-call scaling (`c7i.2xlarge` per 45 concurrent calls).
5. Worked break-even: at ₹6.00/min with the Doc 05 variable cost taken as given for now (₹1.60/min), how many billed minutes per month pay for the always-on platform? With and without the 2 GPUs? Note that the Chief Architect will redo this with measured vendor costs.
6. Doc 08:37 assumes about 45 concurrent calls per `c7i.2xlarge`. Is there any official LiveKit or Pipecat sizing guidance to compare against?
7. GCP: official price of an `e2-medium` in `asia-south1` per hour, for the optional benchmark VM.

## Acceptance tests

- Every question has a verdict and a source URL, or `UNVERIFIABLE` with the reason.
- Every price states its date and its source. The arithmetic is shown so it can be rechecked.
