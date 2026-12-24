.PHONY: help sync-upstream sync-prefect-server diff-prefect-server lint lint-observability template-observability deps-observability

help:
	@echo "Available targets:"
	@echo "  sync-upstream            - sync dashboards + datasources from upstream infrahub (REF=<ref> to override)"
	@echo "  sync-prefect-server      - replace the copy of the upstream prefect-server chart in charts/infrahub (VERSION=<version>)"
	@echo "  diff-prefect-server      - show the changes made to that copy"
	@echo "  deps-observability       - run 'helm dependency update' for the observability chart"
	@echo "  lint-observability       - run 'helm lint' for the observability chart"
	@echo "  template-observability   - render the observability chart with default values"
	@echo "  lint                     - lint every chart in charts/"

sync-upstream:
	./scripts/sync-upstream.sh $(REF)

sync-prefect-server:
	./scripts/sync-prefect-server-chart.sh $(VERSION)

diff-prefect-server:
	./scripts/sync-prefect-server-chart.sh --diff

deps-observability:
	helm dependency update charts/infrahub-observability

lint-observability: deps-observability
	helm lint charts/infrahub-observability

template-observability: deps-observability
	helm template test charts/infrahub-observability

lint:
	@for chart in charts/*/; do \
	    echo "==> linting $$chart"; \
	    ./scripts/update-chart-dependencies.sh "$$chart" >/dev/null; \
	    helm lint "$$chart"; \
	done
