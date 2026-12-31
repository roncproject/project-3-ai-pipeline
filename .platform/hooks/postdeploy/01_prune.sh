#!/bin/bash
# Elastic Beanstalk postdeploy hook: keep the root volume from filling up.
# Each deploy builds new images and leaves the previous ones dangling (~1 GB each).
# Removes only DANGLING images and build cache older than 7 days. It never touches running
# containers, tagged images in use, or volumes (so the model caches stay).
set -u

echo "[prune] disk before: $(df -h / | awk 'NR==2 {print $3 " used of " $2}')"
docker image prune -f >/dev/null || true
docker builder prune -f --filter "until=168h" >/dev/null || true
echo "[prune] disk after:  $(df -h / | awk 'NR==2 {print $3 " used of " $2}')"
exit 0
