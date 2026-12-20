import os
import subprocess
import threading
import time

from loguru import logger as log

from GtkHelper.ComboRow import SimpleComboRowItem
from GtkHelper.GenerativeUI.ComboRow import ComboRow
from GtkHelper.GenerativeUI.EntryRow import EntryRow
from src.backend.PluginManager.ActionBase import ActionBase

UPDATE_INTERVAL = 10 # seconds


class Disk(ActionBase):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.has_configuration = True

        self.next_update: float = 0
        self.update_lock = threading.Lock()

        self.path_row = EntryRow(
            action_core=self,
            var_name="path",
            default_value="/",
            title=self.plugin_base.lm.get("actions.disk.path.title"),
            on_change=self.on_setting_changed
        )

        self.value_row = ComboRow(
            action_core=self,
            var_name="value",
            default_value="percent",
            items=[
                SimpleComboRowItem("percent", self.plugin_base.lm.get("actions.disk.value.percent")),
                SimpleComboRowItem("used", self.plugin_base.lm.get("actions.disk.value.used")),
                SimpleComboRowItem("free", self.plugin_base.lm.get("actions.disk.value.free"))
            ],
            title=self.plugin_base.lm.get("actions.disk.value.title"),
            on_change=self.on_setting_changed
        )

    def on_ready(self):
        threading.Thread(target=self.update, daemon=True, name="DiskUsage").start()

    def on_tick(self):
        if time.monotonic() >= self.next_update:
            self.update()

    def on_setting_changed(self, widget, new_value, old_value):
        # Let the next tick do the update to not block the ui
        self.next_update = 0

    def update(self):
        if not self.update_lock.acquire(blocking=False):
            # Ticks keep coming while a slow (network) file system is being queried
            return

        try:
            self.next_update = time.monotonic() + UPDATE_INTERVAL
            self.set_center_label(text=self.get_text(), font_size=24)
        finally:
            self.update_lock.release()

    def get_text(self) -> str:
        path = os.path.expanduser(self.path_row.get_value() or "/")
        try:
            used, free = get_disk_usage(path)
        except Exception as e:
            log.error(f"Could not get the disk usage of {path}: {e}")
            return "N/A"

        value = self.value_row.get_value()
        if value == "used":
            return format_size(used)
        if value == "free":
            return format_size(free)

        # Space reserved for root is neither used nor free, this matches the output of df
        total = used + free
        return f"{round(used / total * 100)}%" if total > 0 else "N/A"


def get_disk_usage(path: str) -> tuple[int, int]:
    """
    Returns the used and the free bytes of the file system containing the given path
    """
    if is_in_flatpak():
        # The sandbox has its own root file system
        result = subprocess.run(["flatpak-spawn", "--host", "stat", "-f", "-c", "%S %b %f %a", "--", path],
                                capture_output=True, text=True, timeout=10, check=True)
        block_size, blocks, blocks_free, blocks_available = map(int, result.stdout.split())
    else:
        stats = os.statvfs(path)
        block_size, blocks, blocks_free, blocks_available = stats.f_frsize, stats.f_blocks, stats.f_bfree, stats.f_bavail

    return (blocks - blocks_free) * block_size, blocks_available * block_size


def format_size(size: float) -> str:
    """
    Formats the size like df -h, with at most four characters to fit on a key
    """
    for unit in ["B", "K", "M", "G", "T"]:
        if round(size) < 1000:
            break
        size /= 1024
    else:
        unit = "P"

    return f"{size:.1f}{unit}" if 0 < size < 9.95 else f"{round(size)}{unit}"


def is_in_flatpak() -> bool:
    return os.path.isfile('/.flatpak-info')
