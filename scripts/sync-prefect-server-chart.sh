#!/usr/bin/env bash
# Copy a version of the upstream prefect-server chart into
# charts/infrahub/charts/prefect-server, or show how that copy differs from upstream.
#
# The published package also holds the charts that prefect-server depends on. The
# copy leaves them out: its Chart.yaml and Chart.lock name their versions, and
# scripts/update-chart-dependencies.sh downloads them.
#
# The git history of the copy has two kinds of commits:
#   - a copy commit holds the files of the published package, unchanged, and the
#     record of their version in charts/infrahub/.upstream-source;
#   - each commit after it holds one change that Infrahub needs, and changes no
#     file outside the copy.
# So an upgrade is a new copy commit, and then the same changes applied again with
# `git cherry-pick`. This script makes the copy and prints these commits.
#
# Usage:
#   scripts/sync-prefect-server-chart.sh <VERSION>   # replace the copy with an upstream version
#   scripts/sync-prefect-server-chart.sh --diff      # show the changes made to the upstream version
#
# Needs curl, git, tar, sha256sum and yq (mikefarah).
set -euo pipefail

CHART_DIR="charts/infrahub"
CHART_NAME="prefect-server"
COPY_DIR="${CHART_DIR}/charts/${CHART_NAME}"
SOURCE_FILE="${CHART_DIR}/.upstream-source"

cd "$(dirname "$0")/.."

for tool in curl git tar sha256sum yq; do
  if ! command -v "${tool}" >/dev/null 2>&1; then
    echo "error: '${tool}' is required but not installed" >&2
    exit 1
  fi
done

recorded_version="$(yq -r '.ref' "${SOURCE_FILE}")"
show_diff=false
version="${1:-}"
case "${version}" in
  --diff) show_diff=true; version="${recorded_version}" ;;
  "" | -*) echo "usage: $0 <VERSION> | --diff" >&2; exit 2 ;;
esac

work_dir="$(mktemp -d)"
trap 'rm -rf "${work_dir}"' EXIT

download() {
  curl --fail --silent --show-error --location --retry 3 --output "$2" "$1"
}

if [ "${version}" = "${recorded_version}" ]; then
  url="$(yq -r '.package.url' "${SOURCE_FILE}")"
  digest="$(yq -r '.package.sha256' "${SOURCE_FILE}")"
  commit="$(yq -r '.commit' "${SOURCE_FILE}")"
else
  repository="$(yq -r '.repo' "${SOURCE_FILE}")"
  index_url="$(yq -r '.index' "${SOURCE_FILE}")"
  download "${index_url}" "${work_dir}/index.yaml"
  entry=".entries.\"${CHART_NAME}\"[] | select(.version == \"${version}\")"
  url="$(yq -r "${entry} | .urls[0]" "${work_dir}/index.yaml")"
  digest="$(yq -r "${entry} | .digest" "${work_dir}/index.yaml")"
  if [ -z "${url}" ] || [ -z "${digest}" ]; then
    echo "error: ${index_url} has no version ${version} of ${CHART_NAME}" >&2
    exit 1
  fi
  # An index can give the URL of a package relative to its own URL.
  case "${url}" in
    https://*) ;;
    *) url="${index_url%/*}/${url}" ;;
  esac
  # An annotated tag has a second line, `<tag>^{}`, with the commit that it points to.
  commit="$(git ls-remote "https://github.com/${repository}" "refs/tags/${version}" "refs/tags/${version}^{}" | tail -n 1 | cut -f 1)"
  if [ -z "${commit}" ]; then
    echo "error: ${repository} has no tag ${version}" >&2
    exit 1
  fi
fi

download "${url}" "${work_dir}/package.tgz"
if ! echo "${digest}  ${work_dir}/package.tgz" | sha256sum --check --status; then
  echo "error: the SHA-256 digest of ${url} is not ${digest}" >&2
  exit 1
fi
mkdir "${work_dir}/package"
tar -xzf "${work_dir}/package.tgz" -C "${work_dir}/package"
upstream="${work_dir}/package/${CHART_NAME}"
rm -rf "${upstream}/charts"

if [ "${show_diff}" = true ]; then
  mv "${upstream}" "${work_dir}/upstream"
  cp -R "${COPY_DIR}" "${work_dir}/copy"
  rm -rf "${work_dir}/copy/charts"
  cd "${work_dir}"
  # git exits with 1 when the directories differ, and with a higher number when it cannot compare them.
  git --no-pager diff --no-index --no-ext-diff upstream copy || [ $? -eq 1 ]
  exit 0
fi

if [ -n "$(git status --porcelain -- "${COPY_DIR}" "${SOURCE_FILE}" "${CHART_DIR}/Chart.yaml")" ]; then
  echo "error: commit your changes to ${COPY_DIR}, ${SOURCE_FILE} and ${CHART_DIR}/Chart.yaml first" >&2
  exit 1
fi

# The last commit that changed the recorded version is the last copy commit.
copy_commit="$(git log -1 --format=%H -G'^ref:' -- "${SOURCE_FILE}")"
custom_commits=""
if [ -n "${copy_commit}" ]; then
  custom_commits="$(git log --reverse --no-merges --format='%h %s' "${copy_commit}..HEAD" -- "${COPY_DIR}")"
fi

rm -rf "${COPY_DIR}"
mkdir -p "$(dirname "${COPY_DIR}")"
cp -R "${upstream}" "${COPY_DIR}"

if [ "${version}" != "${recorded_version}" ]; then
  VERSION="${version}" COMMIT="${commit}" URL="${url}" DIGEST="${digest}" yq -i '
      .ref = strenv(VERSION) | .ref style = "double"
    | .commit = strenv(COMMIT)
    | .package.url = strenv(URL)
    | .package.sha256 = strenv(DIGEST)
  ' "${SOURCE_FILE}"
  # `yq -i` would change the blank lines of Chart.yaml, so only the version is replaced.
  sed -i "/^  - name: ${CHART_NAME}\$/,/^    version:/s/^    version: .*/    version: \"${version}\"/" "${CHART_DIR}/Chart.yaml"
fi

echo "Copied ${CHART_NAME} ${version} (commit ${commit}) to ${COPY_DIR}, without the changes for Infrahub."
echo "Run scripts/update-chart-dependencies.sh ${CHART_DIR} before you render or package the chart."
if [ -n "${custom_commits}" ]; then
  echo "Commit the copy alone, and then apply these commits again, in this order:"
  echo
  while IFS= read -r line; do
    echo "  git cherry-pick -x ${line%% *}  # ${line#* }"
  done <<<"${custom_commits}"
fi
