// Purpose: constraints and indexes of the TrialPath graph. Safe to run again.
// Params:  none
// Returns: nothing
// Used by: pipeline/graph.py (Python) and web/src/worker (WASM), before any load.

CREATE CONSTRAINT trial_nct IF NOT EXISTS FOR (t:Trial) REQUIRE t.nct IS UNIQUE;
CREATE CONSTRAINT condition_mesh_id IF NOT EXISTS FOR (c:Condition) REQUIRE c.meshId IS UNIQUE;
CREATE CONSTRAINT concept_id IF NOT EXISTS FOR (k:Concept) REQUIRE k.id IS UNIQUE;
CREATE CONSTRAINT criterion_id IF NOT EXISTS FOR (c:Criterion) REQUIRE c.id IS UNIQUE;
CREATE CONSTRAINT site_id IF NOT EXISTS FOR (s:Site) REQUIRE s.id IS UNIQUE;
CREATE CONSTRAINT intervention_id IF NOT EXISTS FOR (i:Intervention) REQUIRE i.id IS UNIQUE;
CREATE CONSTRAINT sponsor_name IF NOT EXISTS FOR (s:Sponsor) REQUIRE s.name IS UNIQUE;

CREATE FULLTEXT INDEX trial_text IF NOT EXISTS FOR (t:Trial) ON EACH [t.title, t.briefSummary];
CREATE FULLTEXT INDEX condition_name IF NOT EXISTS FOR (c:Condition) ON EACH [c.name];
CREATE FULLTEXT INDEX concept_name IF NOT EXISTS FOR (k:Concept) ON EACH [k.name];

CREATE POINT INDEX site_location IF NOT EXISTS FOR (s:Site) ON (s.location);

CREATE VECTOR INDEX trial_embedding IF NOT EXISTS FOR (t:Trial) ON (t.embedding)
  OPTIONS {indexConfig: {`vector.dimensions`: 384, `vector.similarity_function`: 'cosine'}};
