import { relayToWorker } from "@/lib/relay";

// The phone rings for up to half a minute before the worker answers this request.
export const POST = (request: Request) => relayToWorker("/call/owner", request, 50000);
