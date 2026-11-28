// Purpose: which MeSH conditions a trial studies (as derived by ClinicalTrials.gov).
// Params:  $rows = [{nct, meshId}]
// Returns: nothing

UNWIND $rows AS r
MATCH (t:Trial {nct: r.nct})
MATCH (c:Condition {meshId: r.meshId})
MERGE (t)-[:STUDIES]->(c)
