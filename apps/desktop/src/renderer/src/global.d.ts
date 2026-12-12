import type { LlaBridge } from "../../shared/ipc";
declare global { interface Window { lla?: LlaBridge } }
export {};
