#!/usr/bin/env python3
"""
Audio Trimmer - a simple, screen-reader-friendly MP3 trimmer in wxPython.

What it does:
  - Loads an MP3 and plays it back.
  - Left Arrow rewinds 5 seconds, Right Arrow fast-forwards 5 seconds.
    (Hold Shift with an arrow for 10 seconds.)
  - Left Bracket [ sets the start of the selection at the current position.
  - Right Bracket ] sets the end of the selection at the current position.
  - Preview Selection plays ONLY the section between [ and ], so you
    can hear it before trimming.
  - Trim and Save keeps ONLY the section between [ and ] and deletes
    everything else, saving the result as a new MP3 file.

Requirements:
  - Python 3
  - wxPython:  pip install wxPython
  - For trimming, one of these:
      * ffmpeg installed and on your PATH (recommended), OR
      * pydub installed (pip install pydub) - pydub also needs ffmpeg.

Playback uses wx.media.MediaCtrl, which is built into wxPython, so no
extra player is needed.

Keyboard shortcuts:
  Ctrl+O        Open an MP3 file
  Space         Play / Pause (works anywhere in the window, even
                when a button has focus; use Enter to press a
                focused button instead)
  Left Arrow    Rewind 5 seconds (Shift+Left = 10 seconds)
  Right Arrow   Fast-forward 5 seconds (Shift+Right = 10 seconds)
  [             Set selection start
  ]             Set selection end
  P             Preview selection (play only between [ and ])
  Ctrl+S        Trim and Save (keep only the selection)
"""

import os
import shutil
import subprocess
import sys

import wx
import wx.media


