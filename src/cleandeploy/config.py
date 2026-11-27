"""Configuration constants and defaults for CleanDeploy."""

from __future__ import annotations

# Upstream repository and pinned reference
UPSTREAM_REPO_URL = "https://github.com/Gathin23/cleanyourtv.git"
PINNED_UPSTREAM_COMMIT = "7b7666ad05a3a62ba25768c51fbf06e9c4e67da5"

# CleanYourTV package identifiers
TARGET_PACKAGE = "com.gathin.tvhome"
TARGET_ACTIVITY = "com.gathin.tvhome/.MainActivity"
INPUT_KEY_SERVICE = "com.gathin.tvhome/.InputKeyService"
HOME_KEY_SERVICE = "com.gathin.tvhome/.HomeKeyService"

# Android permissions
PERMISSION_FINE_LOCATION = "android.permission.ACCESS_FINE_LOCATION"
PERMISSION_WRITE_SECURE = "android.permission.WRITE_SECURE_SETTINGS"

# Known stock launchers that upstream safely recognizes
KNOWN_STOCK_LAUNCHERS: tuple[str, ...] = (
    "com.google.android.tvlauncher",
    "com.google.android.apps.tv.launcherx",
    "com.google.android.leanbacklauncher",
    "com.mitv.tvhome",
    "com.droidlogic.mboxlauncher",
)

# Known problematic packages
SETUPWRAITH_PACKAGE = "com.google.android.tungsten.setupwraith"

# Connection and transfer defaults
DEFAULT_ADB_PORT = 5555
DEFAULT_CONNECT_TIMEOUT_S = 120.0
DEFAULT_AUTH_TIMEOUT_S = 120.0
DEFAULT_SHELL_TIMEOUT_S = 120.0
DEFAULT_PUSH_TIMEOUT_S = 300.0

# Upstream minimum SDK fallback (if build.gradle cannot be read)
MIN_SDK_FALLBACK = 26

# Device paths
REMOTE_STAGING_PATH = "/data/local/tmp/tvhome.apk"

# Base64 push chunk limits
B64_CHUNK_SIZE = 48 * 1024
SHELL_COMMAND_LIMIT = 32 * 1024

# Local configuration directory
CLEANDEPLOY_DIR = ".cleandeploy"

# Optional pre-built launcher APK in the repository root, verified by SHA-256 before use.
PROVIDED_APK_NAME = "CleanYourTV-bigboydanny.apk"
PROVIDED_APK_SHA256 = "7dd9a81fdc416b89a25c26af22b619de922509ee0444a3c61eb0fea3e3f704b1"
