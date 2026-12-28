**Breaking change for bundled Neo4j.** The chart no longer accepts the Neo4j terms by default. Review https://neo4j.com/terms/licensing/ and set `infrahub.neo4j.neo4j.acceptLicenseAgreement` to `"eval"` for evaluation or `"yes"` for a licensed Neo4j Enterprise deployment. Omit this setting for external Neo4j.

Helm rejects a conflicting `infrahub.neo4j.env.NEO4J_ACCEPT_LICENSE_AGREEMENT` for bundled Neo4j. Remove this override from your values.
