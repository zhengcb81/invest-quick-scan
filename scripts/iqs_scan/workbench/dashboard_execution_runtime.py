"""Process and inspection state owned by one workbench deployment."""

from threading import RLock


class ExecutionRuntime:
    """Bundle registry views share this owner without copying handles or locks."""

    __slots__ = ("lock", "processes", "owner_snapshots")

    def __init__(self):
        self.lock = RLock()
        self.processes = {}
        self.owner_snapshots = {}
