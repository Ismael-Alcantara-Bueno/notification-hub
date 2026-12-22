import importlib
import pkgutil

from app.events.base import EventRegistry, event, events

for _m in pkgutil.iter_modules(__path__):
    if _m.name != "base":
        importlib.import_module(f"{__name__}.{_m.name}")

__all__ = ["EventRegistry", "event", "events"]
