// Purpose: the MeSH hierarchy. A condition points at each of its parents.
// Params:  $rows = [{child, parent}]  (MeSH IDs, derived from the tree numbers)
// Returns: nothing

UNWIND $rows AS r
MATCH (child:Condition {meshId: r.child})
MATCH (parent:Condition {meshId: r.parent})
MERGE (child)-[:BROADER]->(parent)
