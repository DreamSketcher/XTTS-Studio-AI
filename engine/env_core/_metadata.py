"""Read target distribution metadata without importlib's directory cache."""

import os
from importlib.metadata import PathDistribution
from pathlib import Path


def target_distributions(site_packages):
    if not os.path.isdir(site_packages):
        return []
    # MetadataPathFinder caches directory listings by float mtime. A rapid
    # stage promotion on filesystems with coarse timestamps can reuse a stale
    # listing for the live path, invalidating post-promotion verification.
    with os.scandir(site_packages) as entries:
        return [
            PathDistribution(Path(entry.path))
            for entry in entries
            if entry.name.lower().endswith((".dist-info", ".egg-info"))
            and entry.is_dir(follow_symlinks=False)
        ]
