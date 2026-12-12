/** Extension offscreen-document module (A3.3). */
export interface OffscreenModule {
  id: string;
  onStart(stream: MediaStream | null): void | Promise<void>;
  onMessage(msg: unknown): unknown | Promise<unknown>;
  onStop(): void | Promise<void>;
}

export abstract class BaseOffscreenModule implements OffscreenModule {
  abstract readonly id: string;
  running = false;
  async onStart(_stream: MediaStream | null): Promise<void> {
    this.running = true;
  }
  async onMessage(_msg: unknown): Promise<unknown> {
    return undefined;
  }
  async onStop(): Promise<void> {
    this.running = false;
  }
}

export class EchoOffscreenModule extends BaseOffscreenModule {
  readonly id = "echo";
  stream: MediaStream | null = null;
  readonly messages: unknown[] = [];
  override async onStart(stream: MediaStream | null): Promise<void> {
    this.stream = stream;
    await super.onStart(stream);
  }
  override async onMessage(msg: unknown): Promise<unknown> {
    this.messages.push(msg);
    return msg;
  }
  override async onStop(): Promise<void> {
    this.stream = null;
    await super.onStop();
  }
}
