// Purpose: what a trial tests. The same drug or procedure name is one node across trials.
// Params:  $rows = [{nct, id, name, type}]  (id = type + lower-cased name)
// Returns: nothing

UNWIND $rows AS r
MATCH (t:Trial {nct: r.nct})
MERGE (i:Intervention {id: r.id})
SET i.name = r.name, i.type = r.type
MERGE (t)-[:TESTS]->(i)
