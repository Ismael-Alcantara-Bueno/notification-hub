"""Auto-discovery: every module in this package is imported, so a new channel
is just a new file decorated with @registry.register. No core change needed."""
import importlib
import pkgutil

from app.channels.base import Notifier, NotifierRegistry, registry

for _m in pkgutil.iter_modules(__path__):
    if _m.name != "base":
        importlib.import_module(f"{__name__}.{_m.name}")

__all__ = ["Notifier", "NotifierRegistry", "registry"]
