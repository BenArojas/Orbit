import { describe, expect, it } from "vitest";
import type { EvidenceSchedule } from "@/types/ideasDiscovery";
import type { EvidenceBatch } from "@/types/marketScanner";
import { nextEvidenceRead, recordEvidenceRead } from "./evidenceSchedule";

function makeBatch(partial: Partial<EvidenceBatch>): EvidenceBatch {
  return {
    connection_id: "c1",
    snapshot_id: "s1",
    checked_at: "2026-12-22T15:00:00Z",
    session_date: "2026-12-22",
    posture: "selective",
    rules_revision: "r1",
    leader_revision: "l1",
    items: [],
    errors: [],
    ...partial,
  };
}

describe("evidenceSchedule", () => {
  it("prioritizes paced retries and visible rows in foreground without starving offscreen rows", () => {
    const schedule = new Map<number, EvidenceSchedule>([
      [1, { attempted: 100, due: 100, backgroundDue: 100 }],
      [2, { attempted: 200, due: 100, backgroundDue: 100, paced: true }],
      [3, { attempted: 300, due: 100, backgroundDue: 100 }],
      [4, { attempted: 50, due: 100, backgroundDue: 100 }],
    ]);
    const fg = nextEvidenceRead([1, 2, 3, 4], schedule, [3, 1], false, 500);
    expect(fg.ids).toEqual([2, 3, 4]);
    expect(fg.wait).toBe(0);

    const bg = nextEvidenceRead([1, 2, 3, 4], schedule, [3, 1], true, 500);
    expect(bg.ids).toEqual([2, 4, 1]);
  });

  it("computes separate foreground and background renewal deadlines and handles errors", () => {
    const now = Date.parse("2026-12-22T15:00:00Z");
    const validUntil = new Date(now + 60_000).toISOString();
    const schedule = new Map<number, EvidenceSchedule>();
    const batch = makeBatch({
      items: [
        { conid: 10, valid_until: validUntil, missing: [] } as unknown as EvidenceBatch["items"][number],
        { conid: 11, valid_until: validUntil, missing: ["quote"] } as unknown as EvidenceBatch["items"][number],
      ],
      errors: [
        { conid: 12, code: "history_budget_exceeded", retry_after_ms: 4_000 },
        { conid: 13, code: "not_in_universe" },
      ],
    });
    recordEvidenceRead(schedule, batch, [10, 11, 12, 13], now);

    expect(schedule.get(10)).toEqual({ attempted: now, due: now + 20_000, backgroundDue: now + 36_000 });
    expect(schedule.get(11)).toEqual({ attempted: now, due: now + 8_000, backgroundDue: now + 36_000 });
    expect(schedule.get(12)).toEqual({ attempted: now, due: now + 4_000, backgroundDue: now + 4_000, paced: true });
    expect(schedule.get(13)).toEqual({ attempted: now, due: Infinity, backgroundDue: Infinity, paced: false });

    const waiting = nextEvidenceRead([10], schedule, [10], true, now + 25_000);
    expect(waiting).toEqual({ ids: [], wait: 11_000 });
    const foregroundDue = nextEvidenceRead([10], schedule, [10], false, now + 25_000);
    expect(foregroundDue).toEqual({ ids: [10], wait: 0 });
  });
});
