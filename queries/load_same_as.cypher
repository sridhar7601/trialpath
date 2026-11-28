// Purpose: tie a disease concept to its MeSH condition, so that the MeSH hierarchy
//          applies to it.
// Params:  $rows = [{id, meshId}]
// Returns: nothing

UNWIND $rows AS r
MATCH (k:Concept {id: r.id})
MATCH (c:Condition {meshId: r.meshId})
MERGE (k)-[:SAME_AS]->(c)
