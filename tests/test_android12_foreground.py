"""Exercise Android 12 foreground commands with realistic dumpsys output."""

import subprocess
import unittest

try:
    from shlex import quote
except ImportError:  # Python 2
    from pipes import quote

from androidtv import constants


# The window fields are based on Sony BRAVIA VH22 Android 12 (SDK 31).
# The same package appears under window displays, but not the old focus fields.
SONY_WINDOWS = """  imeLayeringTarget in display# 0 Window{e959029 u0 org.smarttube.beta/.PlaybackActivity}
  imeInputTarget in display# 0 Window{e959029 u0 org.smarttube.beta/.PlaybackActivity}
  imeControlTarget in display# 0 Window{e959029 u0 org.smarttube.beta/.PlaybackActivity}
  mObscuringWindow=null"""
SMARTTUBE_DISPLAYS = """  mCurrentFocus=Window{e959029 u0 org.smarttube.beta/.PlaybackActivity}
  mFocusedApp=ActivityRecord{5e63e2d u0 org.smarttube.beta/.PlaybackActivity t106}"""
KODI_DISPLAYS = """  mCurrentFocus=Window{f174f8a u0 org.xbmc.kodi/org.xbmc.kodi.Main}
  mFocusedApp=ActivityRecord{20fde49 u0 org.xbmc.kodi/.Main t82}"""
LEGACY_WINDOWS = """  mCurrentFocus=Window{a1b2c3 u0 com.example.player/.Main}
  mFocusedApp=ActivityRecord{d4e5f6 u0 com.example.player/.Main t1}
  mObscuringWindow=null"""


class TestAndroid12Foreground(unittest.TestCase):
    """Verify behavior, not just the generated command strings."""

    def run_command(self, command, windows, displays="", media_session=""):
        # Stub ADB's dumpsys and monkey, while executing the real shell pipeline.
        # Trace invocations on stderr to assert that the fallback is lazy.
        script = """dumpsys() {
    printf '%%s\\n' "$*" >&2
    case "$*" in
        'window windows') printf '%%s\\n' %s ;;
        'window displays') printf '%%s\\n' %s ;;
        'media_session') printf '%%s\\n' %s ;;
        *) return 1 ;;
    esac
}
monkey() { printf 'monkey %%s\\n' "$*"; }
""" % (
            quote(windows),
            quote(displays),
            quote(media_session),
        )
        process = subprocess.Popen(
            ["sh", "-c", script + command],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
        )
        output, calls = process.communicate()
        return process.returncode, output.strip(), calls.splitlines()

    def test_existing_focus_does_not_query_displays(self):
        self.assertEqual(
            self.run_command(constants.CMD_CURRENT_APP12, LEGACY_WINDOWS, SMARTTUBE_DISPLAYS),
            (0, "com.example.player", ["window windows"]),
        )

    def test_existing_obscuring_window_is_preserved(self):
        self.assertEqual(
            self.run_command(
                constants.CMD_CURRENT_APP12,
                "  mObscuringWindow=Window{123 u0 com.example.overlay/.Activity}",
                SMARTTUBE_DISPLAYS,
            ),
            (0, "com.example.overlay", ["window windows"]),
        )

    def test_sony_smarttube_and_kodi(self):
        for app, displays in (("org.smarttube.beta", SMARTTUBE_DISPLAYS), ("org.xbmc.kodi", KODI_DISPLAYS)):
            self.assertEqual(
                self.run_command(constants.CMD_CURRENT_APP12, SONY_WINDOWS, displays),
                (0, app, ["window windows", "window displays"]),
            )

    def test_no_matching_primary_fields(self):
        self.assertEqual(
            self.run_command(constants.CMD_CURRENT_APP12, "unrelated window info", KODI_DISPLAYS),
            (0, "org.xbmc.kodi", ["window windows", "window displays"]),
        )

    def test_null_display_focus_is_not_a_package(self):
        # Preserve the old null result; BaseTV._current_app rejects values with '='.
        self.assertEqual(
            self.run_command(constants.CMD_CURRENT_APP12, SONY_WINDOWS, "  mCurrentFocus=null\n  mFocusedApp=null"),
            (0, "mObscuringWindow=null", ["window windows", "window displays"]),
        )

    def test_no_focus_preserves_old_failure(self):
        self.assertEqual(
            self.run_command(constants.CMD_CURRENT_APP12, "unrelated", "mCurrentFocus=null"),
            (1, "", ["window windows", "window displays"]),
        )

    def test_focus_null_but_focused_app_valid(self):
        self.assertEqual(
            self.run_command(
                constants.CMD_CURRENT_APP12,
                SONY_WINDOWS,
                "  mCurrentFocus=null\n  mFocusedApp=ActivityRecord{abc u0 org.xbmc.kodi/.Main t82}",
            ),
            (0, "org.xbmc.kodi", ["window windows", "window displays"]),
        )

    def test_foreground_media_session_playing_and_paused(self):
        for app, displays, other in (
            ("org.smarttube.beta", SMARTTUBE_DISPLAYS, "org.xbmc.kodi"),
            ("org.xbmc.kodi", KODI_DISPLAYS, "org.smarttube.beta"),
        ):
            for state in (2, 3):
                other_state = 3 if state == 2 else 2
                playback = "state=PlaybackState {state=%d, position=1000, speed=1.0}" % state
                # The media-button owner can differ from the actual foreground app.
                sessions = (
                    "  Media button session is %s/Session\n"
                    "  Sessions Stack - have 2 sessions:\n"
                    "      package=%s\n"
                    "      state=PlaybackState {state=%d}\n"
                    "      package=%s\n"
                    "      %s\n"
                ) % (other, other, other_state, app, playback)
                self.assertEqual(
                    self.run_command(
                        constants.CMD_CURRENT_APP_MEDIA_SESSION_STATE12, SONY_WINDOWS, displays, sessions
                    ),
                    (0, app + "\n      " + playback, ["window windows", "window displays", "media_session"]),
                )

    def test_already_focused_app_is_not_relaunched(self):
        self.assertEqual(
            self.run_command(constants.CMD_LAUNCH_APP12.format("org.xbmc.kodi"), SONY_WINDOWS, KODI_DISPLAYS),
            (0, "", ["window windows", "window displays"]),
        )

    def test_launch_different_app(self):
        self.assertEqual(
            self.run_command(constants.CMD_LAUNCH_APP12.format("org.xbmc.kodi"), SONY_WINDOWS, SMARTTUBE_DISPLAYS),
            (
                0,
                "monkey -p org.xbmc.kodi -c android.intent.category.LEANBACK_LAUNCHER --pct-syskeys 0 1",
                ["window windows", "window displays"],
            ),
        )

    def test_legacy_launch_still_works(self):
        self.assertEqual(
            self.run_command(constants.CMD_LAUNCH_APP12.format("com.example.player"), LEGACY_WINDOWS, KODI_DISPLAYS),
            (0, "", ["window windows"]),
        )

    def test_unknown_focus_preserves_legacy_launch_behavior(self):
        self.assertEqual(
            self.run_command(constants.CMD_LAUNCH_APP12.format("org.xbmc.kodi"), SONY_WINDOWS, "mCurrentFocus=null"),
            (
                0,
                "monkey -p org.xbmc.kodi -c android.intent.category.LEANBACK_LAUNCHER --pct-syskeys 0 1",
                ["window windows", "window displays"],
            ),
        )
