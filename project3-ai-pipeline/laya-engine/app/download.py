"""Runtime model fetcher: pulls files from the Hugging Face CDN into a cache dir.

Same idea as the llama entrypoint: weights never live in Git, they are pulled on
first boot and cached on a Docker volume. Downloads go to a ``.part`` file and are
renamed only when complete, so an interrupted download is never loaded.
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import httpx

log = logging.getLogger("laya.download")


def repo_cache_dir(model_dir: str, repo: str) -> Path:
    return Path(model_dir) / repo.replace("/", "__")


def ensure_files(
    repo: str,
    files: list[str],
    dest: Path,
    *,
    revision: str = "main",
    endpoint: str = "https://huggingface.co",
    token: str | None = None,
    fallback_endpoint: str | None = None,
    attempts: int = 5,
) -> None:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    for rel in files:
        target = dest / rel
        if target.exists() and target.stat().st_size > 0:
            log.info("cached: %s", target)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".part")
        # A mirror (e.g. S3/CloudFront) must use the same layout: {repo}/resolve/{revision}/{file}
        endpoints = [endpoint] + ([fallback_endpoint.rstrip("/")] if fallback_endpoint else [])
        for ep_index, ep in enumerate(endpoints):
            url = f"{ep}/{repo}/resolve/{revision}/{rel}"
            if _fetch(url, tmp, target, headers if ep_index == 0 else {}, attempts):
                break
        else:
            raise RuntimeError(f"Could not download {rel} from any endpoint ({', '.join(endpoints)})")


def _fetch(url: str, tmp: Path, target: Path, headers: dict, attempts: int) -> bool:
    """Download with retries. Returns True on success, False once all attempts are used up."""
    for attempt in range(1, attempts + 1):
        try:
            log.info("downloading %s (attempt %d/%d)", url, attempt, attempts)
            with httpx.stream("GET", url, headers=headers, follow_redirects=True,
                              timeout=httpx.Timeout(30.0, read=300.0)) as r:
                r.raise_for_status()
                with open(tmp, "wb") as fh:
                    for chunk in r.iter_bytes(1 << 20):
                        fh.write(chunk)
            os.replace(tmp, target)
            log.info("saved %s (%.1f MB)", target, target.stat().st_size / 1e6)
            return True
        except Exception as exc:  # noqa: BLE001 - retry any network/HTTP failure
            log.warning("download failed: %s", exc)
            if attempt < attempts:
                time.sleep(min(60, 5 * attempt))
    return False
