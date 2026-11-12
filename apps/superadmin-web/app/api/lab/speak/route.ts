import { relayToWorker } from "@/lib/relay";

export const POST = (request: Request) => relayToWorker("/lab/speak", request);
