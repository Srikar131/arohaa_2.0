import { relayToWorker } from "@/lib/relay";

// Writing an employee can take the model half a minute, and a second try when its answer is not JSON.
export const POST = (request: Request) => relayToWorker("/lab/frame-employee", request, 100000);