def format_time(milliseconds):
    """Turn milliseconds into a friendly m:ss string, e.g. 1:05."""
    if milliseconds is None or milliseconds < 0:
        milliseconds = 0
    total_seconds = int(milliseconds // 1000)
    minutes = total_seconds // 60
    seconds = total_seconds % 60
    hours = minutes // 60
    if hours:
        return f"{hours}:{minutes % 60:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def format_time_spoken(milliseconds):
    """A spoken-friendly version, e.g. '1 minute 5 seconds'."""
    if milliseconds is None or milliseconds < 0:
        milliseconds = 0
    total_seconds = int(round(milliseconds / 1000))
    minutes, seconds = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if minutes:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    parts.append(f"{seconds} second{'s' if seconds != 1 else ''}")
    return " ".join(parts)


def trim_with_ffmpeg(input_path, output_path, start_ms, end_ms):
    """Trim with ffmpeg. Returns (True, '') or (False, error_message)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False, "ffmpeg was not found on this computer."
    start_s = start_ms / 1000.0
    end_s = end_ms / 1000.0
    # Re-encode to MP3 so the cut is accurate to the millisecond.
    cmd = [
        ffmpeg, "-y",
        "-ss", f"{start_s:.3f}",
        "-to", f"{end_s:.3f}",
        "-i", input_path,
        "-vn",
        "-codec:a", "libmp3lame",
        "-q:a", "2",
        output_path,
    ]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=300,
        )
    except Exception as exc:  # noqa: BLE001 - report any launch failure
        return False, f"Could not run ffmpeg: {exc}"
    if result.returncode != 0 or not os.path.exists(output_path):
        detail = (result.stderr or "").strip().splitlines()
        tail = detail[-1] if detail else "unknown error"
        return False, f"ffmpeg failed: {tail}"
    return True, ""


def trim_with_pydub(input_path, output_path, start_ms, end_ms):
    """Trim with pydub. Returns (True, '') or (False, error_message)."""
    try:
        from pydub import AudioSegment
    except ImportError:
        return False, "pydub is not installed."
    try:
        audio = AudioSegment.from_mp3(input_path)
        audio[start_ms:end_ms].export(output_path, format="mp3")
    except Exception as exc:  # noqa: BLE001
        return False, f"pydub failed: {exc}"
    return True, ""


def trim_audio(input_path, output_path, start_ms, end_ms):
    """Try ffmpeg first, then pydub. Returns (ok, error_message)."""
    ok, err = trim_with_ffmpeg(input_path, output_path, start_ms, end_ms)
    if ok:
        return True, ""
    ok2, err2 = trim_with_pydub(input_path, output_path, start_ms, end_ms)
    if ok2:
        return True, ""
    message = (
        "Trimming needs ffmpeg installed on this computer.\n\n"
        "Install ffmpeg, make sure it is on your PATH, and try again.\n\n"
        f"Details: {err} {err2}"
    )
    return False, message


class AudioTrimmerFrame(wx.Frame):
    def __init__(self):
        super().__init__(
            None, title="Audio Trimmer", size=(620, 460),
        )
        self.file_path = None
        self.duration_ms = 0
        self.selection_start_ms = None
        self.selection_end_ms = None
        self.is_playing = False
        self.preview_active = False

        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        # --- File info (readable by a screen reader) ---
        self.file_label = wx.StaticText(panel, label="No file loaded.")
        sizer.Add(self.file_label, 0, wx.ALL | wx.EXPAND, 8)

        self.position_label = wx.StaticText(
            panel, label="Position: 0:00 of 0:00"
        )
        sizer.Add(self.position_label, 0, wx.LEFT | wx.RIGHT, 8)

        self.selection_label = wx.StaticText(
            panel,
            label="Selection: not set. Press left bracket to set the "
                   "start, and right bracket to set the end.",
        )
        sizer.Add(self.selection_label, 0, wx.ALL | wx.EXPAND, 8)

        # --- Buttons: every action is a real, focusable button ---
        # Row 1: file + playback
        row1 = wx.BoxSizer(wx.HORIZONTAL)
        self.open_btn = wx.Button(panel, label="&Open MP3 (Ctrl+O)")
        self.play_btn = wx.Button(panel, label="&Play / Pause (Space)")
        self.stop_btn = wx.Button(panel, label="S&top")
        row1.Add(self.open_btn, 0, wx.RIGHT, 6)
        row1.Add(self.play_btn, 0, wx.RIGHT, 6)
        row1.Add(self.stop_btn, 0)
        sizer.Add(row1, 0, wx.ALL, 8)

        # Row 2: seek - buttons instead of a slider, for screen readers
        row2 = wx.BoxSizer(wx.HORIZONTAL)
        self.rewind_btn = wx.Button(
            panel, label="&Rewind 5 seconds (Left Arrow)"
        )
        self.forward_btn = wx.Button(
            panel, label="&Fast Forward 5 seconds (Right Arrow)"
        )
        row2.Add(self.rewind_btn, 0, wx.RIGHT, 6)
        row2.Add(self.forward_btn, 0)
        sizer.Add(row2, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # Row 3: selection
        row3 = wx.BoxSizer(wx.HORIZONTAL)
        self.start_btn = wx.Button(
            panel, label="Set &Start [ (Left Bracket)"
        )
        self.end_btn = wx.Button(
            panel, label="Set &End ] (Right Bracket)"
        )
        self.clear_btn = wx.Button(panel, label="&Clear Selection")
        row3.Add(self.start_btn, 0, wx.RIGHT, 6)
        row3.Add(self.end_btn, 0, wx.RIGHT, 6)
        row3.Add(self.clear_btn, 0)
        sizer.Add(row3, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # Row 4: preview - plays only between the brackets
        self.preview_btn = wx.Button(
            panel,
            label="Pre&view Selection - Play Only Between Brackets (P)",
        )
        sizer.Add(self.preview_btn, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 8)

        # Row 5: trim
        self.trim_btn = wx.Button(
            panel, label="&Trim and Save - Keep Only Selection (Ctrl+S)"
        )
        sizer.Add(self.trim_btn, 0, wx.ALL | wx.EXPAND, 8)

        # --- Status line: last action, in plain words ---
        self.status_label = wx.StaticText(
            panel,
            label="Status: Open an MP3 file to get started.",
        )
        sizer.Add(self.status_label, 0, wx.ALL | wx.EXPAND, 8)

        panel.SetSizer(sizer)

        # Hidden media player (no visible video area needed)
        self.media = wx.media.MediaCtrl(panel, size=(1, 1))
        self.media.Hide()

        # --- Events ---
        self.open_btn.Bind(wx.EVT_BUTTON, self.on_open)
        self.play_btn.Bind(wx.EVT_BUTTON, self.on_play_pause)
        self.stop_btn.Bind(wx.EVT_BUTTON, self.on_stop)
        self.rewind_btn.Bind(wx.EVT_BUTTON, lambda e: self.seek_by(-5000))
        self.forward_btn.Bind(wx.EVT_BUTTON, lambda e: self.seek_by(5000))
        self.start_btn.Bind(wx.EVT_BUTTON, self.on_set_start)
        self.end_btn.Bind(wx.EVT_BUTTON, self.on_set_end)
        self.clear_btn.Bind(wx.EVT_BUTTON, self.on_clear_selection)
        self.preview_btn.Bind(wx.EVT_BUTTON, self.on_preview)
        self.trim_btn.Bind(wx.EVT_BUTTON, self.on_trim)
        self.media.Bind(wx.media.EVT_MEDIA_LOADED, self.on_media_loaded)
        self.media.Bind(wx.media.EVT_MEDIA_FINISHED, self.on_media_finished)
        self.Bind(wx.EVT_CHAR_HOOK, self.on_key)

        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_timer, self.timer)
        self.timer.Start(200)

        self.SetStatusBar(wx.StatusBar(self))
        self.Show()
        self.open_btn.SetFocus()

    # ---------- helpers ----------
    def say_status(self, text):
        """Update the on-screen status and the status bar."""
        self.status_label.SetLabel(f"Status: {text}")
        self.GetStatusBar().SetStatusText(text)
        self.status_label.Wrap(580)

    def current_position_ms(self):
        try:
            pos = self.media.Tell()
        except Exception:  # noqa: BLE001
            return 0
        return max(0, int(pos)) if pos and pos > 0 else 0

    def update_labels(self):
        pos = self.current_position_ms()
        self.position_label.SetLabel(
            f"Position: {format_time(pos)} of "
            f"{format_time(self.duration_ms)}"
        )
        start = self.selection_start_ms
        end = self.selection_end_ms
        if start is None and end is None:
            text = ("Selection: not set. Press left bracket to set the "
                    "start, and right bracket to set the end.")
        elif start is not None and end is None:
            text = f"Selection: starts at {format_time(start)}. End not set yet."
        elif start is None and end is not None:
            text = f"Selection: start not set yet. Ends at {format_time(end)}."
        else:
            length = max(0, end - start)
            text = (f"Selection: {format_time(start)} to "
                    f"{format_time(end)}, length {format_time(length)}.")
        self.selection_label.SetLabel(text)

    def on_timer(self, _event):
        if self.file_path:
            # Preview: stop exactly at the right bracket.
            if self.preview_active and self.selection_end_ms is not None:
                if self.current_position_ms() >= self.selection_end_ms:
                    self.media.Pause()
                    self.is_playing = False
                    self.preview_active = False
                    self.play_btn.SetLabel("&Play (Space)")
                    self.say_status(
                        "Preview finished. Selection was "
                        f"{format_time(self.selection_start_ms)} to "
                        f"{format_time(self.selection_end_ms)}."
                    )
            self.update_labels()

    # ---------- file + playback ----------
    def on_open(self, _event=None):
        with wx.FileDialog(
            self, "Open MP3 file",
            wildcard="MP3 files (*.mp3)|*.mp3|All files (*.*)|*.*",
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
        self.load_file(path)

    def load_file(self, path):
        self.file_path = path
        self.selection_start_ms = None
        self.selection_end_ms = None
        self.duration_ms = 0
        self.file_label.SetLabel(f"File: {os.path.basename(path)}")
        if not self.media.Load(path):
            wx.MessageBox(
                "That file could not be loaded for playback. "
                "You can still try trimming if ffmpeg is installed, "
                "but playback may not work on this system.",
                "Could not load audio", wx.OK | wx.ICON_WARNING, self,
            )
            self.say_status(f"Loaded {os.path.basename(path)}, "
                            "but playback could not start.")
        else:
            self.say_status(f"Loaded {os.path.basename(path)}. "
                            "Press Play to listen.")

    def on_media_loaded(self, _event):
        self.duration_ms = int(self.media.Length() or 0)
        self.update_labels()
        self.say_status(
            f"Loaded {os.path.basename(self.file_path or '')}. "
            f"Length is {format_time_spoken(self.duration_ms)}. "
            "Press Play to listen."
        )

    def on_media_finished(self, _event):
        self.is_playing = False
        self.preview_active = False
        self.play_btn.SetLabel("&Play (Space)")
        self.say_status("Playback finished.")

    def on_play_pause(self, _event=None):
        if not self.file_path:
            self.say_status("No file loaded. Open an MP3 first.")
            return
        if self.is_playing:
            self.media.Pause()
            self.is_playing = False
            self.preview_active = False
            self.play_btn.SetLabel("&Play (Space)")
            self.say_status(
                f"Paused at {format_time(self.current_position_ms())}."
            )
        else:
            self.preview_active = False
            self.media.Play()
            self.is_playing = True
            self.play_btn.SetLabel("&Pause (Space)")
            self.say_status("Playing.")

    def on_stop(self, _event=None):
        self.media.Stop()
        self.is_playing = False
        self.preview_active = False
        self.play_btn.SetLabel("&Play (Space)")
        self.say_status("Stopped.")

    def seek_by(self, delta_ms):
        if not self.file_path:
            self.say_status("No file loaded. Open an MP3 first.")
            return
        if self.duration_ms <= 0:
            self.duration_ms = int(self.media.Length() or 0)
        new_pos = self.current_position_ms() + delta_ms
        new_pos = max(0, min(new_pos, self.duration_ms or new_pos))
        self.media.Seek(new_pos, wx.FromStart)
        direction = "Rewound" if delta_ms < 0 else "Fast-forwarded"
        self.say_status(f"{direction} to {format_time(new_pos)}.")
        self.update_labels()


    # ---------- selection ----------
    def _valid_selection(self, for_what="that"):
        """Check a selection exists and is in order. Returns bool."""
        if not self.file_path:
            self.say_status("No file loaded. Open an MP3 first.")
            return False
        if self.selection_start_ms is None:
            self.say_status(
                f"Cannot do {for_what} yet: set the start first "
                "with the left bracket key."
            )
            return False
        if self.selection_end_ms is None:
            self.say_status(
                f"Cannot do {for_what} yet: set the end first "
                "with the right bracket key."
            )
            return False
        if self.selection_end_ms <= self.selection_start_ms:
            self.say_status(
                "The end must be after the start. "
                f"Start is {format_time(self.selection_start_ms)}, "
                f"end is {format_time(self.selection_end_ms)}."
            )
            return False
        return True

    def on_set_start(self, _event=None):
        if not self.file_path:
            self.say_status("No file loaded. Open an MP3 first.")
            return
        self.selection_start_ms = self.current_position_ms()
        # Keep start before end if the user re-sets it past the end.
        if (self.selection_end_ms is not None
                and self.selection_end_ms <= self.selection_start_ms):
            self.selection_end_ms = None
            self.say_status(
                f"Selection start set to "
                f"{format_time(self.selection_start_ms)}. "
                "The old end was cleared because it was before "
                "the new start. Set a new end with right bracket."
            )
        else:
            self.say_status(
                f"Selection start set to "
                f"{format_time(self.selection_start_ms)}."
            )
        self.update_labels()

    def on_set_end(self, _event=None):
        if not self.file_path:
            self.say_status("No file loaded. Open an MP3 first.")
            return
        pos = self.current_position_ms()
        if (self.selection_start_ms is not None
                and pos <= self.selection_start_ms):
            self.say_status(
                "The end must be after the start, which is "
                f"{format_time(self.selection_start_ms)}. "
                "Move forward and try again."
            )
            return
        self.selection_end_ms = pos
        self.say_status(
            f"Selection end set to {format_time(pos)}."
        )
        self.update_labels()

    def on_clear_selection(self, _event=None):
        self.selection_start_ms = None
        self.selection_end_ms = None
        self.preview_active = False
        self.say_status("Selection cleared.")
        self.update_labels()

    # ---------- preview ----------
    def on_preview(self, _event=None):
        """Play ONLY the audio between [ and ], then stop at ]."""
        if not self._valid_selection("preview"):
            return
        # If a preview is already playing, pressing Preview again stops it.
        if self.preview_active:
            self.media.Pause()
            self.is_playing = False
            self.preview_active = False
            self.play_btn.SetLabel("&Play (Space)")
            self.say_status("Preview stopped.")
            return
        self.media.Seek(self.selection_start_ms, wx.FromStart)
        self.media.Play()
        self.is_playing = True
        self.preview_active = True
        self.play_btn.SetLabel("&Pause (Space)")
        length = self.selection_end_ms - self.selection_start_ms
        self.say_status(
            f"Previewing selection, "
            f"{format_time(self.selection_start_ms)} to "
            f"{format_time(self.selection_end_ms)}, "
            f"length {format_time_spoken(length)}. "
            "Playback will stop at the end of the selection."
        )

    # ---------- trim ----------
    def on_trim(self, _event=None):
        if not self._valid_selection("trim"):
            return
        base, _ext = os.path.splitext(
            os.path.basename(self.file_path)
        )
        default_name = f"{base}_trimmed.mp3"
        with wx.FileDialog(
            self, "Save trimmed MP3",
            defaultFile=default_name,
            wildcard="MP3 files (*.mp3)|*.mp3",
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                self.say_status("Trim cancelled. Nothing was saved.")
                return
            output_path = dlg.GetPath()
        if not output_path.lower().endswith(".mp3"):
            output_path += ".mp3"
        # Stop playback so the source file is not locked on Windows.
        was_playing = self.is_playing
        self.media.Stop()
        self.is_playing = False
        self.preview_active = False
        self.play_btn.SetLabel("&Play (Space)")
        self.say_status("Trimming, please wait...")
        wx.YieldIfNeeded()
        ok, err = trim_audio(
            self.file_path, output_path,
            self.selection_start_ms, self.selection_end_ms,
        )
        if not ok:
            wx.MessageBox(err, "Trim failed",
                          wx.OK | wx.ICON_ERROR, self)
            self.say_status("Trim failed. See the message for details.")
            return
        length = self.selection_end_ms - self.selection_start_ms
        wx.MessageBox(
            f"Saved trimmed file:\n{output_path}\n\n"
            f"It contains only {format_time(self.selection_start_ms)} "
            f"to {format_time(self.selection_end_ms)} "
            f"({format_time(length)} long). "
            "Your original file was not changed.",
            "Trim complete", wx.OK | wx.ICON_INFORMATION, self,
        )
        self.say_status(
            f"Trim complete. Saved {os.path.basename(output_path)}, "
            f"{format_time(length)} long."
        )
        _ = was_playing  # playback stays stopped after trimming

    # ---------- keyboard ----------
    def on_key(self, event):
        key = event.GetKeyCode()
        # Ctrl+O = Open, Ctrl+S = Trim and Save
        if event.ControlDown() and key in (ord("O"),):
            self.on_open()
            return
        if event.ControlDown() and key in (ord("S"),):
            self.on_trim()
            return
        # Let text / dialog keys work normally elsewhere.
        # Arrows: Left = rewind, Right = fast-forward.
        if key == wx.WXK_LEFT:
            step = -10000 if event.ShiftDown() else -5000
            self.seek_by(step)
            return
        if key == wx.WXK_RIGHT:
            step = 10000 if event.ShiftDown() else 5000
            self.seek_by(step)
            return
        if key == wx.WXK_SPACE:
            # Space always toggles play / pause, no matter which
            # control has focus. This handler runs on EVT_CHAR_HOOK,
            # so it fires before a focused button can use Space to
            # press itself. Buttons can still be pressed with Enter.
            # Do not call event.Skip() here, or the focused button
            # would also fire and undo the toggle.
            self.on_play_pause()
            return
        # Bracket keys come through as unicode characters.
        unicode_key = event.GetUnicodeKey()
        if unicode_key == ord("["):
            self.on_set_start()
            return
        if unicode_key == ord("]"):
            self.on_set_end()
            return
        if unicode_key in (ord("p"), ord("P")):
            focused = wx.Window.FindFocus()
            if not isinstance(focused, (wx.TextCtrl,)):
                self.on_preview()
                return
        event.Skip()


def main():
    app = wx.App(False)
    AudioTrimmerFrame()
    app.MainLoop()


if __name__ == "__main__":
    main()
