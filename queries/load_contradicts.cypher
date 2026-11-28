// Purpose: concepts that cannot both be true of one patient: HER2 positive and HER2
//          negative. Lets a criterion be VIOLATED on evidence, not on missing data.
// Params:  $rows = [{id, other}]  (stored in both directions)
// Returns: nothing

UNWIND $rows AS r
MATCH (k:Concept {id: r.id})
MATCH (other:Concept {id: r.other})
MERGE (k)-[:CONTRADICTS]->(other)
