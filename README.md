# Infrahub Helm

Official repository for the Infrahub Helm charts.

## [Infrahub](charts/infrahub/)

## [Infrahub Enterprise](charts/infrahub-enterprise/)

## Usage

[Helm](https://helm.sh) must be installed to use the charts.
Please refer to Helm's [documentation](https://helm.sh/docs/) to get started.

```bash
$ helm install my-infrahub oci://registry.opsmill.io/opsmill/chart/infrahub
```

The Infrahub Enterprise chart installs only after you accept the Infrahub license agreement at https://opsmill.com/legal and, unless `infrahub.neo4j.enabled` is false, the Neo4j Enterprise license terms at https://neo4j.com/terms/licensing/. To evaluate Infrahub Enterprise:

```bash
$ helm install my-infrahub oci://registry.opsmill.io/opsmill/chart/infrahub-enterprise \
    --set infrahub.licenseAgreement=eval \
    --set-string neo4jLicenseAgreement=eval \
    --set-string infrahub.neo4j.neo4j.acceptLicenseAgreement=eval
```

Before upgrading to Infrahub Enterprise 1.13 or later, [check the target API server and task worker configurations](charts/infrahub-enterprise/README.md#upgrading-the-chart). Helm validates the chart values but does not run the Infrahub license check.
