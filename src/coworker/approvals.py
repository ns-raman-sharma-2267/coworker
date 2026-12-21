"""Pending command approvals: an agent run blocks on `wait` until the user decides in the UI."""

import threading
import time
import uuid

APPROVAL_TIMEOUT = 300.0


class Broker:
    def __init__(self):
        self._lock = threading.Lock()
        self._items = {}

    def request(self, project_id, command, reason="", notify=None):
        item = {
            "id": str(uuid.uuid4()), "projectId": project_id, "command": command, "reason": reason,
            "createdAt": time.time(), "decision": None, "remember": False, "event": threading.Event(),
        }
        with self._lock:
            self._items[item["id"]] = item
        if notify:
            notify(self.public(item))
        return item

    def wait(self, item, timeout=APPROVAL_TIMEOUT):
        """-> 'allow' | 'deny'. A timeout counts as deny and removes the item."""
        item["event"].wait(timeout)
        with self._lock:
            self._items.pop(item["id"], None)
        return item["decision"] or "deny"

    def decide(self, approval_id, decision, remember=False):
        with self._lock:
            item = self._items.get(approval_id)
        if item is None or item["decision"] is not None:
            return None
        item["decision"] = "allow" if decision == "allow" else "deny"
        item["remember"] = bool(remember) and item["decision"] == "allow"
        item["event"].set()
        return self.public(item)

    def pending(self, project_id):
        with self._lock:
            items = [i for i in self._items.values() if i["projectId"] == project_id and i["decision"] is None]
        return [self.public(i) for i in sorted(items, key=lambda i: i["createdAt"])]

    @staticmethod
    def public(item):
        return {k: item[k] for k in ("id", "projectId", "command", "reason", "createdAt")}
