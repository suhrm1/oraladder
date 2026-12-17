#!/bin/sh
#
# Build OpenRA Ladder Docker images
#
# NB: run from project root directory (not within ".docker" directory)

set -eu

export DOCKER_BUILDKIT=${DOCKER_BUILDKIT:-1}

# RAGL image is self-contained (no base image dependency).
docker build -t oraladder/ragl:latest -f .docker/Dockerfile_ragl .

# Optional / legacy images:
# docker build -t oraladder/tdgl:latest -f .docker/Dockerfile_tdgl .
# docker build -t oraladder/base:latest -f .docker/Dockerfile_base .
# docker build -t oraladder/ladder:latest -f .docker/Dockerfile_ladder .
