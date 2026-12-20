"""Disposable, offline Orlog workspace shared by the two examples."""
from contextlib import closing, contextmanager
import os
from pathlib import Path
from tempfile import TemporaryDirectory


@contextmanager
def temporary_orlog(name):
    from orlog.config import OrlogConfig, WorkspaceConfig, RetrievalConfig
    from orlog.runtime import Runtime
    from orlog.vault import generate_key
    from orlog.workspace import Workspace

    config = OrlogConfig(workspace=WorkspaceConfig(name=name), retrieval=RetrievalConfig(embedder="hashing"))
    os.environ.setdefault("ORLOG_VAULT_KEY", generate_key())
    with TemporaryDirectory() as folder, closing(Runtime(Workspace(Path(folder) / name), config)) as host:
        yield host
