## Code Structure & Modularity Rules
- **File size limit:** Keep every source file under 800 lines. If a file approaches 800 lines, split it into smaller, focused modules before adding new logic.
- **Function size limit:** Keep functions under 40 lines with a single clear responsibility.
- **Separation of concerns:** Never mix UI components, business logic, API/database calls, and type definitions in the same file.
- **Directory pattern:** Place shared types in `types/`, data fetching in `services/` or `api/`, pure logic in `utils/` or `domain/`, and UI in `components/`.
- **Avoid catch-all files:** Do not create generic `helpers.ts` or `utils.ts` dumping grounds; name files after the specific domain concept they handle (e.g., `invoiceCalculator.ts`).

Break every feature into two distinct turns:
Design turn: "Propose the exact file tree, responsibility of each file, and public type signatures/interfaces for this feature. Do not write any implementation code yet."

Build turn: "Approved. Implement each file one by one following that exact structure."