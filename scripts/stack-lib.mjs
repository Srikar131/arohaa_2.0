// Pure helpers for scripts/stack.mjs: which services a partial stack starts and how much free
// memory it needs before it may start. Nothing here touches Docker or the disk, so the logic
// can be tested on its own (tests/stack-lib.test.mjs).

export const FULL_STACK_FLOOR_MB = 1024;

// Chief Architect ruling: a partial stack needs the sum of its services' mem_limit values plus
// this margin, which guarantees the containers fit in free memory. There is no override.
export const PARTIAL_STACK_MARGIN_MB = 100;

const REDIS_NODES = ["redis-1", "redis-2", "redis-3", "redis-4", "redis-5", "redis-6"];

// `services` lists everything a partial stack starts, so the floor covers exactly what runs.
// `jobs` are one-shot containers that no other service in the same stack waits for. Compose's
// `up --wait` expects those to stay running, so they run separately once the rest is healthy.
export const PARTIAL_STACKS = Object.freeze({
  data: Object.freeze({
    services: Object.freeze(["postgres", ...REDIS_NODES, "redis-cluster-init"]),
    jobs: Object.freeze(["redis-cluster-init"]),
  }),
  media: Object.freeze({
    services: Object.freeze([...REDIS_NODES, "redis-cluster-init", "livekit-server", "livekit-sip"]),
    jobs: Object.freeze([]),
  }),
});

const BYTES_PER_MIB = 1024 * 1024;
const BYTES_PER_UNIT = { b: 1, k: 1024, m: 1024 ** 2, g: 1024 ** 3 };

/** A Compose memory limit in MiB: "256m", "1g", "512k", or a bare number of bytes. */
export function memLimitToMib(limit) {
  const text = typeof limit === "number" ? String(limit) : typeof limit === "string" ? limit.trim() : "";
  const match = /^(\d+(?:\.\d+)?)(b|k|kb|m|mb|g|gb)?$/i.exec(text);
  const bytes = match ? Number.parseFloat(match[1]) * BYTES_PER_UNIT[(match[2] ?? "b")[0].toLowerCase()] : 0;
  if (!(bytes > 0)) {
    throw new Error(`"${limit}" is not a usable memory limit`);
  }
  return bytes / BYTES_PER_MIB;
}

function serviceMemLimitMib(config, name) {
  const service = config.services?.[name];
  if (service === undefined) {
    throw new Error(`the compose file has no service named ${name}`);
  }
  if (service.mem_limit === undefined) {
    // A missing limit must never read as zero, because that would quietly lower the floor.
    throw new Error(`service ${name} has no mem_limit (FR-14)`);
  }
  return memLimitToMib(service.mem_limit);
}

/** Free memory a partial stack needs before it may start, from the limits in the compose file. */
export function partialStackFloorMb(config, stackName) {
  const { services } = PARTIAL_STACKS[stackName];
  const totalMib = services.reduce((sum, name) => sum + serviceMemLimitMib(config, name), 0);
  return Math.ceil(totalMib) + PARTIAL_STACK_MARGIN_MB;
}

/**
 * Turns the arguments of `stack.mjs up` into what to start. No arguments means the full stack.
 * `services` and `upServices` are empty for the full stack, which starts everything.
 */
export function planStack(args, config) {
  if (args.length === 0) {
    return { name: "full", isPartial: false, floorMb: FULL_STACK_FLOOR_MB, services: [], upServices: [], jobs: [] };
  }
  const [name] = args;
  if (args.length > 1 || !Object.hasOwn(PARTIAL_STACKS, name)) {
    throw new Error(`unknown stack "${args.join(" ")}". Use one of: up, up data, up media`);
  }
  const { services, jobs } = PARTIAL_STACKS[name];
  return {
    name,
    isPartial: true,
    floorMb: partialStackFloorMb(config, name),
    services: [...services],
    upServices: services.filter((service) => !jobs.includes(service)),
    jobs: [...jobs],
  };
}
