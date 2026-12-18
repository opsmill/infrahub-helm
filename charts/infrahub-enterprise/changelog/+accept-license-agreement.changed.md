**Breaking change for bundled Neo4j.** Review https://neo4j.com/terms/licensing/ and set `neo4jLicenseAgreement` and `infrahub.neo4j.neo4j.acceptLicenseAgreement` to the same quoted value. Use `"eval"` for evaluation or `"yes"` for a licensed Neo4j Enterprise deployment. This prevents `helm upgrade --reuse-values` from accepting an earlier chart's default on your behalf. External Neo4j deployments need neither setting.

Helm rejects a conflicting `infrahub.neo4j.env.NEO4J_ACCEPT_LICENSE_AGREEMENT` for bundled Neo4j. Remove this override from your values.
