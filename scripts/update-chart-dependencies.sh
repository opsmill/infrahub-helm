#!/usr/bin/env bash
# Download the dependencies of a chart, and those of the charts that are
# committed in its charts/ directory.
#
# `helm dependency update` resolves only the dependencies of the chart that it
# runs on. A chart committed in charts/, such as the copy of prefect-server in
# charts/infrahub, stays without its own dependencies. `helm template` and
# `helm lint` then fail, but `helm package` creates a package that nobody can
# install, and reports no error.
#
# Usage:
#   scripts/update-chart-dependencies.sh charts/<name>
#
# Needs helm.
set -euo pipefail

chart_dir="${1:?usage: $0 charts/<name>}"

for committed_chart in "${chart_dir}"/charts/*/Chart.yaml; do
  # Without a match, bash keeps the pattern itself.
  [ -f "${committed_chart}" ] || continue
  helm dependency update "$(dirname "${committed_chart}")"
done
helm dependency update "${chart_dir}"
