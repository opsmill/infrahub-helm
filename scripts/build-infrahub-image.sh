#!/usr/bin/env bash
# Build a custom Infrahub image carrying the backend source of an arbitrary
# git ref (a branch, tag, commit, or the head of a pull request).
#
# The image is an *overlay*: it starts from a published Infrahub image and
# replaces the backend tree that the published image installs in editable mode
# (/source/backend in the community image, /source/community/backend in the
# Enterprise image) with the one from the requested ref. Swapping the source is
# enough for the new code to run — no toolchain, frontend or docs rebuild —
# which makes this seconds instead of tens of minutes. Two limits come with it:
# the ref must resolve the same dependencies as the base image (the script
# compares uv.lock and refuses to build when they differ), and changes outside
# backend/ are not picked up. Notably python_sdk is a submodule, absent from
# `git archive`, so a ref that also changes the SDK needs a full build from
# infrahub's own development/Dockerfile instead. On an Enterprise base, the
# Enterprise backend of the base image runs on top of the ref's community
# backend, so the ref must stay compatible with that Enterprise release.
#
# Usage:
#   scripts/build-infrahub-image.sh --pr 10487
#   scripts/build-infrahub-image.sh --enterprise --ref <commit> --tag my-tag
#
# The full image reference is the only thing printed on stdout; progress goes
# to stderr.
set -euo pipefail

REPO_SLUG="opsmill/infrahub"
REPO_URL=""
REF=""
PR=""
TAG=""
BASE=""
ENTERPRISE=""
SOURCE_DIR="${INFRAHUB_SOURCE_DIR:-}"
IMAGE_NAME=""

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"

usage() {
    sed -n '2,24p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    cat <<'USAGE'

Options:
  --pr N            Pull request number in opsmill/infrahub. Without --source the
                    script fetches refs/pull/N/head; with --source it resolves the
                    head branch with `gh`. The default tag becomes "pr-N".
  --ref REF         Branch, tag, full commit SHA or refs/pull/N/head to build
                    (alternative to --pr).
  --tag TAG         Tag of the produced image (default: derived from --pr/--ref).
  --enterprise      Overlay the Infrahub Enterprise image instead of the community
                    one: changes the defaults of --base and --image.
  --base IMAGE      Base image to overlay (default: registry.opsmill.io/opsmill/
                    infrahub:<appVersion of charts/infrahub>, or with --enterprise
                    infrahub-enterprise:<appVersion of charts/infrahub-enterprise>).
  --image NAME      Image name without tag (default: the opsmill registry path of
                    the base, so the chart needs only `global.infrahubTag` overridden).
  --source DIR      Existing infrahub checkout to read the ref from, instead of
                    fetching it. Read with `git archive`; the working tree and the
                    checked-out branch are left untouched.
  --repo URL        Fetch URL when --source is not given (default: the HTTPS URL
                    of opsmill/infrahub).
USAGE
}

die() { echo "error: $*" >&2; exit 1; }

while [[ $# -gt 0 ]]; do
    case "$1" in
        --pr) PR="$2"; shift 2 ;;
        --ref) REF="$2"; shift 2 ;;
        --tag) TAG="$2"; shift 2 ;;
        --enterprise) ENTERPRISE=1; shift ;;
        --base) BASE="$2"; shift 2 ;;
        --image) IMAGE_NAME="$2"; shift 2 ;;
        --source) SOURCE_DIR="$2"; shift 2 ;;
        --repo) REPO_URL="$2"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; die "unknown argument '$1'" ;;
    esac
done

if [[ -n "$PR" ]]; then
    [[ -n "$REF" ]] && die "--pr and --ref are mutually exclusive"
    if [[ -n "$SOURCE_DIR" ]]; then
        command -v gh >/dev/null || die "--pr with --source needs the GitHub CLI (gh) to resolve the head branch"
        REF="$(gh pr view "$PR" --repo "$REPO_SLUG" --json headRefName -q .headRefName)"
        [[ -n "$REF" ]] || die "could not resolve the head branch of PR #$PR"
    else
        REF="refs/pull/$PR/head"
    fi
    TAG="${TAG:-pr-$PR}"
fi
[[ -n "$REF" ]] || { usage >&2; die "one of --pr or --ref is required"; }
# Image tags allow neither "/" nor most of what a branch name allows.
TAG="${TAG:-$(echo "$REF" | tr -c 'a-zA-Z0-9_.-' '-')}"
REPO_URL="${REPO_URL:-https://github.com/${REPO_SLUG}.git}"

if [[ -n "$ENTERPRISE" ]]; then
    chart="infrahub-enterprise"
    default_image="registry.opsmill.io/opsmill/infrahub-enterprise"
else
    chart="infrahub"
    default_image="registry.opsmill.io/opsmill/infrahub"
