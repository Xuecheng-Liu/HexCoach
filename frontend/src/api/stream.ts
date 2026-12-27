import type { StateEventPayload, StateSnapshot } from "./types";

export type ConnectionMode = "connecting" | "sse" | "polling";

export interface EventSourceLike {
  onopen: ((ev: Event) => void) | null;
  onerror: ((ev: Event) => void) | null;
  addEventListener(type: string, listener: EventListener): void;
  close(): void;
}

export interface StateStreamOptions {
  url?: string;
  pollIntervalMs?: number;
  getVersion: () => number;
  onSnapshot: (snap: StateSnapshot) => void;
  onModeChange: (mode: ConnectionMode) => void;
  eventSourceFactory?: (url: string) => EventSourceLike;
  fetchImpl?: typeof fetch;
}

const SSE_EVENT_TYPES = [
  "snapshot",
  "state_changed",
  "ocr_update",
  "ocr_window",
  "riot_poll",
  "ai_updated",
  "preset_loaded",
  "augment_picked",
  "data_sync_started",
  "data_sync_done",
  "data_sync_error",
  "voice_build_started",
  "voice_build_stopped",
  "vision_scan",
  "vision_upload",
  "vision_paste",
] as const;

export class StateStreamClient {
  private readonly url: string;
  private readonly pollIntervalMs: number;
  private readonly getVersion: () => number;
  private readonly onSnapshot: (snap: StateSnapshot) => void;
  private readonly onModeChange: (mode: ConnectionMode) => void;
  private readonly eventSourceFactory: (url: string) => EventSourceLike;
  private readonly fetchImpl: typeof fetch;

  private es: EventSourceLike | null = null;
  private pollTimer: ReturnType<typeof setTimeout> | null = null;
  private pollInFlight = false;
  private closed = false;
  private mode: ConnectionMode = "connecting";

  constructor(opts: StateStreamOptions) {
    this.url = opts.url ?? "/api/events?include_snapshot=true";
    this.pollIntervalMs = opts.pollIntervalMs ?? 1000;
    this.getVersion = opts.getVersion;
    this.onSnapshot = opts.onSnapshot;
    this.onModeChange = opts.onModeChange;
    this.eventSourceFactory = opts.eventSourceFactory ?? ((u) => new EventSource(u));
    this.fetchImpl = opts.fetchImpl ?? fetch.bind(globalThis);
  }

  start(): void {
    if (this.closed || this.es) return;
    this.setMode("connecting");
    try {
      const es = this.eventSourceFactory(this.url);
      this.es = es;

      es.onopen = () => {
        if (this.closed) return;
        this.stopPollingFallback();
        this.setMode("sse");
      };

      es.onerror = () => {
        if (this.closed) return;
        this.setMode("polling");
        this.startPollingFallback();
      };

      const handleEvent: EventListener = (ev) => {
        if (this.closed) return;
        const raw = (ev as MessageEvent).data;
        if (typeof raw !== "string" || !raw) return;
        try {
          const payload = JSON.parse(raw) as StateEventPayload;
          if (payload.snapshot) {
            this.stopPollingFallback();
            this.setMode("sse");
            this.onSnapshot(payload.snapshot as unknown as StateSnapshot);
          }
        } catch {
          // ignore malformed SSE frame
        }
      };

      for (const evtType of SSE_EVENT_TYPES) {
        es.addEventListener(evtType, handleEvent);
      }
    } catch {
      this.setMode("polling");
      this.startPollingFallback();
    }
  }

  close(): void {
    this.closed = true;
    this.stopPollingFallback();
    if (this.es) {
      try {
        this.es.close();
      } catch {
        // ignore close error
      }
      this.es = null;
    }
  }

  private setMode(next: ConnectionMode): void {
    if (this.mode !== next) {
      this.mode = next;
      this.onModeChange(next);
    }
  }

  private startPollingFallback(): void {
    if (this.closed || this.pollTimer !== null) return;
    const tick = async () => {
      this.pollTimer = null;
      if (this.closed || this.mode !== "polling") return;
      if (!this.pollInFlight) {
        this.pollInFlight = true;
        try {
          const resp = await this.fetchImpl(`/api/state?since_version=${this.getVersion()}`);
          if (resp.ok) {
            const data = (await resp.json()) as StateSnapshot | { unchanged?: boolean };
            if (data && !("unchanged" in data && data.unchanged)) {
              this.onSnapshot(data as StateSnapshot);
            }
          }
        } catch {
          // ignore transient network failure during fallback polling
        } finally {
          this.pollInFlight = false;
        }
      }
      if (!this.closed && this.mode === "polling") {
        this.pollTimer = setTimeout(tick, this.pollIntervalMs);
      }
    };
    this.pollTimer = setTimeout(tick, this.pollIntervalMs);
  }

  private stopPollingFallback(): void {
    if (this.pollTimer !== null) {
      clearTimeout(this.pollTimer);
      this.pollTimer = null;
    }
  }
}
