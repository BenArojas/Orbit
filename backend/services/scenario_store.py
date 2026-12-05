"""SQLite persistence mixin for Scenario Trees and conditional sub-plan nodes."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4


class ScenarioStore:
    def _insert_node_sync(self, tree_id: str, parent_id: str | None, branch: dict, stamp: str) -> str:
        if parent_id is not None:
            parent = self._fetchone("SELECT tree_id FROM scenario_nodes WHERE id=?", (parent_id,))
            if parent is None or parent["tree_id"] != tree_id:
                raise ValueError("Parent node does not belong to this scenario tree")
        node_id = str(uuid4())
        self._conn.execute(
            "INSERT INTO scenario_nodes VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ready', ?)",
            (
                node_id, tree_id, parent_id, branch["plan_id"], branch["label"],
                branch.get("branch_kind", "conditional"),
                str(branch["trigger_price"]) if branch.get("trigger_price") is not None else None,
                branch.get("trigger_condition"), stamp,
            ),
        )
        return node_id

    async def create_scenario_tree(
        self, *, name: str, underlying_conid: int, underlying_symbol: str,
        primary_plan_id: str, primary_label: str, branches: list[dict], now: datetime | None = None,
    ) -> dict:
        stamp = (now or datetime.now(timezone.utc)).isoformat()
        tree_id = str(uuid4())

        def write() -> dict:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                self._conn.execute(
                    "INSERT INTO scenario_trees VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (tree_id, primary_plan_id, name, underlying_conid, underlying_symbol.upper(), stamp, stamp),
                )
                root_id = self._insert_node_sync(
                    tree_id, None, {"plan_id": primary_plan_id, "label": primary_label, "branch_kind": "primary"}, stamp
                )
                for branch in branches:
                    self._insert_node_sync(tree_id, branch.get("parent_node_id") or root_id, branch, stamp)
                self._conn.commit()
                return self._load_tree_sync(tree_id)
            except BaseException:
                self._conn.rollback()
                raise

        return await self._run_write(write)

    async def add_scenario_branch(self, tree_id: str, branch: dict, *, now: datetime | None = None) -> dict:
        stamp = (now or datetime.now(timezone.utc)).isoformat()

        def write() -> dict:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
                if self._fetchone("SELECT id FROM scenario_trees WHERE id=?", (tree_id,)) is None:
                    raise KeyError("Scenario tree not found")
                parent_id = branch.get("parent_node_id")
                if parent_id is None:
                    root = self._fetchone("SELECT id FROM scenario_nodes WHERE tree_id=? AND parent_node_id IS NULL", (tree_id,))
                    parent_id = root["id"] if root else None
                self._insert_node_sync(tree_id, parent_id, branch, stamp)
                self._conn.execute("UPDATE scenario_trees SET updated_at=? WHERE id=?", (stamp, tree_id))
                self._conn.commit()
                return self._load_tree_sync(tree_id)
            except BaseException:
                self._conn.rollback()
                raise

        return await self._run_write(write)

    async def scenario_tree(self, tree_id: str) -> dict | None:
        return await self._run_read(lambda: self._load_tree_sync(tree_id))

    async def scenario_trees(self) -> list[dict]:
        def read() -> list[dict]:
            rows = self._fetchall("SELECT id FROM scenario_trees ORDER BY created_at DESC")
            return [tree for row in rows if (tree := self._load_tree_sync(row["id"])) is not None]
        return await self._run_read(read)

    async def delete_scenario_tree(self, tree_id: str) -> bool:
        def write() -> bool:
            with self._conn:
                return self._conn.execute("DELETE FROM scenario_trees WHERE id=?", (tree_id,)).rowcount > 0
        return await self._run_write(write)

    def _load_tree_sync(self, tree_id: str) -> dict | None:
        tree = self._fetchone("SELECT * FROM scenario_trees WHERE id=?", (tree_id,))
        if tree is None:
            return None
        nodes = self._fetchall("SELECT * FROM scenario_nodes WHERE tree_id=? ORDER BY rowid ASC", (tree_id,))
        return {**tree, "nodes": nodes}
