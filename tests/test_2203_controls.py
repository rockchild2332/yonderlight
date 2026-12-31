# -*- coding: utf-8 -*-
"""v2.20.3 input regression gates (isolated, no real settings/network)."""
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

with tempfile.TemporaryDirectory(prefix="echo2203_controls_") as folder:
    os.environ["WP_DATA_DIR"] = str(Path(folder) / "data")
    os.environ["APPDATA"] = str(Path(folder) / "appdata")
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
    import tkinter as tk
    from wp_controls import MiniStepper, RoundedButton, SegmentedControl
    from wp_widgets import FlatButton
    from wp_settings_view import SettingsController, _thin_btn
    import wp_settings
    from wp_i18n import set_lang

    root = tk.Tk()
    root.withdraw()
    try:
        button_hits = []
        button = RoundedButton(root, text="Action",
                               command=lambda: button_hits.append(button._pressed))
        inside = SimpleNamespace(x=5, y=5)
        outside = SimpleNamespace(x=-1, y=5)
        button._on_press(inside)
        assert button._pressed and not button_hits, "press invoked command"
        button._on_release(outside)
        assert not button._pressed and not button_hits, "release outside invoked"
        button._on_press(inside)
        button._on_leave()
        button._on_release(inside)
        assert not button_hits, "cancelled drag invoked"
        button._on_press(inside)
        button._on_release(inside)
        assert button_hits == [False], "release did not reset pressed before callback"
        button._on_release(inside)
        assert button_hits == [False], "orphan release invoked"
        button._on_press(inside)
        button.set_enabled(False)
        button._on_release(inside)
        assert button_hits == [False], "disabled release invoked"
        button.set_enabled(True)
        button._on_focus_in()
        assert button._focused and int(button.cget("highlightthickness")) == 0
        key = SimpleNamespace(keysym="space")
        button._on_key_press(key)
        button._on_key_press(key)
        assert button_hits == [False], "keyboard repeat invoked early"
        button._on_key_release(key)
        assert button_hits == [False, False]
        button._on_key_press(key)
        button._on_focus_out()
        button._on_key_release(key)
        assert button_hits == [False, False], "keyboard action fired after focus loss"
        legacy = FlatButton(root, "Legacy", lambda: None)
        assert isinstance(legacy, RoundedButton) and legacy.cget("text") == "Legacy"
        assert legacy._border is not None and callable(legacy._command)
        thin = _thin_btn(root, "Thin", lambda: None)
        assert thin.cget("variant") == "secondary" and thin._border is not None

        segment_hits = []
        segment = SegmentedControl(root, [("automatic", "Automatic"), ("direct", "Direct")],
                                   value="automatic", on_change=segment_hits.append)
        segment._set_focus(True)
        assert int(segment.cget("highlightthickness")) == 0
        segment._on_key_step(1)
        assert segment.get_value() == "direct" and segment_hits == ["direct"]
        segment.set_enabled(False)
        segment._on_key_step(-1)
        assert segment.get_value() == "direct" and segment_hits == ["direct"]

        changes = []
        var = tk.IntVar(root, 5)
        step = MiniStepper(root, variable=var, from_=0, to=10,
                           on_commit=changes.append)
        wheel = SimpleNamespace(delta=120)
        assert step._on_wheel(wheel) is None and var.get() == 5 and not changes
        step._on_focus_in()
        assert step._on_wheel(wheel) == "break" and var.get() == 6 and changes == [6]
        step.set_enabled(False)
        assert step._on_wheel(wheel) is None and var.get() == 6 and changes == [6]

        strict = MiniStepper(root, from_=0, to=23, strict=True)
        strict.set(8)
        strict.entry.delete(0, "end")
        strict.entry.insert(0, "25")
        strict._on_focus_out()
        assert strict.entry.get() == "25" and strict._last_valid == 8

        # A previous warning is cleared using its actual displayed value,
        # never by comparing the label to a hardcoded Chinese sentence.
        host = SimpleNamespace(st={}, _set_status=lambda text: None)
        controller = SettingsController(host)
        lab = tk.Label(root, text="")
        controller._favio_status = lab
        state = {"warning": "主档已保存，但备份更新失败"}
        with patch.object(wp_settings, "settings_backup_warning",
                          side_effect=lambda: state["warning"]):
            set_lang("en")
            controller._apply_bak_warning()
            assert lab.cget("text") == "Settings saved, but the backup could not be updated"
            state["warning"] = ""
            controller._apply_bak_warning()
            assert lab.cget("text") == "", "English warning stuck"
            set_lang("zh")
            state["warning"] = "主档已保存，但备份更新失败"
            controller._apply_bak_warning()
            assert lab.cget("text") == state["warning"]
            state["warning"] = ""
            lab.configure(text="新消息")
            controller._apply_bak_warning()
            assert lab.cget("text") == "新消息", "clearing warning erased unrelated message"
    finally:
        root.destroy()
print("PASS 2.20.3 control interaction, schedule and bilingual backup warning")