fi
IMAGE_NAME="${IMAGE_NAME:-$default_image}"
if [[ -z "$BASE" ]]; then
    app_version="$(sed -n 's/^appVersion: *"\{0,1\}\([^"]*\)"\{0,1\}$/\1/p' "$REPO_ROOT/charts/$chart/Chart.yaml")"
    [[ -n "$app_version" ]] || die "could not read appVersion from charts/$chart/Chart.yaml"
    BASE="${default_image}:${app_version}"
fi
IMAGE="${IMAGE_NAME}:${TAG}"

workdir="$(mktemp -d)"
trap 'rm -rf "$workdir"' EXIT
context="$workdir/context"
mkdir -p "$context"

if [[ -n "$SOURCE_DIR" ]]; then
    git -C "$SOURCE_DIR" rev-parse --verify --quiet "${REF}^{commit}" >/dev/null \
        || die "ref '$REF' not found in $SOURCE_DIR (fetch it first)"
    archive_from=(git -C "$SOURCE_DIR" archive "$REF")
    commit="$(git -C "$SOURCE_DIR" rev-parse "${REF}^{commit}")"
else
    # A fetch, unlike `git clone --branch`, also takes a commit SHA or refs/pull/N/head.
    echo "==> fetching $REF from $REPO_URL" >&2
    git init --quiet "$workdir/src"
    git -C "$workdir/src" fetch --quiet --depth 1 "$REPO_URL" "$REF"
    archive_from=(git -C "$workdir/src" archive FETCH_HEAD)
    commit="$(git -C "$workdir/src" rev-parse FETCH_HEAD)"
fi
echo "==> $REF is commit $commit" >&2

echo "==> pulling base image $BASE" >&2
docker pull --quiet "$BASE" >/dev/null

# The venv installs infrahub-server in editable mode; find the tree it points at.
backend_dir="$(docker run --rm --entrypoint python "$BASE" -c \
    'import importlib.util, pathlib; print(pathlib.Path(importlib.util.find_spec("infrahub").origin).resolve().parents[1])')"
case "$backend_dir" in
    /source/backend|/source/community/backend) ;;
    *) die "unexpected location of the infrahub package in $BASE: $backend_dir" ;;
esac
source_root="$(dirname "$backend_dir")"
echo "==> $BASE runs the backend from $backend_dir" >&2

# The overlay only holds if the ref installs the same dependencies as the base.
# The Enterprise build locks a workspace that adds infrahub-enterprise to the
# community lock, so on an Enterprise base the files never match byte for byte:
# there, every third-party package and the dependencies of infrahub-server must
# match instead.
lock_diff='
import json, sys, tomllib

base = tomllib.load(open(sys.argv[1], "rb"))
ref = tomllib.loads(sys.stdin.read())

def third_party(lock):
    packages = {}
    for package in lock.get("package", []):
        source = package.get("source", {})
        if "editable" in source or "virtual" in source:
            continue
        packages[(package["name"], package.get("version"))] = json.dumps(package, sort_keys=True)
    return packages

def server_dependencies(lock):
    for package in lock.get("package", []):
        if package["name"] == "infrahub-server":
            return json.dumps([package.get("dependencies"), package.get("optional-dependencies")], sort_keys=True)
    return None

base_packages, ref_packages = third_party(base), third_party(ref)
problems = [f"only in one lock: {key}" for key in sorted(set(base_packages) ^ set(ref_packages))]
problems += [f"differs: {key}" for key in sorted(set(base_packages) & set(ref_packages)) if base_packages[key] != ref_packages[key]]
if server_dependencies(base) != server_dependencies(ref):
    problems.append("the dependencies of infrahub-server differ")
for problem in problems[:20]:
    print(f"   {problem}", file=sys.stderr)
sys.exit(1 if problems else 0)
'
"${archive_from[@]}" uv.lock | tar -xO > "$workdir/ref-uv.lock"
docker run --rm --entrypoint cat "$BASE" "$source_root/uv.lock" > "$workdir/base-uv.lock"
if ! cmp -s "$workdir/ref-uv.lock" "$workdir/base-uv.lock"; then
    if [[ "$backend_dir" != /source/community/backend ]] \
        || ! docker run --rm -i --entrypoint python "$BASE" -c "$lock_diff" "$source_root/uv.lock" < "$workdir/ref-uv.lock"; then
        die "uv.lock differs between $REF and $BASE: the overlay would run new code against
       the base image's dependencies. Pick a --base built from the same lock, or
       build the image from infrahub's own development/Dockerfile."
    fi
    echo "==> uv.lock of $REF installs the same packages as $BASE" >&2
fi

echo "==> extracting backend at $REF ($commit)" >&2
"${archive_from[@]}" backend | tar -x -C "$context"
[[ -d "$context/backend/infrahub" ]] || die "no backend/infrahub tree at $REF"

# The Enterprise image runs as a non-root user that cannot replace the root-owned
# tree, so the overlay switches to root and back to the base image's user.
base_user="$(docker image inspect --format '{{.Config.User}}' "$BASE")"

cat > "$context/Dockerfile" <<'DOCKERFILE'
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
ARG BACKEND_DIR
ARG BASE_USER
ARG COMMIT
LABEL org.opencontainers.image.revision="${COMMIT}"

USER root
# The venv installs infrahub-server in editable mode against this path, so
# replacing the tree swaps the running code. It is removed first so a file
# deleted upstream does not survive the copy. The bytecode is compiled here
# because the non-root user of the Enterprise image cannot write it at runtime.
RUN rm -rf "${BACKEND_DIR}"
COPY backend ${BACKEND_DIR}
RUN python -m compileall -q -j 0 "${BACKEND_DIR}/infrahub"
USER ${BASE_USER}
DOCKERFILE

echo "==> building $IMAGE" >&2
docker build --quiet \
    --build-arg "BASE_IMAGE=$BASE" \
    --build-arg "BACKEND_DIR=$backend_dir" \
    --build-arg "BASE_USER=${base_user:-root}" \
    --build-arg "COMMIT=$commit" \
    -t "$IMAGE" "$context" >/dev/null

echo "$IMAGE"
