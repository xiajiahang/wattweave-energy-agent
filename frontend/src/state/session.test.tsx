import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { getPlants, getThreads, createThread } = vi.hoisted(() => ({
  getPlants: vi.fn(),
  getThreads: vi.fn(),
  createThread: vi.fn(),
}));
vi.mock("../api/client", () => ({ getPlants, getThreads, createThread }));

import { useSession } from "./session";

const PLANTS = [
  { plantId: "p1", name: "电站一", timezone: "Asia/Shanghai" },
  { plantId: "p2", name: "电站二", timezone: "Asia/Shanghai" },
];

describe("useSession", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getPlants.mockResolvedValue(PLANTS);
    getThreads.mockResolvedValue([]);
  });

  it("loads plants and eagerly creates a conversation for the first plant", async () => {
    createThread.mockResolvedValue({ thread_id: "plant:p1:user:u1:s:a" });
    const { result } = renderHook(() => useSession());
    await waitFor(() => expect(result.current.activeThreadId).toBe("plant:p1:user:u1:s:a"));
    expect(result.current.activePlantId).toBe("p1");
  });

  it("switching plant invalidates the thread and creates a new one", async () => {
    createThread.mockResolvedValueOnce({ thread_id: "plant:p1:user:u1:s:a" });
    createThread.mockResolvedValueOnce({ thread_id: "plant:p2:user:u1:s:b" });
    const { result } = renderHook(() => useSession());
    await waitFor(() => expect(result.current.activeThreadId).toBe("plant:p1:user:u1:s:a"));

    act(() => result.current.setActivePlantId("p2"));
    await waitFor(() => expect(result.current.activeThreadId).toBe("plant:p2:user:u1:s:b"));
    expect(createThread).toHaveBeenLastCalledWith("p2");
  });

  it("restores the most recent thread for the plant after refresh", async () => {
    getThreads.mockResolvedValue([
      { threadId: "plant:p1:user:u1:s:new", plantId: "p1", createdAt: "t2" },
      { threadId: "plant:p1:user:u1:s:old", plantId: "p1", createdAt: "t1" },
    ]);
    const { result } = renderHook(() => useSession());
    await waitFor(() =>
      expect(result.current.activeThreadId).toBe("plant:p1:user:u1:s:new")
    );
    expect(createThread).not.toHaveBeenCalled();
  });

  it("selects only a listed thread belonging to the active plant", async () => {
    getThreads.mockResolvedValue([
      { threadId: "new", plantId: "p1", createdAt: "2026-09-29T09:00:00Z" },
      { threadId: "old", plantId: "p1", createdAt: "2026-09-28T09:00:00Z" },
      { threadId: "other", plantId: "p2", createdAt: "2026-09-29T09:00:00Z" },
    ]);
    const { result } = renderHook(() => useSession());
    await waitFor(() => expect(result.current.activeThreadId).toBe("new"));
    act(() => result.current.selectThread("old"));
    expect(result.current.activeThreadId).toBe("old");
    act(() => result.current.selectThread("other"));
    expect(result.current.activeThreadId).toBe("old");
  });

  it("surfaces service errors", async () => {
    getPlants.mockRejectedValue(new Error("502"));
    const { result } = renderHook(() => useSession());
    await waitFor(() => expect(result.current.serviceError).toContain("502"));
  });
});
