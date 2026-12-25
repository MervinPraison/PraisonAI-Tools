"""Shared writer for the sign-in files that tools save."""

import logging
import os

logger = logging.getLogger(__name__)


def save_token_file(path: str, token: str) -> None:
    """Write a sign-in file with mode 0600, also when it exists already."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        try:
            os.chmod(path, 0o600)
        except OSError as e:  # e.g. a mounted file that another user owns
            logger.warning(f"Could not set the mode of {path}: {e}")
        f.write(token)
