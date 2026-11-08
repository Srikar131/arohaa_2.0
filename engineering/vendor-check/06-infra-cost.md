# P0-V6 Vendor Check: AWS and GCP Availability and Cost

**Owner:** Role 08, Senior SRE
**Brief:** `engineering/briefs/P0-V6-infra-cost.md`
**Checked:** 2026-11-08 for every source below, unless an entry states otherwise.
**Method:** Official AWS public price list files (CSV, no credentials), official AWS, Google Cloud, LiveKit and Pipecat documentation pages, and the RBI home page, read-only. No account, no sign-in, no credentials, no authenticated API, no paid actions, no Docker, no heavy local process. The very large EC2 and Compute Savings Plans CSV files were streamed and filtered line by line; rows were never edited. Where a page could not be read, or does not say something, that is stated.
**Nothing here is measured.** This is a documentation and price check. Every cost is an official list price multiplied by a stated count. Counts that Doc 08 does not give are labelled as my assumption so they can be changed. Capacity figures are hypotheses until load-tested (standing rule 8).

## Summary in plain language

1. **Mumbai has everything Doc 08 names except one engine label.** `c7g.xlarge`, `c7i.2xlarge`, `g6e.2xlarge`, RDS `db.r7g.large` for PostgreSQL 16 Multi-AZ, and ElastiCache `cache.r7g.large` are all offered in `ap-south-1`. `g6e.2xlarge` is really one NVIDIA L40S with 48 GB (AWS's own spec table lists 44 GiB usable).
2. **"Redis 7.2" does not exist on ElastiCache.** AWS offers Redis OSS only up to 7.1, and says "all features available with Redis OSS 7.2 are available in Valkey 7.2 and above". Doc 08:42 and Doc 10:12 need a correction. Valkey is also 20% cheaper on the same node (`$0.1792/hr` against `$0.224/hr`).
3. **Hyderabad can host the failover pieces**, with caveats. `ap-south-2` offers EKS, RDS `db.r7g.large`, ElastiCache `cache.r7g.large` and `g6e.2xlarge`. It is an opt-in Region that is disabled by default, EC2 quotas are per Region, and which Availability Zones actually offer a type cannot be checked without AWS credentials.
4. **The GPUs are the biggest fixed cost.** At 730 hours and `1 USD = ₹94.1402` (RBI page, as at 1.00 pm on 6 November 2026, source FBIL), the always-on platform is about **$1,170.75/month (₹110,215)**, and 2 x `g6e.2xlarge` adds **$3,931.28/month (₹370,092)**. Each `c7i.2xlarge` voice node adds $260.61/month (₹24,534).
5. **Break-even at Doc 05's ₹1.60/min variable cost:** about **25,049 billed minutes/month without GPUs** and **109,161 with the 2 GPUs**. The Chief Architect will redo this with measured vendor costs, and SC-144 and SC-075 already suggest the real contribution is lower than ₹4.40/min.
6. **GPU quota.** A new AWS account starts at a documented default of 0 vCPUs for G instances. We need at least 16 vCPUs (2 x 8) and also more than the 5 vCPU default for the Standard family. AWS publishes **no lead time** for quota increases, so this must be treated as unknown and requested early. The request is a Founder-level action and is out of scope for Phase 0 (FR-10).
7. **45 calls per `c7i.2xlarge` is an optimistic hypothesis.** LiveKit's official starting rule is 4 cores and 8 GB per 10-25 concurrent voice agent jobs, and more for noise cancellation. Doc 08's figure is near or above the top of what that rule implies, and it also has to cover media. Pipecat publishes no self-hosted density figure.
8. **GCP `e2-medium` in `asia-south1` costs `$0.04024218/hour`** on-demand (about ₹3.79/hour), per Google's official pricing page.

---

## Q1. Is each instance type available in `ap-south-1`, is `g6e.2xlarge` one L40S with 48 GB, and can `ap-south-2` host the failover pieces?

**Claim or question.** Doc 08:36-42 and Doc 10:12-13 assume `c7g.xlarge`, `c7i.2xlarge`, `g6e.2xlarge` ("NVIDIA L40S 48GB VRAM", Doc 08:39), RDS `db.r7g.large` (PostgreSQL 16, Multi-AZ) and ElastiCache `cache.r7g.large` ("Redis 7.2 Cluster", Multi-AZ) in `ap-south-1`. Doc 08:4 and 08:23 name Hyderabad as a permitted failover location, without sizing it.

**What the official sources say.**

*Region availability from the official price list (filtered rows: Linux, Shared tenancy, on-demand; RDS PostgreSQL) and the EC2 "instance types by Region" page:*

| Service and type | `ap-south-1` Mumbai | `ap-south-2` Hyderabad |
| :--- | :--- | :--- |
| EC2 `c7g.xlarge` (4 vCPU, 8 GiB, Graviton3) | Yes: `$0.0982/hr`; C7g in Mumbai Compute Optimized list | Yes: `$0.0982/hr`; C7g in Hyderabad list |
| EC2 `c7i.2xlarge` (8 vCPU, 16 GiB) | Yes: `$0.357/hr`; C7i listed | Yes: `$0.357/hr`; C7i listed |
| EC2 `g6e.2xlarge` (8 vCPU, 64 GiB, 1 GPU, 48 GB) | Yes: `$2.69266/hr`; G6e listed | Yes: `$2.69266/hr`; G6e listed |
| RDS `db.r7g.large` PostgreSQL Multi-AZ | Yes: `$0.544/hr` | Yes: `$0.544/hr` |
| ElastiCache `cache.r7g.large` | Yes: Redis OSS `$0.224/hr`, Valkey `$0.1792/hr` | Yes: Redis OSS `$0.225/hr`, Valkey `$0.18/hr` |
| EKS control plane | Yes: `$0.10/hr`; endpoint `eks.ap-south-1.amazonaws.com` | Yes: `$0.10/hr`; endpoint `eks.ap-south-2.amazonaws.com` |

*EC2 instance types by Region page, Mumbai Accelerated Computing list:* "G4dn | G5 | G6 | G6e | G6f | Gr6 | Gr6f | G7e | Inf1 | Inf2 | P4d | P5 | P5en | P6-B200 | Trn1". *Hyderabad list:* "G6 | G6e | P6-B200 | P6-B300 | Trn2 | Trn2u". The same page warns: "An instance type that is supported in a Region might not be supported in all of the Availability Zones for that Region."

*G6e hardware:* the G6e product page says "powered by NVIDIA L40S Tensor Core GPUs", with the row `g6e.2xlarge 1 48 8 64 450 Up to 20 Up to 5` under the columns GPU, GPU Memory (GB), vCPUs, Memory (GiB), Storage (GB), Network and EBS bandwidth. The EC2 accelerated-computing specification table says `g6e.2xlarge` is "1 x NVIDIA L40S GPU", "44 GiB (1 x 44 GiB)". The price list row says GPU 1, GPU Memory 48 GB. Plan on about 44 GiB being usable.

*RDS:* the instance class support table says `db.r7g.large` supports "All PostgreSQL 17, 16, and 15 versions". RDS documentation also says to determine Region support via the pricing page or `describe-orderable-db-instance-options`, and the price list has `db.r7g.large` PostgreSQL Multi-AZ rows in both Regions (`APS3-Multi-AZUsage:db.r7g.large`, `APS5-Multi-AZUsage:db.r7g.large`). The RDS release calendar lists PostgreSQL 16 with RDS end of standard support on 28 February 2029 and latest minor 16.15 (RDS release date August 25, 2026). There is no "Multi-AZ (readable standbys)" row for `db.r7g.large`, so Multi-AZ here means one synchronous standby (a Multi-AZ DB instance).

*ElastiCache engine and Multi-AZ:*
- "ElastiCache Serverless caches and node-based clusters support all Redis OSS versions 7.1 and before."
- "Note that all features available with Redis OSS 7.2 are available in Valkey 7.2 and above by default."
- Node type `cache.r7g.large` appears in both the Redis OSS table (minimum 6.2) and the Valkey table (minimum 7.2).
- Cluster mode: "Valkey or Redis OSS (cluster mode enabled) – Multi-AZ is enabled by default. Automatic failover is always required and cannot be disabled." "Multi-AZ is only supported on Valkey and Redis OSS clusters with more than one node in each shard."
- Shard counts: cluster mode enabled allows "1 to 500" shards and "0 to 5" replicas per shard.

*Regions:* the AWS Regions table lists `ap-south-1 | Asia Pacific (Mumbai) | 3 | India | Not required` and `ap-south-2 | Asia Pacific (Hyderabad) | 3 | India | Required`. "To use a Region introduced after March 20, 2019, you must enable the Region before you can access it." Hyderabad is listed under "Regions disabled by default".

**What AWS does not document publicly.** Which Availability Zones in Mumbai or Hyderabad offer `g6e.2xlarge`, and whether our account would get capacity. AWS documents `describe-instance-type-offerings --location-type availability-zone` for this, but that call requires credentials, which the brief forbids. I did not call it.

**Sources (checked 2026-11-08).**
- https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/ap-south-1/index.csv (Publication Date 2026-11-07T00:28:52Z)
- https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/ap-south-2/index.csv
- https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonRDS/current/ap-south-1/index.csv and .../ap-south-2/index.csv (Publication Date 2026-10-29T07:06:35Z)
- https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonElastiCache/current/ap-south-1/index.csv and .../ap-south-2/index.csv (Publication Date 2026-10-28T19:24:50Z)
- https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEKS/current/ap-south-1/index.csv and .../ap-south-2/index.csv (Publication Date 2026-10-27T19:16:39Z)
- https://docs.aws.amazon.com/ec2/latest/instancetypes/ec2-instance-regions.html
- https://aws.amazon.com/ec2/instance-types/g6e/
- https://docs.aws.amazon.com/ec2/latest/instancetypes/ac.html
- https://docs.aws.amazon.com/ec2/latest/instancetypes/co.html
- https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.DBInstanceClass.Support.html
- https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.DBInstanceClass.RegionSupport.html
- https://docs.aws.amazon.com/AmazonRDS/latest/PostgreSQLReleaseNotes/postgresql-release-calendar.html
- https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/engine-versions.html
- https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/CacheNodes.SupportedTypes.html
- https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/AutoFailover.html
- https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/Replication.Redis-RedisCluster.html
- https://docs.aws.amazon.com/general/latest/gr/eks.html
- https://docs.aws.amazon.com/global-infrastructure/latest/regions/aws-regions.html
- https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/instance-discovery.html

**Verdict.**
- `c7g.xlarge`, `c7i.2xlarge`, `g6e.2xlarge` in `ap-south-1`: `CONFIRMED`.
- `g6e.2xlarge` is one NVIDIA L40S with 48 GB (Doc 08:39): `CONFIRMED`, with the note that AWS's specification table lists 44 GiB usable.
- RDS `db.r7g.large` PostgreSQL 16 Multi-AZ in `ap-south-1`: `CONFIRMED` for the class, the engine and the Multi-AZ price row. Version-by-version availability inside the Region needs `describe-orderable-db-instance-options`, which requires credentials.
- ElastiCache `cache.r7g.large` Multi-AZ cluster mode: node type `CONFIRMED`. Engine "Redis 7.2" (Doc 08:42, 10:12): `REFUTED` as written. ElastiCache offers Redis OSS up to 7.1, and AWS routes the 7.2 feature set through Valkey 7.2 and above.
- `ap-south-2` can host EKS, RDS `db.r7g.large`, ElastiCache `cache.r7g.large` and GPU `g6e.2xlarge`: `CONFIRMED` by Region-level documentation and prices, with three conditions: the Region must be enabled (opt-in), EC2 quotas are per Region, and zone-level availability is unverified.
- Doc 08:39 placement "across `ap-south-1a` and `1b`": `UNVERIFIABLE` from public sources. Which AZs offer `g6e.2xlarge`, and capacity on the day, can only be seen with an authenticated `describe-instance-type-offerings` call.

**Impact on the specs.** Doc 08:42 and Doc 10:12 must not say "Redis 7.2" for ElastiCache. FR-18 and the Lua scripts are unaffected by the name, but AWS's statement that Valkey 7.2 carries the Redis 7.2 feature set is not the same as our scripts behaving identically, so that must be tested. The Terraform module and local Docker stack (both Role 08 paths, under `infra/`) can follow the ruling once it is recorded. Hyderabad cost is not modelled in this file because Doc 08 §3 defines no Hyderabad sizing.

**Proposed ruling (PR-V6-01).** Replace "Redis 7.2 Cluster" with "ElastiCache for Valkey 7.2 or later, cluster mode enabled, Multi-AZ, `cache.r7g.large`" in the architecture and Terraform (fallback: ElastiCache Redis OSS 7.1). Verify `EVAL`/Lua semantics and FR-18 hash-tag keys against Valkey in the Phase 0 local stack before freezing. The Chief Architect decides which engine goes into `.env.example` and `docker-compose.local.yml` naming.

**Proposed ruling (PR-V6-02).** Keep Hyderabad as the documented DR target but do not count it as live until (a) the Region is enabled in the account, (b) AZ offerings are checked with the authenticated call, and (c) a separate `ap-south-2` G quota exists, if GPU failover is wanted there.

---

## Q2. On-demand hourly prices in `ap-south-1`, and one-year savings-plan prices where published

**Claim or question.** Brief question 2. Prices below are the official AWS price list rows, checked 2026-11-08.

**What the official sources say.** All USD. "Effective" is the `EffectiveDate` column of the price list row.

*Compute (on-demand effective 2026-11-01):*

| Item | On-demand USD/hr | Compute Savings Plan, 1-yr, No Upfront USD/hr | EC2 Instance Savings Plan, 1-yr, No Upfront USD/hr | Reserved Instance, 1-yr Standard, No Upfront USD/hr |
| :--- | ---: | ---: | ---: | ---: |
| `c7g.xlarge` | 0.0982 | 0.0748 | 0.0650 | 0.0650 |
| `c7i.2xlarge` | 0.3570 | 0.2721 | 0.23638 | 0.23638 |
| `g6e.2xlarge` | 2.69266 | 2.03565 | 1.69638 | 1.69638 |

*Databases (on-demand effective 2026-10-01):*

| Item | On-demand USD/hr | Database Savings Plan, 1-yr, No Upfront USD/hr | Reserved Instance, 1-yr Standard, No Upfront USD/hr |
| :--- | ---: | ---: | ---: |
| RDS `db.r7g.large` PostgreSQL Multi-AZ (`APS3-Multi-AZUsage:db.r7g.large`) | 0.5440 | 0.4352 (operation `CreateDBInstance:0014`) | 0.4189 |
| RDS `db.r7g.large` PostgreSQL Single-AZ (for comparison) | 0.2720 | 0.2176 | 0.2094 |
| ElastiCache `cache.r7g.large` Redis OSS | 0.2240 | None published (no Redis OSS row in the Database SP file) | 0.1520 |
| ElastiCache `cache.r7g.large` Valkey | 0.1792 | 0.14336 | 0.1216 |

*Other hourly and usage items:*

| Item | Price (USD) | Effective |
| :--- | :--- | :--- |
| EKS control plane, standard support | `$0.10` per cluster hour (`APS3-AmazonEKS-Hours:perCluster`). The price list also has an extended-support usage row at `$0.50`/hour, relevant only if a Kubernetes version leaves standard support. | 2026-10-01 |
| NAT gateway (`APS3-NatGateway-Hours`, `APS3-NatGateway-Bytes`) | `$0.056` per gateway hour plus `$0.056` per GB processed. A Regional NAT Gateway SKU exists at the same `$0.056`/hour; I did not analyse how it bills across zones. | 2026-11-01 |
| Application Load Balancer | `$0.0239` per hour plus `$0.008` per LCU-hour | 2026-11-01 |
| Network Load Balancer | `$0.0239` per hour plus `$0.006` per NLCU-hour | 2026-11-01 |
| S3 Standard storage | `$0.025`/GB-month first 50 TB; `$0.024` next 450 TB; `$0.023` beyond 500 TB | 2026-10-01 |
| S3 Glacier Instant Retrieval | `$0.005`/GB-month storage; `$0.03`/GB retrieval; `$0.02` per 1,000 transitions; `$0.02` per 1,000 PUT/COPY/POST/LIST requests; 90-day early-delete minimum billed at `$0.005`/GB-month | 2026-10-01 |
| AWS KMS | `$1` per customer managed key, "$1/month (prorated hourly)" on the AWS KMS pricing page; `$0.03` per 10,000 symmetric requests; "free tier of 20,000 requests/month" (across all Regions) | 2026-10-01 |
| Data transfer out to internet | `$0.1093`/GB first 10 TB/month (after 100 GB/month global free tier); `$0.085`/GB next 40 TB; `$0.082`/GB next 100 TB; `$0.080`/GB beyond 150 TB | 2026-06-01 |
| Inter-AZ regional transfer | `$0.01`/GB (`APS3-DataTransfer-Regional-Bytes`) | 2026-06-01 |
| Mumbai to Hyderabad transfer | `$0.086`/GB (`APS3-APS5-AWS-Out-Bytes`) | 2026-06-01 |
| EBS gp3 (for node root volumes) | `$0.0912`/GB-month | 2026-11-01 |
| RDS gp3 storage, Multi-AZ | `$0.262`/GB-month | 2026-10-01 |
| Public IPv4 address | `$0.005` per address per hour (in use or idle) | 2026-11-01 |

Reading rules used. EC2 rows: `Product Family = Compute Instance`, `Tenancy = Shared`, `Operating System = Linux`, `License Model = No License required`, `Pre Installed S/W = NA`, `CapacityStatus = Used`. Savings Plan rows: `DiscountedUsageType = APS3-BoxUsage:<type>`, `DiscountedOperation = RunInstances`, Linux shared tenancy. Reserved Instance figures are listed alongside Savings Plans because the price lists publish them, and because the published Database Savings Plans file has no Redis OSS row for this node (it has Valkey only).

**Sources (checked 2026-11-08).**
- https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/ap-south-1/index.csv (Publication Date 2026-11-07T00:28:52Z; Reserved rows effective 2026-11-07)
- https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonRDS/current/ap-south-1/index.csv (2026-10-29T07:06:35Z)
- https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonElastiCache/current/ap-south-1/index.csv (2026-10-28T19:24:50Z)
- https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEKS/current/ap-south-1/index.csv (2026-10-27T19:16:39Z)
- https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSELB/current/ap-south-1/index.csv (2026-11-05T22:02:41Z)
- https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/current/ap-south-1/index.csv (2026-11-04T17:44:45Z)
- https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/awskms/current/ap-south-1/index.csv (2026-10-26T20:18:14Z)
- https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonVPC/current/ap-south-1/index.csv (2026-11-05T18:19:45Z)
- https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSDataTransfer/current/ap-south-1/index.csv (2026-11-03T13:31:47Z)
- https://pricing.us-east-1.amazonaws.com/savingsPlan/v1.0/aws/AWSComputeSavingsPlan/20261107012235/ap-south-1/index.csv (Publication Date 2026-11-07T01:22:35Z)
- https://pricing.us-east-1.amazonaws.com/savingsPlan/v1.0/aws/AWSDatabaseSavingsPlans/20261103000731/ap-south-1/index.csv (Publication Date 2026-11-03T00:07:31Z)
- https://aws.amazon.com/ec2/pricing/on-demand/ (100 GB free tier statement)
- https://aws.amazon.com/kms/pricing/ (KMS monthly key price and free tier statement)

**Verdict.** All prices `CONFIRMED` as of the file publication dates above. Savings Plan coverage for EKS control plane, NAT, ALB/NLB, S3 and KMS was not looked up (`UNVERIFIABLE` by this check; only the three EC2 types and the database items were read).

**Impact on the specs.** Doc 05:29 prices "Media & Compute Infra" at ₹0.18/min; raw EC2 cost at Doc 08's density is far lower (₹0.012/min, Q4). Doc 05's other rows were already corrected in SC-144.

**Proposed ruling (PR-V6-03).** Use these figures as the Phase 0 cost-model inputs for AWS. The cost model states the file publication date for each price and re-checks them before the founder package, because AWS revises these files frequently.

---

## Q3. GPU quota for a new AWS account in Mumbai

**Claim or question.** Brief question 3: what must a new account do to get G-family quota in Mumbai, and how long does it usually take according to AWS documentation?

**What the official sources say.**

*Quotas (EC2 instance type quotas page):* `Running On-Demand G and VT instances` | Default 0 | Adjustable (quota code `L-DB2E81BA`). `Running On-Demand Standard (A, C, D, H, I, M, R, T, Z) instances` | Default 5 | Adjustable (`L-1216C47A`). Spot equivalent `All G and VT Spot Instance Requests` | Default 0 (`L-3819A6DF`). "Amazon EC2 automatically increases your On-Demand Instance quotas based on your usage. You can also request a quota increase." On-Demand Instance quotas are "managed in terms of the number of virtual central processing units (vCPUs)" (EC2 On-Demand page). Each Region has its own quotas: "You can request a quota increase for each Region."

*Requesting an increase:* Service Quotas console (Region = `ap-south-1`) then "Request quota increase" (EC2 service quotas page). The Service Quotas user guide says: "Smaller increases are usually automatically approved while larger requests are submitted to Support. Larger increase requests take time to review, process, approve, and deploy." and "Quota increase requests don't receive priority support. Support can approve, deny, or partially approve your requests. If you have an urgent quota request, or if your quota increase request is denied, contact Support for assistance." EC2 service quotas page: "Plan to request any quota increases in advance of the time that you'll need them."

*Timing:* none of the AWS pages I read states a duration for quota increases. The AWS Support plans page lists "General guidance" response times as "< 24 hours" on its paid plans and says nothing about quota requests or a Basic-plan timeline. Being a response-time target for a support case, not a commitment that a quota will be approved by then, it does not answer the question. One further attempt to read AWS's knowledge-center article on vCPU limit increases (repost.aws) returned HTTP 403, so it was not used.

*What we need:* 2 x `g6e.2xlarge` = 2 x 8 vCPU = 16 vCPUs of G quota. Standard family: 3 x `c7g.xlarge` = 12 vCPUs, plus 8 per `c7i.2xlarge` voice node, against a documented default of 5. So quota increases are needed for both families. Hyderabad, if used for failover, needs its own separate requests, and must first be enabled.

*Quota does not guarantee capacity.* The EC2 troubleshooting guide states that the `InsufficientInstanceCapacity` error means "AWS does not currently have enough available On-Demand capacity to fulfill your request".

**Sources (checked 2026-11-08).**
- https://docs.aws.amazon.com/ec2/latest/instancetypes/ec2-instance-quotas.html
- https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-on-demand-instances.html
- https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-resource-limits.html
- https://docs.aws.amazon.com/servicequotas/latest/userguide/request-quota-increase.html
- https://aws.amazon.com/premiumsupport/plans/
- https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/troubleshooting-launch.html
- Tried, HTTP 403: https://repost.aws/knowledge-center/ec2-on-demand-instance-vcpu-increase

**Verdict.**
- A new account's documented G-family default quota is 0 vCPUs, and the request path is the Service Quotas console, per Region: `CONFIRMED`.
- How long approval usually takes according to AWS documentation: `UNVERIFIABLE`. AWS publishes no duration. It only says smaller increases are usually automatically approved and larger ones "take time".
- Applied quota for our actual account: `UNVERIFIABLE` (no account, no credentials).

**Impact on the specs.** GPU failover (Doc 08:39-41) cannot be assumed to exist until the quota has been granted and capacity obtained. FR-10 keeps AWS behind mocks and FR-11 forbids paid GPU instances in Phase 0, so nothing changes now. The sprint plan must treat quota as an unknown-duration dependency.

**Proposed ruling (PR-V6-04).** When the founder approves creating the AWS account: file `L-DB2E81BA` for at least 16 vCPUs in `ap-south-1` and `L-1216C47A` for the Standard family (12 plus 8 per expected voice node) on the day the account is created, and treat the lead time as unknown. Do not schedule any GPU-dependent milestone until approval is confirmed. If a 2 x GPU warm standby matters, also decide whether an On-Demand Capacity Reservation is needed, since quota does not guarantee capacity. Any account creation, quota request or capacity purchase needs founder approval (standing rule 5).

---

## Q4. Monthly fixed cost at Doc 08 §3 sizing

**Claim or question.** Brief question 4. Hours per month: 730, as the brief specifies.

**Exchange rate.** `1 USD = ₹94.1402`, from the "Exchange Rates" panel on the RBI home page (https://www.rbi.org.in/home.aspx): "INR / 1 USD : 94.1402", "(As at 1.00pm of November 06, 2026)", "(Source : FBIL)". 2026-11-06 is a Friday and the rate was read on Sunday 2026-11-08, so it is the latest published rate at the time of checking. The RBI "Reference Rate Archive" page itself is a date-search form and returned no rows through automated reading.

**Always-on platform** (on-demand, Mumbai). Counts marked "assumption" are my choice because Doc 08 does not state them.

| Item | Count | Where the count comes from | USD/hr each | USD/month (count x hr x 730) | INR/month (USD x 94.1402) |
| :--- | ---: | :--- | ---: | ---: | ---: |
| `c7g.xlarge` (`arohha-core-api`) | 3 | Doc 08:36 | 0.0982 | 215.058 | 20,245.60 |
| EKS control plane | 1 | Doc 08:34 (EKS implied, one cluster) | 0.10 | 73.000 | 6,872.23 |
| RDS `db.r7g.large` PostgreSQL Multi-AZ | 1 | Doc 08:42 | 0.544 | 397.120 | 37,384.96 |
| ElastiCache `cache.r7g.large` Redis OSS | 2 nodes | Assumption: minimum for "Multi-AZ" and cluster mode is 1 shard x 2 nodes; Redis OSS is the engine family named in Doc 08 (see Valkey row in the sensitivities) | 0.224 | 327.040 | 30,787.61 |
| NAT gateway | 3 | Assumption: one per AZ across the 3 AZs in Doc 08:36; AWS says "To improve resiliency, create a NAT gateway in each Availability Zone" | 0.056 | 122.640 | 11,545.35 |
| Application Load Balancer (hourly only) | 1 | Assumption | 0.0239 | 17.447 | 1,642.46 |
| Network Load Balancer (hourly only) | 1 | Assumption | 0.0239 | 17.447 | 1,642.46 |
| AWS KMS key (DPDP key, Doc 12:60) | 1 | Doc 12:60 | not hourly: `$1`/key-month | 1.000 | 94.14 |
| **Always-on platform total** | | | | **1,170.752** | **110,214.83** |

**Always-on GPUs** (Doc 08:39):

| Item | Count | USD/hr each | USD/month | INR/month |
| :--- | ---: | ---: | ---: | ---: |
| `g6e.2xlarge` | 2 | 2.69266 | 3,931.284 | 370,091.82 |

**Per-call scaling** (`c7i.2xlarge` per 45 concurrent calls, Doc 08:37):

| Item | Unit | USD/hr | USD/month per node | INR/month per node |
| :--- | :--- | ---: | ---: | ---: |
| `c7i.2xlarge` voice node | 1 node per 45 concurrent calls at Doc 08:37 density | 0.357 | 260.610 | 24,533.88 |

Derived, at Doc 08's 45 calls per node and 100% utilization (which real traffic will not reach): 0.357 / 60 / 45 = `$0.00013222` per call-minute = ₹0.01245 per call-minute, and `$5.79` (₹545.20) per concurrent call-month. At 25 calls per node (the top of LiveKit's single-agent-server range, Q6): 0.357 / (25 x 60) x 94.1402 = ₹0.0224 per call-minute.

**Totals.** Always-on platform $1,170.752 (₹110,214.83) + 2 GPUs $3,931.284 (₹370,091.82) = **$5,102.036 (₹480,306.65) per month** before any voice worker node. Row totals use unrounded values, so displayed rows may differ from a hand sum by ₹0.02.

**Not included in the fixed total** because Doc 08 gives no size or they are usage-based. Unit prices are in Q2: RDS and EBS storage, S3 and Glacier storage and requests, KMS requests, ALB LCU and NLB NLCU usage, NAT data processing, data egress, public IPv4 addresses (`$3.65`/month per address, relevant if LiveKit media nodes use public IPs, the setup LiveKit's own config describes), CloudWatch, backups beyond free allowance. CloudWatch and backup prices were not looked up. For scale, 100 GB of RDS Multi-AZ gp3 storage is `$26.20`/month.

**Data egress note.** At 80 kbps per call (G.711 plus packet headers, outbound leg only, my working assumption), 45 concurrent calls running 730 hours would send 1,182.6 GB, about `$129` at `$0.1093`/GB. Egress is small next to the fixed total and is excluded.

**Sources (checked 2026-11-08).** Prices as in Q2. RBI home page: https://www.rbi.org.in/home.aspx, also https://rbi.org.in/ (the archive form is at https://www.rbi.org.in/scripts/ReferenceRateArchive.aspx). NAT guidance: https://docs.aws.amazon.com/vpc/latest/userguide/nat-gateway-basics.html.

**Verdict.** Table arithmetic `CONFIRMED` from the listed official prices and rate. Counts marked "assumption" are `UNVERIFIABLE` as requirements, because Doc 08 does not state them.

**Impact on the specs.** Doc 05:21-31 and SC-076 note that the COGS model omits GPUs and fixed costs; this table provides them. Doc 05:29's ₹0.18/min is not derivable from these prices and overlaps with the voice-node cost if a floor of voice nodes is added to fixed cost (see Q5).

**Proposed ruling (PR-V6-05).** Record this table, labelled "list prices, 2026-11-08, ₹94.1402/USD, Doc 08 §3 sizing, assumptions flagged", as the fixed-cost input to the Phase 0 cost model. Any production design that changes counts updates the table, not the arithmetic.

---

## Q5. Worked break-even

**Claim or question.** Brief question 5: at ₹6.00/min with Doc 05's variable cost taken as given (₹1.60/min), how many billed minutes per month pay for the always-on platform, with and without the 2 GPUs. The Chief Architect will redo this with measured vendor costs.

**Working.** Contribution per billed minute = ₹6.00 - ₹1.60 = ₹4.40 (Doc 05:33). Break-even minutes = monthly fixed INR / 4.40.

| Case | Fixed USD/month | Fixed INR/month | Billed minutes per month to break even |
| :--- | ---: | ---: | ---: |
| Always-on platform only (no GPUs) | 1,170.752 | 110,214.83 | 110,214.83 / 4.40 = 25,048.8, so **25,049** |
| Always-on platform + 2 GPUs | 5,102.036 | 480,306.65 | 480,306.65 / 4.40 = 109,160.6, so **109,161** |
| (GPUs alone, for reference) | 3,931.284 | 370,091.82 | 84,112 |

For scale: 109,161 minutes in a 730-hour month is an average of about 2.5 concurrent calls around the clock (109,161 / 43,800).

**Sensitivity on the same formula** (each change on its own, minutes added to or subtracted from the break-even):

| Change | Effect on fixed cost per month | Minutes |
| :--- | ---: | ---: |
| ElastiCache Valkey instead of Redis OSS (2 nodes, Q1 ruling) | -$65.41 (-₹6,157.52) | -1,399 |
| 6 Redis nodes (3 shards x 2) instead of 2 | +$654.08 (+₹61,575.22) | +13,994 |
| 1 single NAT gateway instead of 3 | -$81.76 (-₹7,696.90) | -1,749 |
| 1 voice node always on (a real system must keep one running) | +$260.61 (+₹24,533.88) | +5,576 |
| 2 voice nodes always on (one per AZ) | +$521.22 (+₹49,067.76) | +11,152 |
| GPUs on 1-yr EC2 Instance SP, No Upfront (`$1.69638/hr`) | -$1,454.57 (-₹136,933.40) | -31,121 |
| GPUs on 1-yr Compute SP, No Upfront (`$2.03565/hr`) | -$959.23 (-₹90,302.54) | -20,523 |

Cheaper in the same GPU, untested: `g6e.xlarge` has the same 1 x L40S and 48 GB with 4 vCPU and 32 GiB at `$2.235/hr` (Q1 price list), about 17% less per GPU-hour. Whether vLLM plus TTS fit on 4 vCPU and 32 GiB has not been measured.

If contribution is lower than ₹4.40, the same fixed totals need more minutes:

| Contribution assumption | Without GPUs | With 2 GPUs |
| :--- | ---: | ---: |
| Doc 05 as given (₹6.00 - ₹1.60 = ₹4.40) | 25,049 | 109,161 |
| SC-144 low (₹6.00 - ₹2.36 = ₹3.64) | 30,279 | 131,953 |
| SC-144 high (₹6.00 - ₹2.65 = ₹3.35) | 32,900 | 143,376 |
| SC-075, ₹6.00 inclusive of 18% GST (₹5.08 - ₹1.60 = ₹3.48) | 31,671 | 138,020 |

The SC-144 and SC-075 rows are illustrations using already-recorded proposals; neither is decided here.

Overlap warning: Doc 05's ₹1.60 includes ₹0.18/min for "Media & Compute Infra" (Doc 05:29). If the Chief Architect adds a floor of always-on voice nodes to fixed cost, the ₹0.18/min (or the part of it that is voice-worker compute) must be removed from the variable cost, or that compute is counted twice.

**Sources (checked 2026-11-08).** Doc 05:29-33; prices and rate as in Q2 and Q4.

**Verdict.** Arithmetic `CONFIRMED` as worked. The inputs ₹1.60/min and the Q4 assumptions are given or flagged, not measured (`UNVERIFIABLE` as forecasts), and the Chief Architect will redo this with measured vendor costs.

**Impact on the specs.** None directly. Feeds the Phase 0 cost model (SC-076).

**Proposed ruling (PR-V6-06).** Record both break-even results (25,049 and 109,161 minutes per month) with the assumptions above, and keep the 2 x GPU warm-standby decision visible as a founder decision because it is about ₹3.7 lakh per month on its own.

---

## Q6. Is there official LiveKit or Pipecat sizing guidance to compare with ~45 concurrent calls per `c7i.2xlarge` (Doc 08:37)?

**Claim or question.** Doc 08:37 assumes about 45 concurrent calls per `c7i.2xlarge` node, in a pool labelled "Real-Time Media & Voice Workers". `c7i.2xlarge` is 8 vCPU, 4 physical cores (2 threads per core), 16 GiB, 3.125 Gbps baseline and 12.5 Gbps burst network (AWS compute-optimized spec table).

**What the official sources say.**

*LiveKit Agents, self-hosted deployments page (rendered 2026-11-08):*
- "LiveKit recommends 4 cores and 8GB per agent server as a starting rule for most voice AI apps. This agent server can handle 10-25 concurrent jobs, depending on the components in use."
- "agents that use enhanced noise cancellation or the LiveKit turn detector require more CPU and memory than those that don't."
- Load test: 30 agents, each running the Silero VAD plugin in its own LiveKit Cloud room, on "a single 4-Core, 8GB machine" reached "CPU: ~3.8 cores utilized" and "Memory: ~2.8GB used". Agents only; the SFU in that test was LiveKit Cloud.
- "The default `load_fnc` is overall CPU utilization, and the default `load_threshold` is `0.7`."

*LiveKit server (SFU), self-hosting deployment page:* "The scalability of LiveKit is bound by CPU and bandwidth. We recommend running production setups on 10Gbps ethernet or faster." "When deploying to cloud providers, compute-optimized instance types are the most suitable for LiveKit." "If running in a Dockerized environment, host networking should be used for optimal performance." The SFU benchmark page (`c2-standard-16`, 16-core) gives audio-only rooms of 10 publishers and 3,000 subscribers at about 80% CPU. The self-hosting SIP page gives no per-call or per-node sizing.

*Pipecat Cloud:* agent profiles: agent-1x "0.5 vCPU and 1 GB of memory. Best for voice agents."; agent-2x "1 vCPU and 2 GB of memory."; agent-3x "1.5 vCPU and 3 GB of memory." "Each instance runs one active session at a time (one bot per instance)." *Pipecat self-hosted:* none of the deployment pages read gives CPU, memory or sessions-per-vCPU numbers. A web search index attributed a "5-10 concurrent bots" sentence to the Deployment pattern page, but the page text I fetched on 2026-11-08 (HTML and Markdown) does not contain it, so I do not use it.

**What this means in numbers.** LiveKit's starting rule is 2.5 to 6.25 jobs per core. A `c7i.2xlarge` has 8 vCPU and 4 physical cores. LiveKit's text says "cores" without defining vCPU or physical. If "cores" means vCPU: 20 to 50 jobs per node (Doc 08's 45 is near the top). If it means physical cores: 10 to 25 (Doc 08's 45 is nearly double the top end). Doc 08's pool also carries media and Krisp noise suppression, which LiveKit says adds load, and LiveKit's load test kept the SFU elsewhere. The 30-agent test ran at about 95% of its 4 cores (above the default `load_threshold` of 0.7), and its description lists Silero VAD but not noise cancellation, so it is a ceiling, not a target.

**Sources (checked 2026-11-08).**
- https://docs.livekit.io/deploy/custom/deployments/ (Markdown: https://docs.livekit.io/deploy/custom/deployments.md)
- https://docs.livekit.io/transport/self-hosting/deployment/ (Markdown: https://docs.livekit.io/home/self-hosting/deployment.md)
- https://docs.livekit.io/transport/self-hosting/benchmark/
- https://docs.livekit.io/home/self-hosting/sip-server/
- https://docs.pipecat.ai/pipecat-cloud/fundamentals/deploy
- https://docs.pipecat.ai/pipecat-cloud/fundamentals/scaling
- https://docs.pipecat.ai/deployment/pattern
- https://docs.pipecat.ai/pipecat/deployment/running-bots-in-production
- https://docs.aws.amazon.com/ec2/latest/instancetypes/co.html

**Verdict.** Doc 08:37's 45 concurrent calls per `c7i.2xlarge`: `UNVERIFIABLE` as stated. It is unmeasured for this pipeline. LiveKit's official starting rule (10-25 jobs per 4 cores and 8 GB) puts 45 near or above the top of its range, before adding noise cancellation or co-located media. Pipecat documents no self-hosted density.

**Impact on the specs.** Doc 08:37 stays a hypothesis under standing rule 8. The per-call compute in Doc 05:29 and the scaling count in Q4 should be parameterised on measured density. The cost impact is small (voice nodes are cheap compared with GPUs), but the capacity and autoscaling impact is real.

**Proposed ruling (PR-V6-07).** Keep 45 calls per `c7i.2xlarge` as an explicit hypothesis, and plan capacity at 20-25 calls per node (the overlap of the two readings of LiveKit's rule) until a load test on the real pipeline (LiveKit SFU and SIP, Pipecat worker, Krisp, Silero or VAD equivalent) reports P50 and P95 CPU and latency per concurrent call. Add that load test to the sprint plan. Follow LiveKit's guidance: use a compute-optimized node type, host networking for the SFU, and scale up at a lower threshold than `load_threshold`.

---

## Q7. GCP `e2-medium` price in `asia-south1`

**Claim or question.** Brief question 7: official price of an `e2-medium` in `asia-south1` per hour, for the optional benchmark VM (FR-11).

**What the official sources say.** Google's official Compute Engine general-purpose pricing page embeds per-region tables. For "Mumbai (asia-south1)", the `e2-medium` row (2 vCPUs, 4 GiB) under "Default* (USD)" reads "$0.04024218 / 1 hour", and the monthly view reads "$29.3767914 / 1 month", which equals 0.04024218 x 730. The page is rendered dynamically, so the values were read from the data embedded in the page. As a check on reading direction, the same extraction for "Iowa (us-central1)" gives "$0.03350571 / 1 hour", the default value the page displays in its server-rendered table. The page also shows committed-use prices for the same machine; those are not relevant to a short-lived benchmark VM and were not used.

**Conversion at the Q4 rate:** 0.04024218 x 94.1402 = ₹3.7884 per hour, and ₹2,765.54 for a full 730-hour month. A VM kept for a one-day test costs about ₹91.

**Sources (checked 2026-11-08).** https://cloud.google.com/products/compute/pricing/general-purpose (region selector data "Mumbai (asia-south1)"). The older URL https://cloud.google.com/compute/vm-instance-pricing did not contain the table in fetched text. The billing catalog API requires an API key or OAuth credentials and was not used.

**Verdict.** `$0.04024218/hour` on-demand for `e2-medium` in `asia-south1`: `CONFIRMED` from the official page as of 2026-11-08.

**Impact on the specs.** FR-11 requires asking the founder before creating any GCP VM, and that stays. This figure is the cost input for that request.

**Proposed ruling.** None needed. Keep FR-11 as is: `e2-medium` in `asia-south1`, deleted right after the test, founder approval first.

---

## Consolidated: what could not be verified

| Item | Why | What resolves it |
| :--- | :--- | :--- |
| Which AZs in `ap-south-1` and `ap-south-2` offer `g6e.2xlarge` (Doc 08:39 "1a and 1b") | No public page lists zone-level offerings; the authenticated `describe-instance-type-offerings` call is forbidden by the brief | Run the call after the founder approves an AWS account |
| Whether our account will have GPU capacity on the day | `InsufficientInstanceCapacity` depends on live AWS capacity | Test launch or capacity reservation, founder-approved |
| AWS approval lead time for quota increases | AWS documentation states no duration | Real request after account creation |
| Applied (not default) quotas for the future account | No account, no credentials | Service Quotas console |
| PostgreSQL 16.x minor-version-by-Region detail | Needs `describe-orderable-db-instance-options` | Authenticated call, or the console, once an account exists |
| 45 concurrent calls per node (Doc 08:37) | Vendor guidance gives no direct number; the pipeline is unmeasured | Load test (PR-V6-07) |
| Savings Plan coverage of EKS control plane, NAT, ALB/NLB, S3, KMS | Not looked up; small items | Query the Compute SP file for those usage types if needed |
| Reachability of FBIL's own site | The figure used is the FBIL-sourced rate shown on the RBI home page; FBIL's site was not read directly | Fetch FBIL directly when an exact FBIL timestamp is needed |
| Prices for Hyderabad as a full failover deployment | Doc 08 §3 defines no Hyderabad sizing; only availability and unit prices are recorded here | Chief Architect defines the failover design first |

## Summary of proposed rulings for the Chief Architect

| ID | Topic | Proposal |
| :--- | :--- | :--- |
| PR-V6-01 | ElastiCache engine | Replace "Redis 7.2" with ElastiCache for Valkey 7.2 or later, cluster mode, Multi-AZ, `cache.r7g.large` (fallback: Redis OSS 7.1); verify Lua and FR-18 keys on Valkey before freezing. |
| PR-V6-02 | Hyderabad | Keep as DR target; not counted as live until enabled, AZ-checked and quota granted. |
| PR-V6-03 | Cost inputs | Use Q2 prices with publication dates; re-check before the founder package. |
| PR-V6-04 | GPU quota | File G (`L-DB2E81BA`, 16+ vCPUs) and Standard (`L-1216C47A`) increases on account creation; lead time unknown; founder approval required. |
| PR-V6-05 | Fixed-cost table | Record the Q4 table with its assumptions flagged. |
| PR-V6-06 | Break-even | Record 25,049 and 109,161 billed minutes per month with stated assumptions; flag the warm-standby GPU decision for the founder. |
| PR-V6-07 | Node density | Keep 45 calls/node as a hypothesis; plan at 20-25 until a load test reports P50 and P95 per concurrent call. |
