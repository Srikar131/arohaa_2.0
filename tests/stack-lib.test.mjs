// Unit tests for the partial-stack logic in scripts/stack-lib.mjs. Run with:
//   node --test tests/stack-lib.test.mjs
// tests/test_stack_partial.py runs this file, so the CI test-python step covers it.

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  FULL_STACK_FLOOR_MB,
  PARTIAL_STACK_MARGIN_MB,
  PARTIAL_STACKS,
  memLimitToMib,
  partialStackFloorMb,
  planStack,
} from "../scripts/stack-lib.mjs";

const REDIS_NODES = ["redis-1", "redis-2", "redis-3", "redis-4", "redis-5", "redis-6"];

function composeConfig(overrides = {}) {
  const services = {
    postgres: { mem_limit: "256m" },
    "redis-cluster-init": { mem_limit: "32m" },
    "livekit-server": { mem_limit: "256m" },
    "livekit-sip": { mem_limit: "192m" },
    "api-gateway": { mem_limit: "192m" },
    "voice-worker": { mem_limit: "256m" },
  };
  for (const node of REDIS_NODES) {
    services[node] = { mem_limit: "32m" };
  }
  return { services: { ...services, ...overrides } };
}

describe("memLimitToMib", () => {
  const valid = [
    ["256m", 256],
    ["32M", 32],
    ["256mb", 256],
    ["1g", 1024],
    ["1.5g", 1536],
    ["512k", 0.5],
    ["33554432", 32],
    ["33554432b", 32],
    [33_554_432, 32],
    [" 64m ", 64],
  ];
  for (const [limit, expected] of valid) {
    it(`reads ${JSON.stringify(limit)} as ${expected} MiB`, () => {
      assert.equal(memLimitToMib(limit), expected);
    });
  }

  for (const limit of ["", "abc", "-5m", "12x", "m", 0, "0", "0m", null, undefined, true, {}]) {
    it(`refuses ${JSON.stringify(limit) ?? "undefined"}`, () => {
      assert.throws(() => memLimitToMib(limit), /not a usable memory limit/);
    });
  }
});

describe("partialStackFloorMb", () => {
  it("adds the margin to the sum of the data stack's limits", () => {
    // postgres 256 + six Redis nodes at 32 + the init job at 32.
    assert.equal(partialStackFloorMb(composeConfig(), "data"), 256 + 6 * 32 + 32 + PARTIAL_STACK_MARGIN_MB);
    assert.equal(partialStackFloorMb(composeConfig(), "data"), 580);
  });

  it("adds the margin to the sum of the media stack's limits", () => {
    // six Redis nodes at 32 + the init job at 32 + LiveKit 256 + SIP 192.
    assert.equal(partialStackFloorMb(composeConfig(), "media"), 6 * 32 + 32 + 256 + 192 + PARTIAL_STACK_MARGIN_MB);
    assert.equal(partialStackFloorMb(composeConfig(), "media"), 772);
  });

  it("uses the limits in the compose file, so a changed limit changes the floor", () => {
    const raised = composeConfig({ postgres: { mem_limit: "512m" } });
    assert.equal(partialStackFloorMb(raised, "data"), 580 + 256);
  });

  it("ignores services outside the stack", () => {
    const heavy = composeConfig({ "voice-worker": { mem_limit: "8g" }, "api-gateway": { mem_limit: "8g" } });
    assert.equal(partialStackFloorMb(heavy, "data"), 580);
    assert.equal(partialStackFloorMb(heavy, "media"), 772);
  });

  it("rounds a fractional sum up, never down", () => {
    const fractional = composeConfig({ postgres: { mem_limit: "256513k" } }); // 250.5 MiB
    assert.equal(partialStackFloorMb(fractional, "data"), Math.ceil(250.5009765625 + 6 * 32 + 32) + 100);
  });

  it("refuses a service with no limit rather than treating it as zero", () => {
    const config = composeConfig();
    delete config.services["redis-3"].mem_limit;
    assert.throws(() => partialStackFloorMb(config, "data"), /redis-3 has no mem_limit/);
  });

  it("refuses a limit it cannot read", () => {
    const config = composeConfig({ "livekit-sip": { mem_limit: "${SIP_LIMIT}" } });
    assert.throws(() => partialStackFloorMb(config, "media"), /not a usable memory limit/);
  });

  it("refuses a stack whose service is missing from the compose file", () => {
    const config = composeConfig();
    delete config.services.postgres;
    assert.throws(() => partialStackFloorMb(config, "data"), /no service named postgres/);
  });
});

describe("planStack", () => {
  it("keeps the full stack on its fixed floor and selects everything", () => {
    const plan = planStack([], composeConfig());
    assert.equal(plan.name, "full");
    assert.equal(plan.isPartial, false);
    assert.equal(plan.floorMb, 1024);
    assert.equal(plan.floorMb, FULL_STACK_FLOOR_MB);
    assert.deepEqual(plan.services, []);
    assert.deepEqual(plan.upServices, []);
    assert.deepEqual(plan.jobs, []);
  });

  it("does not read the limits for the full stack", () => {
    assert.equal(planStack([], { services: {} }).floorMb, 1024);
  });

  it("plans the data stack with the init job run separately", () => {
    const plan = planStack(["data"], composeConfig());
    assert.equal(plan.isPartial, true);
    assert.equal(plan.floorMb, 580);
    assert.deepEqual(plan.services, ["postgres", ...REDIS_NODES, "redis-cluster-init"]);
    assert.deepEqual(plan.upServices, ["postgres", ...REDIS_NODES]);
    assert.deepEqual(plan.jobs, ["redis-cluster-init"]);
  });

  it("plans the media stack with the init job inside compose up, because LiveKit waits for it", () => {
    const plan = planStack(["media"], composeConfig());
    assert.equal(plan.floorMb, 772);
    assert.deepEqual(plan.upServices, [...REDIS_NODES, "redis-cluster-init", "livekit-server", "livekit-sip"]);
    assert.deepEqual(plan.jobs, []);
  });

  it("returns copies, so a caller cannot change the frozen definitions", () => {
    const plan = planStack(["data"], composeConfig());
    plan.services.push("extra");
    plan.jobs.push("extra");
    assert.equal(PARTIAL_STACKS.data.services.includes("extra"), false);
    assert.equal(PARTIAL_STACKS.data.jobs.includes("extra"), false);
  });

  for (const args of [["everything"], ["data", "media"], ["--skip-memory-check"], ["data", "--force"], ["__proto__"], ["DATA"]]) {
    it(`refuses ${JSON.stringify(args)}, so no switch or stray name can skip the floor`, () => {
      assert.throws(() => planStack(args, composeConfig()), /unknown stack/);
    });
  }
});
