"""Dashboards: workspaces, saved dashboards and their charts. The models are in ``models``."""
from nl2sql.dashboards.models import Dashboard, TileRun
from nl2sql.dashboards.store import DashboardStore

__all__ = ["Dashboard", "DashboardStore", "TileRun"]
