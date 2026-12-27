import { afterEach, describe, expect, it, vi } from "vitest";
import { type ConnectionMode, type EventSourceLike, StateStreamClient } from "../api/stream";
import type { StateSnapshot } from "../api/types";

class FakeEventSource implements EventSourceLike {
  onopen: ((ev: Event) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  closed = false;
  private listeners = new Map<string, EventListener[]>();

  addEventListener(type: string, listener: EventListener): void {
    const arr = this.listeners.get(type) ?? [];
    arr.push(listener);
    this.listeners.set(type, arr);
  }

  emit(type: string, data: unknown): void {
    const ev = new MessageEvent(type, { data: JSON.stringify(data) });
    for (const cb of this.listeners.get(type) ?? []) {
      cb(ev);
    }
  }

  close(): void {
    this.closed = true;
  }
}

describe("StateStreamClient", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("handles SSE snapshot and state_changed pushes", () => {
    const fakeEs = new FakeEventSource();
    const snaps: StateSnapshot[] = [];
    const modes: ConnectionMode[] = [];

    const client = new StateStreamClient({
      getVersion: () => 1,
      onSnapshot: (s) => snaps.push(s),
      onModeChange: (m) => modes.push(m),
      eventSourceFactory: () => fakeEs,
    });

    client.start();
    fakeEs.onopen?.(new Event("open"));
    fakeEs.emit("snapshot", { event: "snapshot", version: 1, snapshot: { version: 1 } });
    fakeEs.emit("state_changed", { event: "state_changed", version: 2, snapshot: { version: 2 } });

    expect(modes).toContain("sse");
    expect(snaps.map((s) => s.version)).toEqual([1, 2]);
    client.close();
    expect(fakeEs.closed).toBe(true);
  });

  it("falls back to non-reentrant polling on SSE error and stops on recovery", async () => {
    vi.useFakeTimers();
    const fakeEs = new FakeEventSource();
    const snaps: number[] = [];
    const modes: ConnectionMode[] = [];
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ version: 5 }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const client = new StateStreamClient({
      pollIntervalMs: 500,
      getVersion: () => 4,
      onSnapshot: (s) => snaps.push(Number(s.version)),
      onModeChange: (m) => modes.push(m),
      eventSourceFactory: () => fakeEs,
      fetchImpl: fetchMock as unknown as typeof fetch,
    });

    client.start();
    fakeEs.onerror?.(new Event("error"));
    expect(modes[modes.length - 1]).toBe("polling");

    await vi.advanceTimersByTimeAsync(550);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(snaps).toEqual([5]);

    // SSE recovers -> polling stops
    fakeEs.onopen?.(new Event("open"));
    expect(modes[modes.length - 1]).toBe("sse");
    await vi.advanceTimersByTimeAsync(2000);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    client.close();
  });
});
