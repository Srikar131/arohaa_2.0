import { relayToWorker } from "@/lib/relay";

export const dynamic = "force-dynamic";

export const GET = () => relayToWorker("/lab/options");
