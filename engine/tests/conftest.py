"""Isolate every engine test from the real user data dir; give bare `create_app()` a dev token."""

import os
import tempfile

os.environ.setdefault("LLA_DATA_DIR", tempfile.mkdtemp(prefix="lla-test-data-"))
os.environ.setdefault("LLA_RUNTIME_DIR", tempfile.mkdtemp(prefix="lla-test-run-"))
os.environ.setdefault("LLA_DEV_TOKEN", "test-token")
os.environ.setdefault("LLA_WATCH_FOLDERS", "0")
os.environ.setdefault("LLA_LIBRARY_DIR", tempfile.mkdtemp(prefix="lla-test-lib-"))
os.environ.setdefault("LLA_YTDLP_AUTO_UPDATE", "0")
os.environ.setdefault("LLA_LLAMA_AUTO_INSTALL", "0")  # tests never download llama.cpp
