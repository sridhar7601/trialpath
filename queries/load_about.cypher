// Purpose: which concepts a criterion is about.
// Params:  $rows = [{criterionId, conceptId}]
// Returns: nothing

UNWIND $rows AS r
MATCH (c:Criterion {id: r.criterionId})
MATCH (k:Concept {id: r.conceptId})
MERGE (c)-[:ABOUT]->(k)
